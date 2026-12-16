"""Préstamo: matriz de cuándo cancelar, comprar o pagar, y ampliar la deuda.
Los números esperados son los de la planilla "Matriz para cancelar préstamo Nexo" (dic-2026)."""
import copy
import datetime as dt
from pathlib import Path

import pytest
import yaml

from estrategia import deuda

RAIZ = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((RAIZ / "tests" / "config_prueba.yml").read_text("utf-8"))
M = deuda.DEFECTOS_MATRIZ
# escenario de la planilla: 0,052976 BTC propios, deuda previa 600, USD 1.292 para comprar BTC a 47.045
KW = dict(precio_entrada=47045, btc_propio=0.052976, deuda_previa=600, apalancado_usd=1292, tasa=0.1253, m=M)


@pytest.mark.parametrize("suba,dias,ganancia,ltv,accion", [
    (0.20, 45, 223, 0.42, "cancelar"),
    (0.20, 120, 190, 0.43, "mantener"),
    (0.20, 365, 81, 0.47, "cerrar"),
    (0.0, 45, -33, 0.51, "esperar"),
    (0.10, 45, 95, 0.46, "mantener"),
    (-0.30, 30, -410, 0.72, "bajar"),
    (-0.20, 120, -322, 0.65, "bajar"),
    (1.0, 45, 1246, 0.25, "cancelar"),
])
def test_matriz_igual_a_la_planilla(suba, dias, ganancia, ltv, accion):
    e = deuda.escenario(suba, dias, **KW)
    assert e.ganancia_usd == pytest.approx(ganancia, abs=1.5)
    assert e.ltv == pytest.approx(ltv, abs=0.006)
    assert e.accion == accion


def test_matriz_completa_tiene_todas_las_celdas():
    c = copy.deepcopy(CFG)
    c["prestamo"]["apalancado_usd"] = 1292
    mx = deuda.matriz(c, btc_propio=0.052976, precio_entrada=47045)
    assert len(mx) == len(deuda.SUBAS) and all(len(f) == len(deuda.DIAS) for f in mx)
    # más días, menos ganancia: el interés corre
    fila = mx[deuda.SUBAS.index(0.20)]
    assert all(a.ganancia_usd > b.ganancia_usd for a, b in zip(fila, fila[1:]))


def test_ampliacion_maxima():
    assert deuda.ampliacion_maxima(5000, 1500, 0.40) == pytest.approx(833, abs=1)
    # comprar con el préstamo y llegar a 50% desde la cartera de la conversación: ~USD 1.292
    assert deuda.ampliacion_maxima(2492.25, 600, 0.50) == pytest.approx(1292, abs=1)
    assert deuda.ampliacion_maxima(2000, 1500, 0.40) == 0


def _cfg(**p):
    c = copy.deepcopy(CFG)
    c["prestamo"].update({"activo": True, "monto_usd": 600, "colateral_btc": 0.0257, "fecha": "2026-12-06",
                          "precio_entrada": 46650, "apalancado_usd": 0, **p})
    return c


EST = {"btc": 0.02, "usdc": 0.0, "ventas_ciclo_actual": 0}
HOY = dt.date(2026, 12, 15)


def test_zona():
    assert deuda.zona(0.9, 2.2, 1.0, EST) == "piso"
    assert deuda.zona(2.5, 2.2, 1.0, EST) == "techo"
    assert deuda.zona(1.5, 2.2, 1.0, {**EST, "ventas_ciclo_actual": 2}) == "techo"
    assert deuda.zona(1.5, 2.2, 1.0, EST) == "neutral"


def test_en_piso_con_ltv_bajo_conviene_comprar_y_ampliar():
    d = deuda.decidir(90000, 0.9, 2.2, 1.0, _cfg(), {**EST, "usdc": 2000}, HOY)
    assert d.zona == "piso" and d.comprar_o_pagar == "comprar"
    assert d.ampliar_usd > 0
    # después de ampliar queda justo en el tope
    l = (d.deuda_usd + d.ampliar_usd) / (d.garantia_btc * 90000 + d.ampliar_usd * (1 - M["spread"]))
    assert l == pytest.approx(0.40, abs=0.001)


