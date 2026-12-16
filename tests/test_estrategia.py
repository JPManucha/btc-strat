import copy
import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from estrategia import comandos, mensajes, pendientes
from estrategia.datos import leer_csv
from estrategia.main import revisar
from estrategia.reglas import (Indicadores, aplicar, condiciones_techo, evaluar_mes, evaluar_prestamo,
                               evaluar_semana, indicadores, umbrales)

RAIZ = Path(__file__).resolve().parent.parent
# Config y estado fijos de prueba: no dependen de lo que tengas en config.yml / estado.json del repo
CFG = yaml.safe_load((RAIZ / "tests" / "config_prueba.yml").read_text("utf-8"))
DF = leer_csv(str(RAIZ / "tests" / "btc_2015_2026.csv"))
ESTADO0 = {"btc": 0.0, "usdc": 0.0, "btc_maximo": 0.0, "deuda_adelanto_usd": 0.0, "aportado_usd": 0.0,
           "ultimo_mensual": "", "ultima_semanal": "", "ultima_alerta_prestamo": "", "telegram_offset": 0,
           "epocas_cerradas": {}, "ventas_ciclo_actual": 0}


def cfg(**cambios):
    c = copy.deepcopy(CFG)
    c["prestamo"]["activo"] = False
    c["notificaciones"]["resumen_semanal"] = False
    c["confirmacion"]["activa"] = False
    c["pausa_aporte"]["activa"] = False
    for k, v in cambios.items():
        c[k] = v
    return c


def estado(**kw):
    e = copy.deepcopy(ESTADO0)
    e.update(kw)
    return e


# ------------------------------------------------------------------ umbrales
@pytest.mark.parametrize("n,venta,recompra", [(1, 3.23, 1.00), (2, 2.60, 1.02), (3, 2.18, 1.06)])
def test_umbrales_historicos(n, venta, recompra):
    v, r = umbrales([5.88, 4.72, 3.96][:n], [0.56, 0.69, 0.75][:n], CFG)
    assert v == pytest.approx(venta, abs=0.01)
    assert r == pytest.approx(recompra, abs=0.01)


def test_umbral_venta_nunca_baja_de_1_5_con_ciclos_chicos():
    v, r = umbrales([5.88, 4.72, 3.96, 2.74, 1.9], [0.56, 0.69, 0.75, 0.8, 0.85], CFG)
    assert v == pytest.approx(1.5)
    assert 1.0 <= r <= 0.75 * v


def test_umbrales_no_usan_el_techo_de_la_propia_epoca():
    # en marzo de 2024 (época 2020) el techo 3,96 todavía no se conocía
    ind = indicadores(DF, pd.Timestamp("2024-03-11"), cfg(), estado())
    assert ind.venta == pytest.approx(2.60, abs=0.01)


# ------------------------------------------------------------------ ventas
def test_venta_en_zona_de_techo_marzo_2025():
    e = estado(btc=1.0, btc_maximo=1.0)
    ind = indicadores(DF, pd.Timestamp("2025-03-10"), cfg(), e)
    acc = evaluar_semana(ind, ind.precio, cfg(), e)
    assert [a.tipo for a in acc] == ["venta"]
    assert acc[0].btc == pytest.approx(0.03)
    assert all(c.cumple for c in acc[0].condiciones)


def test_no_vende_fuera_de_la_ventana_del_halving():
    e = estado(btc=1.0, btc_maximo=1.0)
    ind = indicadores(DF, pd.Timestamp("2024-03-18"), cfg(), e)  # euforia pero época 2020 con ventana cerrada
    assert not condiciones_techo(ind, cfg())[0].cumple
    assert all(a.tipo != "venta" for a in evaluar_semana(ind, ind.precio, cfg(), e))


def test_respeta_el_nucleo():
    e = estado(btc=1.0, btc_maximo=2.0)   # ya está en el 50% del máximo
    ind = indicadores(DF, pd.Timestamp("2025-03-10"), cfg(), e)
    acc = evaluar_semana(ind, ind.precio, cfg(), e)
    assert [a.tipo for a in acc] == ["aviso"]


# ------------------------------------------------------------------ compras y recompras
def test_compra_mensual_usa_todo_el_aporte():
    e = estado()
    ind = indicadores(DF, pd.Timestamp("2024-01-05"), cfg(), e)
    acc = evaluar_mes(ind, 40000, cfg(), e)
    assert [a.tipo for a in acc] == ["compra"]
    assert acc[0].usd == CFG["aporte_mensual_usd"]


def test_recompra_un_tercio_con_mvrv_bajo_el_umbral():
    e = estado(usdc=3000.0)
    ind = indicadores(DF, pd.Timestamp("2022-07-05"), cfg(), e)   # MVRV ≈ 0,9
    acc = evaluar_mes(ind, ind.precio, cfg(), e)
    rec = [a for a in acc if a.tipo == "recompra"]
    assert rec and rec[0].usd == pytest.approx(1000, rel=1e-3)


def test_red_de_seguridad_a_los_33_meses():
    e = estado(usdc=6000.0)
    ind = indicadores(DF, pd.Timestamp("2023-03-05"), cfg(), e)   # 33,8 meses post-halving 2020, MVRV > 1,02
    assert ind.mvrv > ind.recompra and ind.meses_halving >= 33
    rec = [a for a in evaluar_mes(ind, ind.precio, cfg(), e) if a.tipo == "recompra"]
    assert rec and rec[0].usd == pytest.approx(1000, rel=1e-3)


def test_adelanto_pagado_con_el_aporte():
    e = estado(deuda_adelanto_usd=2500.0)
    ind = indicadores(DF, pd.Timestamp("2024-01-05"), cfg(), e)
    acc = evaluar_mes(ind, 40000, cfg(), e)
    assert [(a.tipo, a.usd) for a in acc] == [("pago", 1000)]


# ------------------------------------------------------------------ préstamo
def test_alerta_del_prestamo():
    c = copy.deepcopy(CFG)
    acc = evaluar_prestamo(37000, c, dt.date(2026, 12, 20), estado())
    assert any("salida" in a.titulo or "LTV" in a.titulo for a in acc)
    assert evaluar_prestamo(60000, c, dt.date(2026, 12, 20), estado()) == []


# ------------------------------------------------------------------ comandos
def test_comandos_de_telegram():
    e = estado(btc=0.5, btc_maximo=0.5)
    assert "Registrado" in comandos.procesar("/venta 0,05 4000", e)
    assert e["btc"] == pytest.approx(0.45) and e["usdc"] == pytest.approx(4000)
    comandos.procesar("/ajustar maximo 0.6", e)
    assert e["btc_maximo"] == 0.6
    assert "No entendí" in comandos.procesar("/venta", e)


# ------------------------------------------------------------------ mensaje
def test_mensaje_explica_condiciones():
    e = estado(btc=1.0, btc_maximo=1.0)
    ind = indicadores(DF, pd.Timestamp("2025-03-10"), cfg(), e)
    asunto, html_msg, texto = mensajes.armar("Revisión semanal", evaluar_semana(ind, ind.precio, cfg(), e), ind, ind.precio, e, cfg())
    assert "Vender 3%" in asunto and "✅ Giro de tendencia" in html_msg and "<b>" not in texto


