"""Ajustes que podés prender o apagar desde Telegram o el mail sin tocar config.yml.

Se guardan en el estado (rama datos) y pisan a config.yml mientras estén. Hoy hay uno: el tope de la red de
seguridad (recompra.red_con_tope). La app te sugiere prenderlo cuando las condiciones del ciclo lo favorecen.
"""
from __future__ import annotations

import copy
import datetime as dt
import html
import re
from urllib.parse import quote

from .reglas import Indicadores, fm, precio_referencia
from .revision import senales

TOPE = "recompra.red_con_tope"


def aplicar(cfg: dict, estado: dict) -> dict:
    """config.yml con los ajustes que hiciste desde Telegram o el mail."""
    aj = estado.get("ajustes") or {}
    if not aj:
        return cfg
    c = copy.deepcopy(cfg)
    for ruta, valor in aj.items():
        if ruta == CALENDARIO:          # prendido: el de config.yml (o el probado); apagado: sin calendario
            c["ventas"]["calendario"] = ((cfg["ventas"].get("calendario") or CALENDARIO_PROBADO) if valor else None)
            continue
        seccion, clave = ruta.split(".")
        c.setdefault(seccion, {})[clave] = valor
    return c


CALENDARIO = "ventas.calendario_activo"
CALENDARIO_PROBADO = {"desde": 450, "hasta": 700, "multiplicador": 2, "tope": 0.12, "solo_en_fecha": False}


def cambiar_calendario(estado: dict, activar: bool | None, cfg: dict) -> str:
    """/calendario si · /calendario no · /calendario (consulta)."""
    if activar is None:
        c = aplicar(cfg, estado).get("ventas", {}).get("calendario")
        if c:
            return (f"Calendario de ventas: <b>activo</b> (días {c['desde']}–{c['hasta']} del halving, al "
                    f"{c.get('multiplicador', 2):g}×).\n/calendario no — apagarlo")
        return "Calendario de ventas: <b>apagado</b>.\n/calendario si — prenderlo"
    estado.setdefault("ajustes", {})[CALENDARIO] = activar
    for k, s in (estado.get("sugerencias") or {}).items():
        if k.startswith("calendario"):
            s["respondida"] = "si" if activar else "no"
    if activar:
        return ("Listo: <b>calendario de ventas activo</b>. Entre los días 450 y 700 después del halving, las ventas que "
                "el MVRV ya autoriza van al doble. Para apagarlo: /calendario no")
    return ("Listo: <b>calendario de ventas apagado</b>. Las ventas siguen la regla normal (creciente 1% → 6%). "
            "Para prenderlo: /calendario si")


def tope_activo(cfg: dict) -> bool:
    return bool(cfg.get("recompra", {}).get("red_con_tope"))


def cambiar_tope(estado: dict, activar: bool | None, cfg: dict, hoy: dt.date | None = None) -> str:
    """/tope si · /tope no · /tope (consulta)."""
    k = cfg.get("recompra", {}).get("proteccion_sobre_referencia", 1.5)
    if activar is None:
        efectivo = tope_activo(aplicar(cfg, estado))
        origen = " (lo activaste desde acá)" if (estado.get("ajustes") or {}).get(TOPE) else ""
        return (f"Tope de la red de seguridad: <b>{'activado' if efectivo else 'apagado'}</b>{origen}.\n"
                f"Con el tope, la red solo recompra por debajo del precio al que vendiste, salvo que el precio lo supere "
                f"en {k - 1:.0%} (ahí recompra para no quedar afuera).\n/tope si — activarlo · /tope no — apagarlo")
    estado.setdefault("ajustes", {})[TOPE] = activar
    for s in (estado.get("sugerencias") or {}).values():   # la sugerencia quedó respondida
        s["respondida"] = "si" if activar else "no"
    ref = precio_referencia(estado)
    if activar:
        return ("Listo: <b>activé el tope de la red de seguridad</b>. La red no va a recomprar más caro que tu precio de "
                f"venta{' (USD ' + fm(ref) + ')' if ref else ''}, salvo que el precio lo supere en {k - 1:.0%}. "
                "Para volver atrás: /tope no")
    return "Listo: el tope de la red de seguridad queda <b>apagado</b>. Para activarlo: /tope si"


def favorable(ind: Indicadores, estado: dict, cfg: dict, precio: float, df=None) -> str | None:
    """Explicación si hoy conviene prender el tope; None si no."""
    r = cfg["recompra"]
    if tope_activo(cfg):
        return None
    ref = precio_referencia(estado)
    desde = r.get("sugerir_tope_desde_mes", r["red_seguridad_meses"] - 3)
    if not ref or estado.get("usdc", 0) <= 1 or ind.meses_halving < desde or ind.mvrv < ind.recompra or precio <= ref:
        return None
    return (f"Van {ind.meses_halving:.0f} meses del halving y el piso no llegó (MVRV {fm(ind.mvrv, 2)}, recompra debajo de "
            f"{fm(ind.recompra, 2)}). Desde el mes {r['red_seguridad_meses']} la red de seguridad recompra 1/6 de tus "
            f"USD {fm(estado['usdc'])} por mes aunque no haya piso, y hoy lo haría a USD {fm(precio)}: "
            f"<b>{precio / ref - 1:.0%} más caro</b> que tu precio de venta (USD {fm(ref)}). Devolvería menos BTC de los que vendiste.\n\n"
            "Con el tope, la red espera a que el precio baje de tu precio de venta; si en cambio lo supera en "
            f"{r.get('proteccion_sobre_referencia', 1.5) - 1:.0%}, recompra igual para no quedar afuera. "
            "Es el escenario de \"ciclo largo\" de las pruebas de estrés, donde el tope ayuda; si el ciclo termina siendo un "
            "superciclo (nunca vuelve a bajar), el tope empeora el resultado."
            + ("\n\n" + senales(df, html_=True) if df is not None else ""))