def test_en_techo_se_paga_y_nunca_se_amplia():
    d = deuda.decidir(90000, 2.5, 2.2, 1.0, _cfg(), {**EST, "usdc": 5000}, HOY)
    assert d.comprar_o_pagar == "pagar" and d.ampliar_usd == 0
    assert "techo" in d.motivo_ampliar


def test_con_ltv_alto_se_paga_aunque_este_barato():
    d = deuda.decidir(36000, 0.9, 2.2, 1.0, _cfg(), EST, HOY)   # 600 / (0,0257 × 36.000) ≈ 65%
    assert d.ltv > 0.60 and d.comprar_o_pagar == "pagar" and d.ampliar_usd == 0


def test_neutral_paga_y_no_amplia():
    d = deuda.decidir(60000, 1.5, 2.2, 1.0, _cfg(), EST, HOY)
    assert d.comprar_o_pagar == "pagar" and d.ampliar_usd == 0


def test_sin_prestamo_activo_no_decide():
    assert deuda.decidir(60000, 1.5, 2.2, 1.0, _cfg(activo=False), EST, HOY) is None
    assert deuda.decidir(60000, 1.5, 2.2, 1.0, _cfg(), {**EST, "prestamo_saldado": True}, HOY) is None


def test_con_parte_apalancada_marca_donde_estas_en_la_matriz():
    # 600 previos + 1.292 apalancados; la garantía de config ya incluye lo comprado
    comprado = 1292 * (1 - M["spread"]) / 47045
    c = _cfg(apalancado_usd=1292, precio_entrada=47045, colateral_btc=0.052976 + comprado, fecha="2026-11-01")
    d = deuda.decidir(47045 * 1.2, 1.5, 2.2, 1.0, c, EST, dt.date(2026, 12, 16))   # +20% a los 45 días
    assert d.hoy.accion == "cancelar"
    assert d.hoy.ganancia_usd == pytest.approx(223, abs=1.5)


def test_panel_trae_la_pestana_del_prestamo():
    from estrategia import panel_prestamo
    h = panel_prestamo.seccion(60000, 1.5, 2.2, 1.0, _cfg(), EST, HOY)
    assert "Matriz: cuándo cancelar" in h and "¿Qué hacer hoy?" in h and "Calculadora" in h
    assert 'id="pdata"' in h.replace("'", '"')


def test_resumen_semanal_sale_aunque_el_lunes_no_haya_corrido():
    """GitHub saltea corridas: si el lunes no hubo ninguna desde las 9, el resumen sale el primer día que corra."""
    import pandas as pd
    from estrategia.datos import leer_csv
    from estrategia.main import revisar
    df = leer_csv(str(RAIZ / "tests" / "btc_2015_2026.csv"))
    c = copy.deepcopy(CFG)
    c["prestamo"]["activo"] = False
    c["confirmacion"]["activa"] = False
    c["notificaciones"]["resumen_semanal"] = True
    martes = dt.date(2024, 3, 12)
    e = {"btc": 0.1, "usdc": 0.0, "btc_maximo": 0.1, "deuda_adelanto_usd": 0.0, "aportado_usd": 0.0,
         "ultimo_mensual": "2024-03", "ultima_semanal": "2024-W10", "ultima_alerta_prestamo": "",
         "telegram_offset": 0, "epocas_cerradas": {}, "ventas_ciclo_actual": 0}
    d = df[df.index < pd.Timestamp(martes)]
    sal = revisar(martes, d, float(d["precio"].iloc[-1]), e, c, set())
    assert any(t == "Revisión semanal" for t, _ in sal) and e["ultima_semanal"] == "2024-W11"
    # el miércoles ya no se repite
    sal = revisar(martes + dt.timedelta(days=1), d, float(d["precio"].iloc[-1]), e, c, set())
    assert not any(t == "Revisión semanal" for t, _ in sal)