# ------------------------------------------------------------------ reproducción histórica
def reproducir(desde, hasta, aporte):
    c = cfg(aporte_mensual_usd=aporte)
    c["notificaciones"]["registro_automatico"] = True
    e = estado()
    for d in pd.date_range(desde, hasta):
        if d not in DF.index:
            continue
        revisar(d.date(), DF, float(DF.loc[d, "precio"]), e, c)
        e.pop("_ind", None)
    p = float(DF["precio"].loc[:hasta].iloc[-1])
    return e["btc"] + e["usdc"] / p


@pytest.mark.integracion
@pytest.mark.parametrize("desde,hasta,esperado", [
    ("2023-01-01", "2026-05-23", 1.3332),   # backtest: 17 ventas en 2025, sin recompras todavía
    ("2019-01-01", "2022-12-31", 6.8627),   # backtest: ventas en 2021 y recompras en 2022
])
def test_reproduce_el_backtest(desde, hasta, esperado):
    assert reproducir(desde, hasta, 1400) == pytest.approx(esperado, rel=0.02)


# ------------------------------------------------------------------ confirmaciones
def _con_confirmacion():
    c = cfg()
    c["confirmacion"]["activa"] = True
    return c


@pytest.mark.integracion
def test_accion_queda_pendiente_y_no_se_aplica_hasta_confirmar():
    c, e = _con_confirmacion(), estado(btc=0.5, btc_maximo=0.5, ultima_semanal="2022-W27")
    salidas = revisar(dt.date(2022, 7, 5), DF[DF.index < "2022-07-05"], 20000, e, c, {"mensual"})
    compra = salidas[0][1][0]
    assert compra.id == "C220705" and e["btc"] == 0.5 and "C220705" in e["pendientes"]
    r = comandos.procesar("/hecho C220705", e, 1000)
    assert "Registrado" in r and e["btc"] == pytest.approx(0.55) and not e["pendientes"]


@pytest.mark.integracion
def test_recuerda_cada_dia_y_vence():
    c, e = _con_confirmacion(), estado(btc=0.5, btc_maximo=0.5, ultima_semanal="2022-W27")
    d = DF[DF.index < "2022-07-05"]
    revisar(dt.date(2022, 7, 5), d, 20000, e, c, {"mensual"})
    s2 = revisar(dt.date(2022, 7, 6), d, 20000, e, c)
    rec = [x for t, acc in s2 if t.startswith("Recordatorio") for x in acc]
    assert rec and rec[0].id == "C220705"
    assert not any(t.startswith("Recordatorio") for t, _ in revisar(dt.date(2022, 7, 6), d, 20000, e, c))
    s3 = revisar(dt.date(2022, 8, 1), d, 20000, e, c)
    venc = [x for t, acc in s3 for x in acc if x.tipo == "aviso"]
    assert venc and "venció" in venc[0].motivo and not e["pendientes"]


def test_confirmar_con_otro_monto_y_descartar():
    e = estado(btc=1.0, btc_maximo=1.0, usdc=0)
    pendientes.crear([__import__("estrategia.reglas", fromlist=["Accion"]).Accion("venta", "Vender 3%", 3000, 0.03)],
                     dt.date(2025, 3, 10), e)
    assert pendientes.interpretar("[BTC] HECHO V250310\nusd=2.900\nbtc=0,029") == ("hecho", "V250310", 2900.0, 0.029)
    assert pendientes.interpretar("[BTC] NO V250310\nNo lo hice.")[0] == "no"
    pendientes.confirmar("V250310", e, 1000, 2900.0, 0.029)
    assert e["btc"] == pytest.approx(0.971) and e["usdc"] == pytest.approx(2900)
    pendientes.crear([__import__("estrategia.reglas", fromlist=["Accion"]).Accion("compra", "Compra", 1000, 0.01)],
                     dt.date(2025, 4, 5), e)
    assert "No te la vuelvo" in comandos.procesar("/no C250405", e) and e["btc"] == pytest.approx(0.971)


@pytest.mark.integracion
def test_mail_y_telegram_tienen_botones():
    c, e = _con_confirmacion(), estado(btc=0.5, btc_maximo=0.5, ultima_semanal="2022-W27")
    salidas = revisar(dt.date(2022, 7, 5), DF[DF.index < "2022-07-05"], 20000, e, c, {"mensual"})
    t, acc = salidas[0]
    html_mail = mensajes.email(t, acc, e["_ind"], 20000, e, c, "bot@gmail.com")
    assert "mailto:bot@gmail.com?subject=%5BBTC%5D%20HECHO%20C220705" in html_mail
    assert mensajes.botones(acc)[0][0]["callback_data"] == "ok:C220705"


@pytest.mark.integracion
def test_lee_confirmaciones_del_mail(monkeypatch):
    from email.mime.text import MIMEText
    from estrategia import notificar

    def mail(de, asunto, cuerpo, mid):
        m = MIMEText(cuerpo, "plain", "utf-8")
        m["From"], m["Subject"], m["Message-ID"] = de, asunto, mid
        return m.as_bytes()

    buzones = {
        "INBOX": [mail("Yo <yo@gmail.com>", "[BTC] HECHO V250310", "usd=2900\nbtc=0.029", "<1>"),
                  mail("otro@spam.com", "[BTC] HECHO V250310", "", "<2>"),
                  mail("yo@gmail.com", "⚠️ BTC: Vender 3%", "", "<3>")],
        "[Gmail]/Enviados": [mail("yo@gmail.com", "[BTC] NO C250405", "No lo hice.", "<4>")],
    }

    class FakeIMAP:
        def __init__(self, host): self.sel = None
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, u, p): pass
        def list(self): return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Sent) "/" "[Gmail]/Enviados"']
        def select(self, c, readonly=False): self.sel = c.strip('"'); return "OK", [b"1"]
        def search(self, *a): return "OK", [" ".join(str(i + 1) for i in range(len(buzones[self.sel]))).encode()]
        def fetch(self, n, q): return "OK", [(b"", buzones[self.sel][int(n) - 1])]

    monkeypatch.setattr(notificar.imaplib, "IMAP4_SSL", FakeIMAP)
    for k, v in {"SMTP_USER": "yo@gmail.com", "SMTP_HOST": "smtp.gmail.com", "SMTP_PASS": "x", "EMAIL_TO": "yo@gmail.com"}.items():
        monkeypatch.setenv(k, v)
    r = notificar.leer_confirmaciones_mail(["<4>"])
    assert [m for m, _ in r] == ["<1>"]
    assert pendientes.interpretar(r[0][1]) == ("hecho", "V250310", 2900.0, 0.029)
    assert [m for m, _ in notificar.leer_confirmaciones_mail([])] == ["<1>", "<4>"]


@pytest.mark.integracion
def test_panel_con_historial_y_simulador():
    from estrategia import panel
    c, e = cfg(), estado(ultima_semanal="2022-W27")
    for d in pd.date_range("2022-07-05", "2022-10-10"):
        revisar(d.date(), DF[DF.index < d], float(DF[DF.index < d].precio.iloc[-1]), e, c)
    ind = e.pop("_ind")
    assert [h["tipo"] for h in e["historial"]].count("compra") == 4
    h = panel.generar(DF[DF.index < "2022-10-10"], e, c, ind, 19000, dt.date(2022, 10, 10))
    assert "Pasos ejecutados" in h and "Tus BTC en el tiempo" in h and "const SIM=" in h
    assert "__SEED__" not in h and "<\\/script>" in h



# ------------------------------------------------------------------ pausa de techo
def _replay(c, desde, hasta):
    e = estado()
    for d in pd.date_range(desde, hasta):
        sub = DF[DF.index < d]
        revisar(d.date(), sub, float(sub.precio.iloc[-1]), e, c)
    return e


