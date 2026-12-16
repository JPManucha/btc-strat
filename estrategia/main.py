"""Revisión diaria de la estrategia BTC por zonas.

Uso:
  python -m estrategia.main                 # revisión normal (la corre GitHub Actions cada día)
  python -m estrategia.main --forzar semanal --forzar mensual   # forzar revisiones (para probar)
  python -m estrategia.main --csv datos.csv --fecha 2025-03-10 --no-enviar  # simular una fecha sin internet
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import yaml

from . import ajustes, comandos, datos, mensajes, notificar, panel, pendientes, revision, salud
from .reglas import Accion, aplicar, evaluar_mes, evaluar_prestamo, evaluar_semana, indicadores, halvings, epoca

RAIZ = Path(__file__).resolve().parent.parent
ZONA = ZoneInfo("America/Argentina/Mendoza")


def cargar(ruta: Path, defecto=None):
    if not ruta.exists():
        return defecto
    return yaml.safe_load(ruta.read_text("utf-8")) if ruta.suffix in (".yml", ".yaml") else json.loads(ruta.read_text("utf-8"))


def registrar(filas: list[list], ruta: Path) -> None:
    nuevo = not ruta.exists()
    with ruta.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["fecha", "tipo", "titulo", "usd", "btc", "precio", "mvrv", "motivo"])
        w.writerows(filas)


def revisar(hoy: dt.date, df: pd.DataFrame, precio: float, estado: dict, cfg: dict,
            forzar: set[str] = frozenset()) -> list[tuple[str, list]]:
    """Corre las revisiones que tocan hoy. Devuelve [(titulo, acciones)] y actualiza el estado.

    Es la misma función que se usa en los tests de reproducción histórica.
    """
    fecha = pd.Timestamp(hoy)
    ind = indicadores(df, fecha, cfg, estado)
    # rendimiento de los USDC desde la última revisión
    ult = estado.get("ultima_revision")
    if ult:
        dias = (hoy - dt.date.fromisoformat(ult)).days
        if dias > 0:
            estado["usdc"] *= (1 + cfg["rendimiento_usdc_anual"]) ** (dias / 365)
    estado["ultima_revision"] = hoy.isoformat()
    # nueva época de halving: reinicia el contador de ventas
    e = str(halvings(cfg)[epoca(fecha, cfg)].year)
    if estado.get("epoca_actual") != e:
        estado["epoca_actual"], estado["ventas_ciclo_actual"] = e, 0

    salidas = []
    conf = cfg.get("confirmacion", {})
    confirmar, reemplazos = bool(conf.get("activa")), []
    mes = hoy.strftime("%Y-%m")
    if "mensual" in forzar or (hoy.day >= cfg["dia_de_aporte"] and estado.get("ultimo_mensual") != mes):
        acc = evaluar_mes(ind, precio, cfg, estado)
        estado["ultimo_mensual"] = mes
        salidas.append((f"Aporte de {hoy:%m/%Y}", acc))
        if confirmar:
            reemplazos += pendientes.crear(acc, hoy, estado)
        elif cfg["notificaciones"].get("registro_automatico"):
            aplicar(acc, estado, cfg["aporte_mensual_usd"], hoy)
    semana = f"{hoy.isocalendar().year}-W{hoy.isocalendar().week:02d}"
    # el lunes, o el primer día de la semana en que corra la app desde la hora de aviso: GitHub a veces
    # saltea las corridas programadas, y si el lunes ninguna caía después de las 9 se perdía el resumen de esa semana
    if "semanal" in forzar or estado.get("ultima_semanal") != semana:
        acc = evaluar_semana(ind, precio, cfg, estado)
        estado["ultima_semanal"] = semana
        if acc or cfg["notificaciones"].get("resumen_semanal"):
            salidas.append(("Revisión semanal", acc))
        if confirmar:
            reemplazos += pendientes.crear(acc, hoy, estado)
        elif cfg["notificaciones"].get("registro_automatico"):
            aplicar([a for a in acc if a.tipo != "adelanto"], estado, cfg["aporte_mensual_usd"], hoy)
    # avisos del préstamo: cuando cambia la situación, y si sigue igual, como mucho una vez por semana
    pres = evaluar_prestamo(precio, cfg, hoy, estado)
    if pres:
        clave = " | ".join(x.titulo for x in pres)
        ultima = estado.get("ultima_alerta_prestamo_fecha")
        dias = (hoy - dt.date.fromisoformat(ultima)).days if ultima else 999
        if clave != estado.get("ultima_alerta_prestamo") or dias >= 7:
            estado["ultima_alerta_prestamo"], estado["ultima_alerta_prestamo_fecha"] = clave, hoy.isoformat()
            salidas.append(("Aviso del préstamo", pres))
    # recordatorios de lo que todavía no confirmaste
    if confirmar:
        ids, vencidas = pendientes.para_recordar(hoy, estado, conf.get("recordar_cada_dias", 1))
        acc = [pendientes.como_accion(i, estado["pendientes"][i], precio) for i in ids]
        acc += [Accion("aviso", "Quedó sin confirmar", motivo=x) for x in reemplazos + vencidas]
        if acc:
            salidas.append(("Recordatorio: falta confirmar", acc))
    estado["_ind"] = ind  # para armar mensajes (no se guarda)
    return salidas


def html_escape(s: str) -> str:
    import html
    return html.escape(s)


def avisar_salud(estado: dict, enviar) -> None:
    """Registra cómo anduvieron los canales y manda las alertas del health check (una vez por problema)."""
    for canal, (ok, err) in notificar.CANALES.items():
        salud.registrar(estado, canal, ok, err)
    notificar.CANALES.clear()
    for titulo, texto, _ in salud.evaluar(estado):
        enviar(f"BTC: {titulo}", f"<b>{html_escape(titulo)}</b>\n{html_escape(texto)}", f"{titulo}\n{texto}")
    for canal, (ok, err) in notificar.CANALES.items():   # si el aviso salió por un solo canal, queda registrado
        salud.registrar(estado, canal, ok, err)
    notificar.CANALES.clear()


def ping(ok: bool) -> None:
    """'Hombre muerto': si configurás HEALTHCHECK_URL (healthchecks.io, gratis), te avisa si la app deja de correr."""
    url = os.getenv("HEALTHCHECK_URL")
    if url:
        try:
            import requests
            requests.get(url + ("" if ok else "/fail"), timeout=10)
        except Exception:  # noqa: BLE001
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forzar", action="append", default=[], choices=["semanal", "mensual"])
    ap.add_argument("--csv", help="usar un CSV local de Coin Metrics en vez de la API")
    ap.add_argument("--fecha", help="fecha a simular (AAAA-MM-DD)")
    ap.add_argument("--no-enviar", action="store_true", help="mostrar los mensajes en pantalla sin enviarlos")
    ap.add_argument("--panel", help="dónde guardar el panel HTML (por defecto panel.html del repo)")
    ap.add_argument("--estado", help="archivo de estado a usar (por defecto estado.json del repo)")
    ap.add_argument("--config", help="archivo de configuración (por defecto config.yml del repo)")
    a = ap.parse_args(argv)

    cfg = cargar(Path(a.config) if a.config else RAIZ / "config.yml")
    ruta_estado = Path(a.estado) if a.estado else RAIZ / "estado.json"
    estado = cargar(ruta_estado)
    hoy = dt.date.fromisoformat(a.fecha) if a.fecha else dt.datetime.now(ZONA).date()
    enviar = ((lambda s, h, t, m=None, bt=None, adj=None: notificar.enviar(s, h, t, cfg, m, bt, adj)) if not a.no_enviar
              else (lambda s, h, t, m=None, bt=None, adj=None: print(f"\n=== {s}\n{t}" + (f"\n[adjunto: {adj}]" if adj else "")) or ["pantalla"]))

    aporte = cfg["aporte_mensual_usd"]
    # 1) comandos y botones de Telegram
    respuestas = []
    if not a.no_enviar and notificar.telegram_activo():
        try:
            textos, estado["telegram_offset"] = notificar.leer_comandos(estado.get("telegram_offset", 0))
            respuestas = [comandos.procesar(t, estado, aporte, cfg) for t in textos]
            salud.registrar(estado, "telegram", True)
        except Exception as ex:  # noqa: BLE001
            print("No pude leer Telegram:", ex, file=sys.stderr)
            salud.registrar(estado, "telegram", False, str(ex))
    # 1b) confirmaciones que mandaste por mail
    if not a.no_enviar and notificar.email_activo() and cfg.get("confirmacion", {}).get("activa"):
        try:
            vistos = estado.setdefault("mails_procesados", [])
            for mid, texto in notificar.leer_confirmaciones_mail(vistos):
                vistos.append(mid)
                cl = ajustes.interpretar_mail_calendario(texto)
                if cl is not None:
                    respuestas.append(ajustes.cambiar_calendario(estado, cl, cfg))
                    continue
                tp = ajustes.interpretar_mail(texto)
                if tp is not None:
                    respuestas.append(ajustes.cambiar_tope(estado, tp, cfg))
                    continue
                rev = revision.interpretar_mail(texto)
                if rev:
                    respuestas.append(revision.marcar_revisada(estado, rev))
                    continue
                r = pendientes.interpretar(texto)
                if r:
                    verbo, pid, u, b = r
                    respuestas.append(pendientes.confirmar(pid, estado, aporte, u, b, "mail") if verbo == "hecho"
                                      else pendientes.descartar(pid, estado))
            del vistos[:-100]
            salud.registrar(estado, "imap", True)
        except Exception as ex:  # noqa: BLE001
            print("No pude leer el mail:", ex, file=sys.stderr)
            salud.registrar(estado, "imap", False, str(ex))

    # fuera del horario de avisos solo se procesan confirmaciones
    ahora = dt.datetime.now(ZONA)
    if not a.fecha and not a.forzar and ahora.hour < cfg.get("hora_de_aviso", 9) and "__PANEL__" not in respuestas:
        for r in respuestas:
            if r and r not in ("__ESTADO__", "__PANEL__"):
                notificar.responder(r, cfg)
        if not a.no_enviar:
            avisar_salud(estado, enviar)
            ruta_estado.write_text(json.dumps(estado, indent=2, ensure_ascii=False), "utf-8")
            ping(True)
        return 0

    # Reserve Risk (confirmador de compras): una consulta por día, BGeometrics limita el plan gratis
    rr = estado.get("reserve_risk") or {}
    if not a.csv and rr.get("consultado") != ahora.date().isoformat():
        try:
            v, f = datos.reserve_risk()
            estado["reserve_risk"] = {"valor": v, "fecha": f, "consultado": ahora.date().isoformat()}
            salud.registrar(estado, "bgeometrics", True)
        except Exception as ex:  # noqa: BLE001 - es solo informativo
            print("No pude leer el Reserve Risk:", ex, file=sys.stderr)
            salud.registrar(estado, "bgeometrics", False, str(ex))

    # 2) datos
    desde = (pd.Timestamp(hoy) - pd.Timedelta(days=1500)).date()
    desde = min(desde, halvings(cfg)[max(0, epoca(pd.Timestamp(hoy), cfg) - 1)].date())
    try:
        df = datos.leer_csv(a.csv) if a.csv else datos.descargar_serie(desde)
        if not a.csv:
            salud.registrar(estado, "coinmetrics", True)
    except Exception as ex:  # noqa: BLE001
        print("No pude descargar datos de Coin Metrics:", ex, file=sys.stderr)
        if not a.no_enviar:   # se avisa por el health check (una vez), no en cada corrida
            salud.registrar(estado, "coinmetrics", False, str(ex))
            avisar_salud(estado, enviar)
            ruta_estado.write_text(json.dumps(estado, indent=2, ensure_ascii=False), "utf-8")
            ping(False)
        return 0
    df = df[df.index < pd.Timestamp(hoy)]
    if not a.csv:
        atraso = (pd.Timestamp(hoy) - df.index[-1]).days
        salud.registrar(estado, "datos_frescos", atraso <= 3, f"el último dato es del {df.index[-1]:%d/%m/%Y} ({atraso} días)")
    vivo = datos.precio_actual() if not a.csv else None
    if not a.csv:
        salud.registrar(estado, "coingecko", vivo is not None, "sin respuesta")
    precio = vivo or float(df["precio"].iloc[-1])

    # 3) revisión
    cfg = ajustes.aplicar(cfg, estado)        # lo que activaste desde Telegram o el mail pisa a config.yml
    salidas = revisar(hoy, df, precio, estado, cfg, set(a.forzar))
    ind = estado.pop("_ind")
    alertas_modelo = revision.evaluar(df, ind, estado, cfg, hoy, precio)
    # panel: resumen + gráficos + simulador
    ruta_panel = Path(a.panel) if a.panel else RAIZ / "panel.html"
    try:
        ruta_panel.write_text(panel.generar(df, estado, cfg, ind, precio, hoy), "utf-8")
    except Exception as ex:  # noqa: BLE001
        print("No pude generar el panel:", ex, file=sys.stderr)
        ruta_panel = None
    filas = []
    for titulo, acciones in salidas:
        asunto, html_msg, texto = mensajes.armar(titulo, acciones, ind, precio, estado, cfg)
        adj = str(ruta_panel) if (ruta_panel and titulo == "Revisión semanal"
                                  and cfg["notificaciones"].get("panel_semanal", True)) else None
        usados = enviar(asunto, html_msg, texto,
               mensajes.email(titulo, acciones, ind, precio, estado, cfg, os.getenv("SMTP_USER")),
               mensajes.botones(acciones), adj)
        if not usados:
            print("AVISO: no hay Telegram ni mail configurados; el mensaje no se mandó. "
                  "Revisá los secrets TELEGRAM_* y SMTP_*/EMAIL_TO.", file=sys.stderr)
        filas += [[hoy.isoformat(), x.tipo, x.titulo, round(x.usd, 2), round(x.btc, 8), round(precio), round(ind.mvrv, 3), x.motivo] for x in acciones]
    # alertas de revisión del modelo: se mandan con el texto para la IA y se recuerdan hasta /revisado
    buzon = os.getenv("SMTP_USER")
    for clave, titulo, texto in alertas_modelo:
        pr = revision.prompt_claude(titulo, texto, ind, estado, cfg, precio, hoy)
        revision.registrar_pendiente(estado, clave, titulo, texto, pr, hoy)
        asunto, h, t, m, bt = revision.mensaje(clave, estado["revisiones_pendientes"][clave], buzon)
        enviar(asunto, h, t, m, bt)
    sug = ajustes.sugerir(ind, estado, cfg, precio, hoy, df=df)
    if sug:
        plano = re.sub(r"<[^>]+>", "", sug[1])
        pr = revision.prompt_claude("Sugerencia: activar el tope de la red de seguridad", plano, ind, estado, cfg, precio, hoy)
        enviar(*ajustes.mensaje(sug[1], sug[2], buzon, pr))
    cada = cfg.get("revision_modelo", {}).get("recordar_cada_dias", 3)
    for clave in revision.para_recordar(estado, hoy, cada):
        asunto, h, t, m, bt = revision.mensaje(clave, estado["revisiones_pendientes"][clave], buzon, recordatorio=True)
        enviar(asunto, h, t, m, bt)
    for r in respuestas:
        if r == "__ESTADO__":
            r = mensajes.contexto(ind, precio, estado, cfg)
        if r == "__PANEL__":
            if ruta_panel and not a.no_enviar:
                if notificar.telegram_activo():
                    notificar.enviar_documento(str(ruta_panel), "Panel al día de hoy. Abrilo en el navegador.")
                elif notificar.email_activo():
                    notificar.enviar_email("BTC: panel", "Te adjunto el panel.", "Te adjunto el panel.", None, str(ruta_panel))
            continue
        if r and not a.no_enviar:
            notificar.responder(r, cfg)
    if filas and not a.no_enviar:
        registrar(filas, RAIZ / "registro.csv")
    if not a.no_enviar:
        avisar_salud(estado, enviar)
        ping(True)
    if not a.no_enviar and not a.fecha:
        ruta_estado.write_text(json.dumps(estado, indent=2, ensure_ascii=False), "utf-8")
    if not salidas:
        print(f"{hoy}: sin novedades (MVRV {ind.mvrv:.2f}, BTC {precio:,.0f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