def sugerir(ind: Indicadores, estado: dict, cfg: dict, precio: float, hoy: dt.date, cada_dias: int = 7, df=None) -> tuple | None:
    """La sugerencia a mandar hoy (nueva o recordatorio) o None. Una por ciclo; se recuerda hasta que respondas."""
    clave = f"tope-{estado.get('epoca_actual', '')}"
    sug = estado.setdefault("sugerencias", {})
    s = sug.get(clave)
    texto = favorable(ind, estado, cfg, precio, df)
    if s and s.get("respondida"):
        return None
    if not texto:
        if s:                       # dejó de convenir antes de que respondieras: no insisto
            s["respondida"] = "vencida"
        return None
    if s is None:
        sug[clave] = {"desde": hoy.isoformat(), "ultimo_aviso": hoy.isoformat()}
        return clave, texto, False
    if (hoy - dt.date.fromisoformat(s["ultimo_aviso"])).days >= cada_dias:
        s["ultimo_aviso"] = hoy.isoformat()
        return clave, texto, True
    return None


def mensaje(texto: str, recordatorio: bool, buzon: str | None, prompt: str | None = None) -> tuple:
    """(asunto, html_telegram, texto, html_mail, botones)."""
    asunto = ("🔔 Recordatorio — " if recordatorio else "🛡️ BTC: ") + "¿activar el tope de la red de seguridad?"
    plano = re.sub(r"<[^>]+>", "", texto)
    pr_tg = f"\n\n<b>Para revisarlo con la IA, pegá esto:</b>\n<pre>{html.escape(prompt)}</pre>" if prompt else ""
    html_tg = (f"🛡️ <b>{'Recordatorio: ' if recordatorio else ''}¿Activar el tope de la red de seguridad?</b>\n{texto}{pr_tg}\n\n"
               "Tocá un botón o mandá /tope si · /tope no. Te lo recuerdo cada semana mientras siga conviniendo.")
    txt = (f"¿Activar el tope de la red de seguridad?\n{plano}"
           + (f"\n\nPara revisarlo con la IA, pegá esto:\n{prompt}" if prompt else "") + "\n\nRespondé /tope si o /tope no.")
    botones = [[{"text": "✅ Activar tope", "callback_data": "tope:si"}, {"text": "✖️ Dejar como está", "callback_data": "tope:no"}]]
    bm = ""
    if buzon:
        def b(sub, txt_, color):
            url = f"mailto:{buzon}?subject={quote(sub)}&body={quote('Enviado desde el aviso de la app.')}"
            return (f"<a href='{url}' style='display:inline-block;background:{color};color:#fff;padding:10px 16px;"
                    f"border-radius:8px;text-decoration:none;font-weight:bold;margin:0 8px 8px 0'>{txt_}</a>")
        bm = "<p>" + b("[BTC] TOPE SI", "✅ Activar tope", "#00b894") + b("[BTC] TOPE NO", "✖️ Dejar como está", "#6b7280") + "</p>"
    html_mail = ("<div style='font-family:Arial,sans-serif;max-width:560px;margin:auto;padding:16px'>"
                 f"<h2 style='margin:0 0 8px'>🛡️ ¿Activar el tope de la red de seguridad?</h2>"
                 f"<p style='font-size:15px;line-height:1.5'>{texto.replace(chr(10), '<br>')}</p>"
                 + (f"<p><b>Para revisarlo con la IA, pegá esto:</b></p><pre style='white-space:pre-wrap;background:#f3f4f6;"
                    f"padding:12px;border-radius:8px;font-size:13px'>{html.escape(prompt)}</pre>" if prompt else "")
                 + f"{bm}"
                 "<p style='color:#888;font-size:12px'>El cambio se guarda en la app (no en config.yml) y lo podés deshacer "
                 "con /tope no o respondiendo [BTC] TOPE NO.</p></div>")
    return asunto, html_tg, txt, html_mail, botones


def interpretar_mail(texto: str) -> bool | None:
    m = re.search(r"\[BTC\]\s*TOPE\s+(SI|SÍ|NO)\b", texto, re.I)
    return None if not m else m.group(1).upper() != "NO"


def interpretar_mail_calendario(texto: str) -> bool | None:
    m = re.search(r"\[BTC\]\s*CALENDARIO\s+(SI|SÍ|NO)\b", texto, re.I)
    return None if not m else m.group(1).upper() != "NO"