@pytest.mark.integracion
def test_pausa_de_techo_guarda_el_aporte_despues_de_vender_y_termina_en_el_piso():
    c = cfg()
    c["pausa_aporte"]["activa"] = True
    e = _replay(c, "2020-05-11", "2024-04-01")
    tipos = [(h["fecha"][:7], h["tipo"]) for h in e["historial"]]
    guardados = [f for f, t in tipos if t == "guardar"]
    primera_venta = min(f for f, t in tipos if t == "venta")
    primera_recompra = min(f for f, t in tipos if t == "recompra")
    assert guardados and min(guardados) >= primera_venta and max(guardados) < primera_recompra
    assert len(guardados) == 15
    # mismo resultado que el backtest de la variante E (BTC + USDC al precio final)
    p = float(DF[DF.index < "2024-04-01"].precio.iloc[-1])
    assert e["btc"] + e["usdc"] / p == pytest.approx(2.5964, rel=0.002)


def test_sin_ventas_no_hay_pausa():
    c = cfg()
    c["pausa_aporte"]["activa"] = True
    e = estado(btc=0.5, btc_maximo=0.5, epoca_actual="2020", ventas_ciclo_actual=0)
    acc = evaluar_mes(indicadores(DF, pd.Timestamp("2021-04-05"), c, e), 58000, c, e)
    assert [a.tipo for a in acc] == ["compra"]
    e["ventas_ciclo_actual"] = 2
    acc = evaluar_mes(indicadores(DF, pd.Timestamp("2021-04-05"), c, e), 58000, c, e)
    assert [a.tipo for a in acc] == ["guardar"] and "Pausa de techo" in acc[0].motivo


@pytest.mark.integracion
def test_cli_de_punta_a_punta(tmp_path, capsys):
    """Corre la app completa como en GitHub Actions, pero con datos locales y sin mandar nada."""
    from estrategia.main import main
    est = tmp_path / "estado.json"
    est.write_text(json.dumps(estado(btc=0.62, btc_maximo=0.62, ultimo_mensual="2025-03")), "utf-8")
    panel = tmp_path / "panel.html"
    r = main(["--csv", str(RAIZ / "tests" / "btc_2015_2026.csv"), "--fecha", "2025-03-10", "--forzar", "semanal",
              "--no-enviar", "--estado", str(est), "--config", str(RAIZ / "tests" / "config_prueba.yml"),
              "--panel", str(panel)])
    salida = capsys.readouterr().out
    assert r == 0 and "Vender 3% de tus BTC" in salida
    assert panel.exists() and "Pasos ejecutados" in panel.read_text("utf-8")


def test_reserve_risk_confirma_compras_sin_cambiar_acciones():
    c = cfg()
    e = estado(btc=0.5, btc_maximo=0.5, ultima_semanal="2022-W27")
    d = DF[DF.index < "2022-07-05"]
    sin = [a.tipo for a in evaluar_mes(indicadores(d, pd.Timestamp("2022-07-05"), c, e), 20000, c, dict(e))]
    e["reserve_risk"] = {"valor": 0.00045, "fecha": "2022-07-04", "consultado": "2022-07-05"}
    con = evaluar_mes(indicadores(d, pd.Timestamp("2022-07-05"), c, e), 20000, c, e)
    assert [a.tipo for a in con] == sin                      # no dispara ni frena nada
    asunto, html_msg, texto = mensajes.armar("Aporte", con, indicadores(d, pd.Timestamp("2022-07-05"), c, e), 20000, e, c)
    assert "Confirmador: ✅ Reserve Risk 0,00045" in texto
    e["reserve_risk"]["valor"] = 0.002
    assert "no confirma" in mensajes.confirmador(e, c)[0] and mensajes.confirmador(e, c)[1] is False
    e.pop("reserve_risk")
    assert mensajes.confirmador(e, c) is None



def test_red_con_tope_no_recompra_mas_caro_y_protege():
    from estrategia.reglas import precio_referencia, aplicar, Accion
    c = cfg()
    c["recompra"]["red_con_tope"] = True
    e = estado(btc=1.0, btc_maximo=1.0)
    aplicar([Accion("venta", "v", usd=10000, btc=0.1)], e, 1000)          # vendió a 100.000
    assert precio_referencia(e) == pytest.approx(100000)
    ind = indicadores(DF, pd.Timestamp("2023-04-05"), c, e)                # mes 35 del ciclo 2020, MVRV > umbral
    ind.mvrv, ind.recompra = 1.5, 1.0
    ind.media20 = 120000
    acc = evaluar_mes(ind, 120000, c, e)
    assert any(a.tipo == "aviso" and "en espera" in a.titulo for a in acc) and not any(a.tipo == "recompra" for a in acc)
    ind.media20 = 160000
    assert any("protección" in a.titulo for a in evaluar_mes(ind, 160000, c, e))
    acc = evaluar_mes(ind, 90000, c, e); ind.media20 = 90000
    assert any("red de seguridad" in a.titulo for a in evaluar_mes(ind, 90000, c, e))
    aplicar([Accion("recompra", "r", usd=5000, btc=0.05)], e, 1000)        # la referencia baja en proporción
    assert precio_referencia(e) == pytest.approx(100000)


# ------------------------------------------------------------------ health check y revisión del modelo
def test_health_check_avisa_una_vez_y_cuando_se_recupera():
    import datetime as _dt
    from estrategia import salud
    e = estado()
    t0 = _dt.datetime(2026, 12, 7, 10, tzinfo=_dt.timezone.utc)
    salud.registrar(e, "coinmetrics", False, "timeout", t0)
    assert salud.evaluar(e, t0 + _dt.timedelta(hours=1)) == []                 # dentro de la tolerancia (3 h)
    salud.registrar(e, "coinmetrics", False, "timeout", t0 + _dt.timedelta(hours=4))
    al = salud.evaluar(e, t0 + _dt.timedelta(hours=4))
    assert len(al) == 1 and "Coin Metrics" in al[0][0] and "timeout" in al[0][1]
    assert salud.evaluar(e, t0 + _dt.timedelta(hours=5)) == []                 # no repite
    salud.registrar(e, "coinmetrics", True, "", t0 + _dt.timedelta(hours=6))
    al = salud.evaluar(e, t0 + _dt.timedelta(hours=6))
    assert len(al) == 1 and al[0][2] is True and "volvió" in al[0][0]


def test_si_telegram_falla_igual_sale_por_mail(monkeypatch):
    from estrategia import notificar
    for k, v in {"TELEGRAM_BOT_TOKEN": "x", "TELEGRAM_CHAT_ID": "1", "SMTP_HOST": "h", "SMTP_USER": "u",
                 "SMTP_PASS": "p", "EMAIL_TO": "t"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(notificar, "enviar_telegram", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("telegram caído")))
    enviados = []
    monkeypatch.setattr(notificar, "enviar_email", lambda *a, **k: enviados.append(a[0]))
    notificar.CANALES.clear()
    usados = notificar.enviar("asunto", "<b>x</b>", "x", cfg())
    assert usados == ["email"] and enviados == ["asunto"] and notificar.CANALES["telegram"][0] is False


def test_revision_del_modelo_superciclo_y_datos_raros():
    from estrategia import revision
    from estrategia.reglas import aplicar, Accion
    c = cfg()
    e = estado(btc=1.0, btc_maximo=1.0, epoca_actual="2020", ultima_epoca_revisada="2020")
    aplicar([Accion("venta", "v", usd=4000, btc=0.1)], e, 1000)                # vendió a 40.000
    d = DF[DF.index < "2023-12-05"]                                             # mes 43: precio ~ 37–44k
    ind = indicadores(d, pd.Timestamp("2023-12-05"), c, e)
    assert not any(k.startswith("superciclo") for k, _, _ in revision.evaluar(d, ind, e, c, dt.date(2023, 12, 5), 41000))
    e2 = estado(btc=1.0, btc_maximo=1.0, epoca_actual="2020", ultima_epoca_revisada="2020")
    aplicar([Accion("venta", "v", usd=2000, btc=0.1)], e2, 1000)               # vendió a 20.000: hoy +100%
    al = revision.evaluar(d, ind, e2, c, dt.date(2023, 12, 5), 41000)
    assert any(k.startswith("superciclo") for k, _, _ in al)
    assert not revision.evaluar(d, ind, e2, c, dt.date(2023, 12, 6), 41000)     # una sola vez
    raro = d.copy(); raro.iloc[-1, raro.columns.get_loc("precio")] *= 2
    assert any(k.startswith("datos_raros") for k, _, _ in revision.evaluar(raro, ind, e2, c, dt.date(2023, 12, 5), 41000))
    p = revision.prompt_claude("Posible superciclo", "texto", ind, e2, c, 41000, dt.date(2023, 12, 5))
    assert "Sé crítico" in p and "precio de referencia de venta USD 20,000" in p


def test_escenarios_de_estres_bien_formados():
    from estres.escenarios import ESCENARIOS, montecarlo
    for n, (desc, pts) in {**ESCENARIOS, **montecarlo(10)}.items():
        xs = [x for x, _ in pts]
        assert xs[0] == 0 and xs[-1] == 96 and all(y > 0 for _, y in pts), n
    assert montecarlo(5) == montecarlo(5)                                        # reproducible


# ------------------------------------------------------------------ recordatorio de revisiones del modelo
def _alerta_pendiente(e, hoy=dt.date(2026, 12, 1)):
    from estrategia import revision
    revision.registrar_pendiente(e, "superciclo-2024", "Posible superciclo", "El precio sigue arriba.",
                                 "Tengo una estrategia de BTC... Sé crítico: ¿siguen siendo válidos los supuestos?", hoy)


def test_revision_se_recuerda_cada_3_dias_con_el_texto_para_la_ia():
    from estrategia import revision
    e = estado()
    _alerta_pendiente(e)
    assert revision.para_recordar(e, dt.date(2026, 12, 2), 3) == []              # todavía no
    assert revision.para_recordar(e, dt.date(2026, 12, 4), 3) == ["superciclo-2024"]
    assert revision.para_recordar(e, dt.date(2026, 12, 5), 3) == []              # el próximo, 3 días después
    assert revision.para_recordar(e, dt.date(2026, 12, 7), 3) == ["superciclo-2024"]
    r = e["revisiones_pendientes"]["superciclo-2024"]
    assert r["recordatorios"] == 2
    asunto, h, t, m, bt = revision.mensaje("superciclo-2024", r, "yo@gmail.com", recordatorio=True)
    assert "Recordatorio" in asunto and "desde hace 6 días" in h
    for cuerpo in (h, t, m):                                                     # el texto para la IA va en todos los canales
        assert "Sé crítico" in cuerpo and "superciclo-2024" in cuerpo
    assert bt == [[{"text": "✅ Ya lo revisé", "callback_data": "rev:superciclo-2024"}]]
    assert "subject=%5BBTC%5D%20REVISADO%20superciclo-2024" in m                 # botón del mail


def test_revisado_deja_de_recordar():
    from estrategia import revision
    e = estado()
    _alerta_pendiente(e)
    assert "/revisado superciclo-2024" in comandos.procesar("/pendientes", e)
    assert "No encuentro" in comandos.procesar("/revisado otra-cosa", e)
    assert "quedó revisada" in comandos.procesar("/revisado superciclo-2024", e)
    assert e["revisiones_pendientes"] == {}
    assert revision.para_recordar(e, dt.date(2027, 1, 1), 3) == []
    assert comandos.procesar("/pendientes", e) == "No tenés nada pendiente de confirmar."


def test_revisado_sin_clave_y_todas():
    from estrategia import revision
    e = estado()
    _alerta_pendiente(e)
    assert "quedó revisada" in comandos.procesar("/revisado", e)                 # una sola: no hace falta la clave
    _alerta_pendiente(e)
    revision.registrar_pendiente(e, "sin_piso-2024", "El piso del ciclo no llega", "x", "prompt", dt.date(2026, 12, 1))
    assert "indicá cuál" in comandos.procesar("/revisado", e) and len(e["revisiones_pendientes"]) == 2
    assert "marqué 2" in comandos.procesar("/revisado todas", e)
    assert e["revisiones_pendientes"] == {}


def test_alerta_nueva_queda_pendiente_y_no_se_duplica():
    from estrategia import revision
    from estrategia.reglas import Accion
    c = cfg()
    e = estado(btc=1.0, btc_maximo=1.0, epoca_actual="2020", ultima_epoca_revisada="2020")
    aplicar([Accion("venta", "v", usd=2000, btc=0.1)], e, 1000)
    d = DF[DF.index < "2023-12-05"]
    ind = indicadores(d, pd.Timestamp("2023-12-05"), c, e)
    al = revision.evaluar(d, ind, e, c, dt.date(2023, 12, 5), 41000)
    for clave, titulo, texto in al:
        revision.registrar_pendiente(e, clave, titulo, texto,
                                     revision.prompt_claude(titulo, texto, ind, e, c, 41000, dt.date(2023, 12, 5)),
                                     dt.date(2023, 12, 5))
    assert any(k.startswith("superciclo") for k in e["revisiones_pendientes"])
    assert all("Sé crítico" in r["prompt"] for r in e["revisiones_pendientes"].values())
    assert not revision.evaluar(d, ind, e, c, dt.date(2023, 12, 6), 41000)      # no se vuelve a crear


def test_boton_y_mail_de_revisado(monkeypatch):
    from estrategia import notificar, revision

    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"result": [{"update_id": 7, "callback_query": {"data": "rev:superciclo-2024",
                                                                   "message": {"chat": {"id": 123}}}},
                               {"update_id": 8, "callback_query": {"data": "ok:V250310", "message": {"chat": {"id": 123}}}}]}
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setattr(notificar.requests, "get", lambda *a, **k: R())
    textos, ultimo = notificar.leer_comandos(0)
    assert textos == ["/revisado superciclo-2024", "/hecho V250310"] and ultimo == 8
    assert revision.interpretar_mail("[BTC] REVISADO superciclo-2024\nYa lo revisé.") == "superciclo-2024"
    assert revision.interpretar_mail("Re: [BTC] HECHO V250310") is None


@pytest.mark.integracion
def test_cli_recuerda_la_revision_con_el_texto_para_la_ia(tmp_path, capsys):
    """La app completa reenvía la revisión pendiente (con el texto para la IA) cuando corresponde."""
    from estrategia.main import main
    e = estado(btc=0.62, btc_maximo=0.62, ultimo_mensual="2025-03")
    _alerta_pendiente(e, dt.date(2025, 3, 5))
    est = tmp_path / "estado.json"
    est.write_text(json.dumps(e), "utf-8")
    args = ["--csv", str(RAIZ / "tests" / "btc_2015_2026.csv"), "--no-enviar", "--estado", str(est),
            "--config", str(RAIZ / "tests" / "config_prueba.yml"), "--panel", str(tmp_path / "p.html")]
    assert main(args + ["--fecha", "2025-03-10"]) == 0
    salida = capsys.readouterr().out
    assert "Recordatorio — revisión del modelo: Posible superciclo" in salida
    assert "Sé crítico" in salida and "/revisado superciclo-2024" in salida
    assert "sin revisar" in (tmp_path / "p.html").read_text("utf-8")
    assert main(args + ["--fecha", "2025-03-07"]) == 0                          # a los 2 días todavía no
    assert "Recordatorio — revisión del modelo" not in capsys.readouterr().out


def test_condiciones_de_compra_y_recompra():
    from estrategia.reglas import condiciones_compra
    c = cfg()
    ind = indicadores(DF, pd.Timestamp("2022-12-01"), c, estado())                # piso de 2022
    k = {x.nombre: x.cumple for x in condiciones_compra(ind, c, estado(usdc=3000))}
    assert k == {"Compra mensual": True, "Zona de piso": True, "USDC para recomprar": True, "Red de seguridad": False}
    e = estado(usdc=0, epoca_actual="2020", ventas_ciclo_actual=2, pausa={"epoca": "2020", "desde": "2021-11-01"})
    k = {x.nombre: (x.cumple, x.detalle) for x in condiciones_compra(ind, c, e)}
    assert k["Compra mensual"][0] is False and "pausa de techo" in k["Compra mensual"][1]
    assert k["USDC para recomprar"] == (False, "no tenés USDC guardados")


@pytest.mark.integracion
def test_panel_muestra_condiciones_de_compra_y_rangos_cortos():
    from estrategia import panel
    c = cfg()
    e = estado(btc=0.1, btc_maximo=0.1, historial=[{"fecha": "2026-05-20", "tipo": "venta", "usd": 300, "btc": 0.003,
                                                    "precio": 80000, "origen": "x", "btc_total": 0.097, "usdc_total": 300}])
    hoy = DF.index[-1]
    ind = indicadores(DF, hoy, c, e)
    h = panel.generar(DF, e, c, ind, float(DF["precio"].iloc[-1]), hoy.date())
    assert "Condiciones de compra y recompra" in h and "Red de seguridad" in h
    assert "['1S',7],['1M',30]" in h
    assert "function fin(S)" in h                                                 # el eje llega hasta la última operación


@pytest.mark.integracion
def test_encabezado_resume_el_health_check_y_lleva_al_detalle():
    from estrategia import panel, salud
    c = cfg()
    e = estado(btc=0.1, btc_maximo=0.1)
    hoy = DF.index[-1]
    ind = indicadores(DF, hoy, c, e)
    gen = lambda: panel.generar(DF, e, c, ind, float(DF["precio"].iloc[-1]), hoy.date())
    assert "Datos: sin chequeos aún" in gen()
    t = dt.datetime(2026, 5, 23, 12)
    for k in salud.PROVEEDORES:
        salud.registrar(e, k, True, ahora=t)
    h = gen()
    n = len(salud.PROVEEDORES)
    assert f"Datos OK · {n}/{n} fuentes" in h and "href='#salud'" in h and "id='salud'" in h
    salud.registrar(e, "bgeometrics", False, "HTTP 429", ahora=t)
    assert "1 fuente con fallas: BGeometrics" in gen()
    salud.registrar(e, "coingecko", False, "timeout", ahora=t)
    assert "2 fuentes con fallas" in gen()


def test_modos_de_recompra_en_zona_de_piso():
    from estrategia.reglas import Indicadores, fraccion_recompra
    r = {"fraccion_mensual": 1 / 3}
    ind = lambda mvrv, precio=100, media=110: Indicadores(pd.Timestamp("2030-07-01"), precio, mvrv, media, 0, 0, 0, 0, 0, 0, 30,
                                                          venta=1.5, recompra=1.0)
    assert fraccion_recompra(ind(0.97), r)[0] == pytest.approx(1 / 3)                       # tercios (por defecto)
    esc = {**r, "modo": "escalonada"}
    assert [round(fraccion_recompra(ind(m), esc)[0], 3) for m in (0.97, 0.85, 0.7)] == [0.167, 0.333, 0.5]
    giro = {**r, "modo": "giro"}
    assert fraccion_recompra(ind(0.95, precio=100, media=110), giro)[0] == 0                # sigue cayendo: espera
    assert fraccion_recompra(ind(0.95, precio=120, media=110), giro)[0] == pytest.approx(1 / 3)   # giró
    assert fraccion_recompra(ind(0.80, precio=100, media=110), giro)[0] == pytest.approx(1 / 3)   # muy profundo


def test_simulador_muestra_datos_al_pasar_el_mouse():
    from estrategia.panel import TPL_SIM
    s = TPL_SIM.read_text("utf-8")
    assert "function inspeccionar(" in s and 'id="etip"' in s and 'id="ver"' in s
    assert "footer:pie" in s                                                                # operaciones en los tooltips


def test_variantes_de_venta_desactivadas_por_defecto():
    from estrategia.reglas import Indicadores, porcentaje_venta
    c = cfg()
    ind = lambda mvrv: Indicadores(pd.Timestamp("2029-06-01"), 150000, mvrv, 160000, 160000, 0, 1.8, 0, 0, 0, 14,
                                   venta=1.5, recompra=1.0)
    assert porcentaje_venta(ind(1.3), c) == 0.03                                            # fija
    c["ventas"]["escala"] = "por_euforia"
    assert [round(porcentaje_venta(ind(m), c), 3) for m in (1.3, 1.6, 2.0)] == [0.01, 0.03, 0.06]
    c = cfg()
    assert condiciones_techo(ind(1.3), c)[1].cumple                                        # sin exigir el MVRV de hoy
    c["ventas"]["mvrv_actual_sobre_umbral"] = 0.9
    assert not condiciones_techo(ind(1.3), c)[1].cumple and condiciones_techo(ind(1.4), c)[1].cumple


def test_venta_creciente_empieza_chica_y_sube_con_cada_venta():
    from estrategia.reglas import Indicadores, porcentaje_venta
    c = cfg()
    c["ventas"]["escala"] = "creciente"
    ind = Indicadores(pd.Timestamp("2029-06-01"), 150000, 1.8, 160000, 160000, 0, 1.8, 0, 0, 0, 14, venta=1.5, recompra=1.0)
    assert [round(porcentaje_venta(ind, c, {"ventas_ciclo_actual": n}), 3) for n in (0, 1, 2, 5, 9)] == [0.01, 0.02, 0.03, 0.06, 0.06]
    c["ventas"]["escala_tope"] = 0.04
    assert porcentaje_venta(ind, c, {"ventas_ciclo_actual": 9}) == 0.04
    e = estado(btc=1.0, btc_maximo=1.0, ventas_ciclo_actual=2)
    acc = evaluar_semana(Indicadores(pd.Timestamp("2029-06-01"), 150000, 1.8, 160000, 160000, 0, 1.8, 0, 0, 0, 14,
                                     venta=1.5, recompra=1.0), 150000, c, e)
    assert acc[0].titulo == "Vender 3% de tus BTC" and acc[0].btc == pytest.approx(0.03)


def test_config_real_usa_venta_creciente_y_el_simulador_tambien():
    from estrategia import panel
    from estrategia.reglas import escala_venta, texto_venta
    real = yaml.safe_load((RAIZ / "config.yml").read_text("utf-8"))
    ev = escala_venta(real)
    assert {k: ev[k] for k in ("modo", "base", "ini", "paso", "tope")} == {"modo": "creciente", "base": 0.03, "ini": 0.01,
                                                                          "paso": 0.01, "tope": 0.06}
    assert ev["calendario"]["desde"] == 450 and ev["calendario"]["hasta"] == 700 and ev["calendario"]["multiplicador"] == 2
    assert "entre los días 450 y 700 después del halving, al 2×" in texto_venta(real)
    assert "1% la primera semana" in texto_venta(real) and "hasta 6% por semana" in texto_venta(real)
    s = panel.simulador(DF, estado(), real)
    assert '"modo": "creciente"' in s and "__VENTA" not in s and "vende de forma creciente" in s


def test_ventas_crecientes_suben_semana_a_semana_y_respetan_el_nucleo():
    c = cfg()
    c["ventas"].update(escala="creciente", escala_inicio=0.01, escala_paso=0.01, escala_tope=0.06)
    e = estado(btc=1.0, btc_maximo=1.0)
    ind = Indicadores(pd.Timestamp("2029-06-01"), 150000, 1.8, 160000, 160000, 0, 1.8, 0, 0, 0, 14, venta=1.5, recompra=1.0)
    pcts = []
    for _ in range(14):
        acc = [a for a in evaluar_semana(ind, 150000, c, e) if a.tipo == "venta"]
        if not acc:
            break
        pcts.append(round(acc[0].btc / e["btc"], 3))
        aplicar(acc, e, 1000)
    assert pcts[:7] == [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.06]
    assert e["btc"] >= 0.5 - 1e-9                                                          # nunca debajo del núcleo


# ------------------------------------------------------------------ tope de la red de seguridad desde Telegram / mail
def _ciclo_largo():
    """Vendió a 40.000, mes 31 del ciclo, el piso no llegó y el precio está en 60.000."""
    from estrategia.reglas import Accion
    e = estado(btc=1.0, btc_maximo=1.0, epoca_actual="2020")
    aplicar([Accion("venta", "v", usd=4000, btc=0.1)], e, 1000)
    ind = Indicadores(pd.Timestamp("2022-12-01"), 60000, 1.3, 60000, 65000, 0, 1.3, 0, 0, 0, 31, venta=2.2, recompra=1.0)
    return e, ind


def test_sugiere_el_tope_cuando_la_red_recompraria_mas_caro():
    from estrategia import ajustes
    c = cfg()
    e, ind = _ciclo_largo()
    s = ajustes.sugerir(ind, e, c, 60000, dt.date(2022, 12, 1))
    assert s and not s[2] and "50% más caro" in s[1] and "USD 40.000" in s[1]
    assert ajustes.sugerir(ind, e, c, 60000, dt.date(2022, 12, 3)) is None                # no repite enseguida
    assert ajustes.sugerir(ind, e, c, 60000, dt.date(2022, 12, 8))[2] is True             # recordatorio semanal
    asunto, h, t, m, bt = ajustes.mensaje(s[1], False, "yo@gmail.com")
    assert bt == [[{"text": "✅ Activar tope", "callback_data": "tope:si"}, {"text": "✖️ Dejar como está", "callback_data": "tope:no"}]]
    assert "subject=%5BBTC%5D%20TOPE%20SI" in m and "/tope si" in h


@pytest.mark.parametrize("cambio", [{"precio": 35000}, {"meses": 25}, {"mvrv": 0.9}, {"tope": True}, {"usdc": 0}])
def test_no_sugiere_el_tope_si_no_conviene(cambio):
    from estrategia import ajustes
    c = cfg()
    e, ind = _ciclo_largo()
    precio = cambio.get("precio", 60000)
    ind.meses_halving = cambio.get("meses", ind.meses_halving)
    ind.mvrv = cambio.get("mvrv", ind.mvrv)
    if cambio.get("tope"):
        c["recompra"]["red_con_tope"] = True
    if "usdc" in cambio:
        e["usdc"] = 0
    assert ajustes.sugerir(ind, e, c, precio, dt.date(2022, 12, 1)) is None


def test_activar_el_tope_desde_telegram_cambia_la_regla():
    from estrategia import ajustes
    c = cfg()
    e, ind = _ciclo_largo()
    ajustes.sugerir(ind, e, c, 60000, dt.date(2022, 12, 1))
    assert "apagado" in comandos.procesar("/tope", e, 1000, c)
    assert "activé el tope" in comandos.procesar("/tope si", e, 1000, c)
    efectiva = ajustes.aplicar(c, e)
    assert efectiva["recompra"]["red_con_tope"] is True and c["recompra"]["red_con_tope"] is False   # config.yml intacto
    assert ajustes.sugerir(ind, e, efectiva, 60000, dt.date(2022, 12, 20)) is None        # respondida
    ind.meses_halving = 34
    acc = evaluar_mes(ind, 60000, efectiva, e)                                            # la red ya no recompra a 60k
    assert not any(a.tipo == "recompra" for a in acc) and any("en espera" in a.titulo for a in acc)
    assert "con tope: no recompra sobre USD 40.000" in condiciones_compra_detalle(ind, efectiva, e)[0]
    assert "apagado" in comandos.procesar("/tope no", e, 1000, c)
    assert ajustes.aplicar(c, e)["recompra"]["red_con_tope"] is False
    assert "No entendí" in comandos.procesar("/tope talvez", e, 1000, c)


def condiciones_compra_detalle(ind, c, e):
    from estrategia.reglas import condiciones_compra
    return [x.detalle for x in condiciones_compra(ind, c, e) if x.nombre == "Red de seguridad"]


def test_tope_desde_botones_y_mail(monkeypatch):
    from estrategia import ajustes, notificar

    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"result": [{"update_id": 3, "callback_query": {"data": "tope:si", "message": {"chat": {"id": 1}}}}]}
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(notificar.requests, "get", lambda *a, **k: R())
    assert notificar.leer_comandos(0)[0] == ["/tope si"]
    assert ajustes.interpretar_mail("[BTC] TOPE SI\nEnviado desde el aviso") is True
    assert ajustes.interpretar_mail("Re: [BTC] TOPE NO") is False
    assert ajustes.interpretar_mail("[BTC] HECHO V250310") is None


def test_alerta_de_superciclo_trae_que_mirar_y_el_texto_para_la_ia_lo_pide():
    from estrategia import revision
    from estrategia.reglas import Accion
    c = cfg()
    e = estado(btc=1.0, btc_maximo=1.0, epoca_actual="2020", ultima_epoca_revisada="2020")
    aplicar([Accion("venta", "v", usd=2000, btc=0.1)], e, 1000)
    d = DF[DF.index < "2023-12-05"]
    ind = indicadores(d, pd.Timestamp("2023-12-05"), c, e)
    sc = [x for x in revision.evaluar(d, ind, e, c, dt.date(2023, 12, 5), 41000) if x[0].startswith("superciclo")][0]
    assert "Qué mirar antes de decidir" in sc[2] and "Precio realizado:" in sc[2] and "en 90 días" in sc[2]
    assert all(n in sc[2] for n, _, _ in revision.SENALES_EXTERNAS)
    pr = revision.prompt_claude(sc[1], sc[2], ind, e, c, 41000, dt.date(2023, 12, 5))
    assert "superciclo o a un ciclo que se atrasó" in pr and "Sé crítico" in pr
    otro = revision.prompt_claude("Salto raro en los datos", "x", ind, e, c, 41000, dt.date(2023, 12, 5))
    assert "superciclo o a un ciclo" not in otro


def test_tendencia_del_precio_realizado():
    from estrategia import revision
    idx = pd.date_range("2030-01-01", periods=120, freq="D")
    df = pd.DataFrame({"precio": [100.0] * 120, "mvrv": [1.0] * 30 + [1.0 / 1.3] * 90}, index=idx)   # realizado 100 → 130
    assert revision.tendencia_realizado(df) == pytest.approx(0.3)
    assert "apunta a superciclo" in revision.senales(df)


def test_sugerencia_del_tope_trae_senales_y_texto_para_la_ia():
    from estrategia import ajustes
    c = cfg()
    e, ind = _ciclo_largo()
    s = ajustes.sugerir(ind, e, c, 60000, dt.date(2022, 12, 1), df=DF[DF.index < "2022-12-01"])
    assert "Qué mirar antes de decidir" in s[1] and "Flujos de los ETF spot" in s[1]
    asunto, h, t, m, bt = ajustes.mensaje(s[1], False, "yo@gmail.com", "PROMPT DE PRUEBA")
    assert all("PROMPT DE PRUEBA" in x for x in (h, t, m))


def test_config_real_recompra_escalonada_y_el_simulador_tambien():
    from estrategia import panel
    from estrategia.reglas import escala_recompra, texto_recompra
    real = yaml.safe_load((RAIZ / "config.yml").read_text("utf-8"))
    assert escala_recompra(real)["modo"] == "escalonada"
    assert "1/6 de los USDC por mes cerca del umbral" in texto_recompra(real)
    s = panel.simulador(DF, estado(), real)
    assert "__RECOMPRA" not in s and '"modo": "escalonada"' in s and "recompra escalonada" in s
    real["recompra"]["red_con_tope"] = True                                  # lo activado por /tope llega al simulador
    assert '"tope": true' in panel.simulador(DF, estado(), real)


# ------------------------------------------------------------------ pruebas de robustez
def test_bootstrap_usa_historia_real_y_respeta_mvrv_y_deriva():
    from estres import robustez
    for modo in ("ciclo", "sin_ciclo"):
        d = robustez.camino_bootstrap(modo, 3, deriva_anual=0.25)
        assert len(d) > 2900 and d["mvrv"].between(0.3, 6).all()
        anios = (d.index[-1] - d.index[0]).days / 365
        assert (d["precio"].iloc[-1] / d["precio"].iloc[0]) ** (1 / anios) - 1 == pytest.approx(0.25, abs=0.02)
    assert robustez.camino_bootstrap("ciclo", 1).equals(robustez.camino_bootstrap("ciclo", 1))       # reproducible


@pytest.mark.integracion
def test_ejecucion_imperfecta_con_confirmacion_como_en_la_app():
    from estres import robustez
    cfg = robustez.base_cfg()
    a, b = pd.Timestamp("2020-05-11"), pd.Timestamp("2024-04-01")
    perfecta = robustez.simular_real(robustez._csv(), cfg, a, b)
    assert perfecta == pytest.approx(robustez.simular(robustez._csv(), cfg, a, b)["vs"], abs=0.03)   # igual al motor
    assert robustez.simular_real(robustez._csv(), cfg, a, b, salteo=1.0) < perfecta                    # sin ventas ni recompras


def test_calendario_de_ventas_y_recompras_por_halving():
    from estrategia.reglas import dias_al_proximo_halving
    c = cfg()
    assert dias_al_proximo_halving(pd.Timestamp("2026-12-02"), c) == 500                # halving estimado 2028-04-15
    e = estado(btc=1.0, btc_maximo=1.0, ventas_ciclo_actual=2)
    ind = lambda meses: Indicadores(pd.Timestamp("2025-09-01"), 110000, 2.0, 115000, 118000, 0, 2.0, 0, 0, 0, meses,
                                    venta=1.9, recompra=1.1)
    pct = lambda meses: [a for a in evaluar_semana(ind(meses), 110000, c, dict(e)) if a.tipo == "venta"][0].btc
    sin = pct(16.5)                                                                     # día ~502: sin calendario
    c["ventas"]["calendario"] = {"desde": 450, "hasta": 700, "multiplicador": 2, "tope": 0.12}
    assert pct(16.5) == pytest.approx(2 * sin) and pct(12) == pytest.approx(sin)          # solo dentro de la ventana
    c = cfg()
    c["recompra"]["calendario"] = {"dias_antes": 500, "fraccion": 0.5}
    e2 = estado(usdc=10000)
    i2 = Indicadores(pd.Timestamp("2027-01-10"), 60000, 1.4, 60000, 70000, 0, 1.4, 0, 0, 0, 33, venta=1.9, recompra=1.1)
    rc = [a for a in evaluar_mes(i2, 60000, c, e2) if a.tipo == "recompra"]
    assert rc and rc[0].usd == pytest.approx(5000) and "calendario" in rc[0].titulo


# ------------------------------------------------------------------ reloj del ciclo y calendario
def test_hitos_del_ciclo_con_la_historia_real():
    from estrategia import ciclo
    from estres.motor import historia
    c = cfg()
    h = historia()
    hs = dict((n, (d, ok)) for n, d, ok in ciclo.hitos(h, pd.Timestamp("2026-12-08"), c))
    assert hs["Techo"][1] is True and "día 534" in hs["Techo"][0]                  # techo de oct-2025, en fecha
    assert hs["Piso"][1] is None                                                     # piso todavía provisorio
    assert ciclo.piso_previo(h, pd.Timestamp("2026-12-08"), c) == (528, True)       # piso de nov-2022
    assert ciclo.piso_previo(h, pd.Timestamp("2021-06-01"), c) == (513, True)       # piso de dic-2018


def test_piso_fuera_de_fecha_apaga_el_calendario_si_se_pide():
    from estrategia import ciclo
    c = cfg()
    c["ventas"]["calendario"] = {"desde": 450, "hasta": 700, "multiplicador": 2, "tope": 0.12, "solo_en_fecha": True}
    idx = pd.date_range("2016-01-01", "2025-06-01", freq="D")
    precio = pd.Series(100.0, index=idx)
    precio[pd.Timestamp("2023-10-01")] = 10.0                                       # piso 202 días antes del halving 2024
    df = pd.DataFrame({"precio": precio, "mvrv": 1.0})
    assert ciclo.piso_previo(df, pd.Timestamp("2025-06-01"), c) == (202, False)
    assert ciclo.en_fecha(df, pd.Timestamp("2025-06-01"), c) is False
    c["ventas"]["calendario"]["solo_en_fecha"] = False
    assert ciclo.en_fecha(df, pd.Timestamp("2025-06-01"), c) is True


def test_calendario_desde_telegram_y_mail(monkeypatch):
    from estrategia import ajustes, notificar
    c = cfg()
    c["ventas"]["calendario"] = dict(ajustes.CALENDARIO_PROBADO)
    e = estado()
    assert "activo" in comandos.procesar("/calendario", e, 1000, c)
    assert "apagado" in comandos.procesar("/calendario no", e, 1000, c)
    assert ajustes.aplicar(c, e)["ventas"]["calendario"] is None and c["ventas"]["calendario"]   # config.yml intacto
    assert "activo" in comandos.procesar("/calendario si", e, 1000, c)
    assert ajustes.aplicar(c, e)["ventas"]["calendario"]["desde"] == 450
    assert ajustes.interpretar_mail_calendario("[BTC] CALENDARIO NO\\nApagar") is False
    assert ajustes.interpretar_mail_calendario("[BTC] TOPE NO") is None

    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"result": [{"update_id": 9, "callback_query": {"data": "cal:no", "message": {"chat": {"id": 1}}}}]}
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(notificar.requests, "get", lambda *a, **k: R())
    assert notificar.leer_comandos(0)[0] == ["/calendario no"]


def test_alerta_si_el_ciclo_se_sale_de_fecha():
    from estrategia import revision
    c = cfg()
    c["ventas"]["calendario"] = {"desde": 450, "hasta": 700, "multiplicador": 2, "tope": 0.12}
    idx = pd.date_range("2016-01-01", "2026-12-01", freq="D")
    precio = pd.Series(100.0, index=idx)
    precio[pd.Timestamp("2025-01-15")] = 300.0                                      # techo el día 270: muy temprano
    df = pd.DataFrame({"precio": precio, "mvrv": 1.5})
    e = estado(epoca_actual="2024", ultima_epoca_revisada="2024")
    ind = Indicadores(pd.Timestamp("2026-11-30"), 100, 1.5, 100, 100, 0, 1.5, 0, 0, 0, 31, venta=2.0, recompra=1.0)
    al = [a for a in revision.evaluar(df, ind, e, c, dt.date(2026, 12, 1), 100) if a[0].startswith("fuera_de_fecha")]
    assert al and "/calendario no" in al[0][2]
    revision.registrar_pendiente(e, al[0][0], al[0][1], al[0][2], "p", dt.date(2026, 12, 1))
    _, h, t, m, bt = revision.mensaje(al[0][0], e["revisiones_pendientes"][al[0][0]], "yo@x.com")
    assert bt[0][0] == {"text": "📅 Apagar calendario", "callback_data": "cal:no"} and "CALENDARIO%20NO" in m


@pytest.mark.integracion
def test_panel_muestra_el_reloj_del_ciclo_y_el_simulador_el_calendario():
    from estrategia import panel
    from estres.motor import historia
    real = yaml.safe_load((RAIZ / "config.yml").read_text("utf-8"))
    h = historia()
    hoy = pd.Timestamp("2026-12-08")
    e = estado(btc=0.1, btc_maximo=0.1)
    ind = indicadores(h, hoy, real, e)
    html = panel.generar(h, e, real, ind, float(h["precio"].iloc[-1]), hoy.date())
    assert "¿El ciclo viene en fecha?" in html and "día 534 después del halving" in html
    assert "Calendario de ventas" in html and "class='calw'" in html
    sim = panel.simulador(h, e, real)
    assert '"calendario": {"desde": 450' in sim and "pisoEnFecha" in sim


def test_el_aviso_de_venta_explica_creciente_calendario_y_nucleo():
    c = cfg()
    c["ventas"].update(escala="creciente", escala_inicio=0.01, escala_paso=0.01, escala_tope=0.06,
                       calendario={"desde": 450, "hasta": 700, "multiplicador": 2, "tope": 0.12})
    ind = Indicadores(pd.Timestamp("2025-09-01"), 110000, 2.0, 115000, 118000, 0, 2.0, 0, 0, 0, 16.5, venta=1.9, recompra=1.1)
    a = [x for x in evaluar_semana(ind, 110000, c, estado(btc=1.0, btc_maximo=1.0, ventas_ciclo_actual=2)) if x.tipo == "venta"][0]
    assert a.titulo == "Vender 6% de tus BTC"
    assert "Venta n.º 3 del ciclo" in a.motivo and "Calendario: día 502 del halving" in a.motivo and "3% → 6%" in a.motivo
    a = [x for x in evaluar_semana(ind, 110000, c, estado(btc=0.52, btc_maximo=1.0, ventas_ciclo_actual=2)) if x.tipo == "venta"][0]
    assert "núcleo" in a.motivo and a.btc == pytest.approx(0.02)


# ------------------------------------------------------------------ rediseño (design system btc-strat)
def test_que_te_toca_hacer_muestra_la_pendiente_con_botones_o_lo_proximo(monkeypatch):
    from estrategia import panel
    c = cfg()
    ind = Indicadores(pd.Timestamp("2026-12-07"), 46650, 0.97, 50000, 90000, 0, 1.2, 0, 0, 0, 31.6, venta=1.9, recompra=1.0)
    e = estado(btc=0.6, btc_maximo=0.7, usdc=4140, pendientes={"C261208": {
        "tipo": "recompra", "titulo": "Recomprar 1/6 de los USDC", "usd": 690, "btc": 0.0148, "motivo": "Zona de piso.",
        "creada": "2026-12-08", "vence": "2026-12-21", "ultimo_aviso": "2026-12-08", "avisos": 1}})
    monkeypatch.setenv("SMTP_USER", "yo@gmail.com")
    h = panel.que_toca(e, c, ind, dt.date(2026, 12, 8), "Zona de piso: x")
    assert "Qué te toca hacer" in h and "Recomprar 1/6 de los USDC" in h and "USD 690" in h and "Vence el 21/12" in h
    assert "subject=%5BBTC%5D%20HECHO%20C261208" in h and "subject=%5BBTC%5D%20NO%20C261208" in h
    monkeypatch.delenv("SMTP_USER")
    assert "/hecho C261208" in panel.que_toca(e, c, ind, dt.date(2026, 12, 8), "Zona de piso: x")
    e["pendientes"] = {}
    h = panel.que_toca(e, c, ind, dt.date(2026, 12, 8), "Zona de piso: x")
    assert "Nada por ahora" in h and "Comprar USD 1.000 de BTC el 05/01" in h


def test_proximo_en_el_calendario_en_orden():
    from estrategia import panel
    c = cfg()
    c["ventas"]["calendario"] = {"desde": 450, "hasta": 700, "multiplicador": 2, "tope": 0.12}
    ind = Indicadores(pd.Timestamp("2026-12-07"), 46650, 0.97, 50000, 90000, 0, 1.2, 0, 0, 0, 31.6, venta=1.9, recompra=1.0)
    h = panel.proximos(estado(usdc=4140), c, ind, dt.date(2026, 12, 8))
    assert h.index("05/01/27") < h.index("red de seguridad") < h.index("ventana de venta") < h.index("calendario de ventas")


def test_mail_rediseñado_sin_emojis_de_estado_y_con_contraste():
    from estrategia import mensajes
    from estrategia.reglas import Accion, Condicion
    c = cfg()
    ind = Indicadores(pd.Timestamp("2029-10-08"), 138000, 2.0, 140000, 145000, 0, 2.05, 0, 0, 0, 18, venta=1.9, recompra=1.0)
    a = Accion("venta", "Vender 6% de tus BTC", usd=5150, btc=0.0373, motivo="Venta n.º 3 del ciclo.",
               condiciones=[Condicion("Euforia reciente", True, "MVRV 2,05"), Condicion("Ventana", False, "mes 30")], id="V291008")
    m = mensajes.email("Revisión semanal", [a], ind, 138000, estado(btc=0.6, btc_maximo=0.7), c, "yo@gmail.com")
    assert "Venta · zona de techo" in m and "Vender 6% de tus BTC" in m and "Por qué:" in m and "Las condiciones de hoy" in m
    assert "#00745c" in m and "#16a34a" not in m and "✅" not in m and "❌" not in m and "border-left" not in m
