"""Alertas de revisión del modelo: situaciones en las que los supuestos de la estrategia pueden estar fallando.

No cambian ninguna regla. Avisan una sola vez por situación (y por ciclo) y traen un texto listo
para pegar en Claude con el contexto del momento.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from .reglas import Indicadores, epoca, fm, halvings, precio_referencia, texto_recompra, texto_venta


def _meses(d: pd.Timestamp, m: float) -> pd.Timestamp:
    return d + pd.Timedelta(days=m * 30.44)


# Señales que distinguen un superciclo de un ciclo que solo se atrasó. El modelo no las tiene (o no hay historia
# suficiente para probarlas), así que van como lista para mirar antes de decidir.
SENALES_EXTERNAS = [
    ("Holders de largo plazo (LTH supply)", "si siguen acumulando después del techo apunta a superciclo; si bajan fuerte, "
     "están distribuyendo como en un techo normal", "BGeometrics, Glassnode, CheckOnChain"),
    ("Flujos de los ETF spot", "entradas netas sostenidas por semanas = demanda nueva que no estaba en ciclos anteriores",
     "Farside Investors"),
    ("Apalancamiento (funding y open interest)", "máximos con funding bajo = suba sana; funding muy alto y OI récord = "
     "euforia apalancada, típica de techo", "Coinglass"),
    ("Liquidez global (M2, tasas de la Fed)", "expansión de liquidez acompañó las subas largas; endurecimiento, los bear",
     "TradingView, indicador GLOBAL M2; anuncios de la Fed"),
]


def tendencia_realizado(df: pd.DataFrame, dias: int = 90) -> float | None:
    """Cambio del precio realizado (precio ÷ MVRV) en los últimos `dias`: capital nuevo entrando."""
    r = (df["precio"] / df["mvrv"]).dropna()
    if len(r) <= dias:
        return None
    return float(r.iloc[-1] / r.iloc[-dias - 1] - 1)


def senales(df: pd.DataFrame, html_: bool = False) -> str:
    """Lista de qué mirar antes de decidir si es superciclo (texto plano o HTML)."""
    t = tendencia_realizado(df)
    lineas = []
    if t is not None:
        lectura = ("entra capital nuevo rápido, apunta a superciclo" if t > 0.2 else
                   "sube moderado, no distingue" if t >= 0.05 else "casi quieto: no está entrando capital nuevo")
        lineas.append(f"Precio realizado: {t:+.0%} en 90 días ({lectura}).")
    lineas += [f"{n}: {q} ({f})." for n, q, f in SENALES_EXTERNAS]
    if html_:
        return "<b>Qué mirar antes de decidir:</b>\n" + "\n".join("• " + html_esc(x) for x in lineas)
    return "Qué mirar antes de decidir:\n" + "\n".join("- " + x for x in lineas)


def evaluar(df: pd.DataFrame, ind: Indicadores, estado: dict, cfg: dict, hoy: dt.date, precio: float) -> list[tuple[str, str, str]]:
    """Devuelve [(clave, título, explicación)] de las alertas nuevas (las ya avisadas no se repiten)."""
    rc = cfg.get("revision_modelo", {})
    if not rc.get("activa", True) or df.empty:
        return []
    hv = halvings(cfg)
    ep = epoca(pd.Timestamp(hoy), cfg)
    h0 = hv[ep]
    tag = str(h0.year)
    a, b = cfg["ventas"]["meses_desde_halving"]
    m = ind.meses_halving
    nuevas = []

    # 1) posible superciclo: ya se vendió y, pasada la ventana, el precio sigue muy por encima del precio de venta
    ref = precio_referencia(estado)
    k = rc.get("superciclo_sobre_referencia", 1.3)
    ult28 = df["precio"].iloc[-28:]
    if ref and m > b and len(ult28) >= 20 and ult28.min() > ref * k:
        nuevas.append((f"superciclo-{tag}", "Posible superciclo",
                       f"Pasada la ventana de venta, el precio estuvo las últimas 4 semanas arriba de USD {fm(ref * k)} "
                       f"(más de {k - 1:.0%} sobre tu precio de referencia de venta, USD {fm(ref)}). Es el escenario donde "
                       "la estrategia pierde contra el DCA: el techo pudo no haber sido el techo. También puede ser un "
                       "ciclo que se atrasó: con precio y MVRV no se distinguen.\n\n" + senales(df)))

    # 2) ciclo débil: terminó la ventana sin que el MVRV llegara al umbral de venta
    ventana = df[(df.index >= _meses(h0, a)) & (df.index <= _meses(h0, b))]
    if m > b and len(ventana) > 60 and ventana["mvrv"].max() < ind.venta:
        nuevas.append((f"ciclo_debil-{tag}", "Ciclo más débil que lo extrapolado",
                       f"Terminó la ventana de venta (meses {a}–{b}) y el MVRV máximo fue {fm(ventana['mvrv'].max(), 2)}, "
                       f"debajo del umbral de venta {fm(ind.venta, 2)}: no hubo ventas. Puede que los techos se estén "
                       "achicando más rápido que lo que supone la extrapolación."))

    # 3) piso que no llega: mes 40+ sin que el MVRV haya bajado del umbral de recompra
    despues = df[df.index > _meses(h0, b)]
    pm = rc.get("meses_sin_piso", 40)
    if m >= pm and len(despues) > 60 and despues["mvrv"].min() >= ind.recompra:
        nuevas.append((f"sin_piso-{tag}", "El piso del ciclo no llega",
                       f"Pasaron {m:.0f} meses del halving y el MVRV no bajó del umbral de recompra {fm(ind.recompra, 2)} "
                       f"(mínimo desde la ventana: {fm(despues['mvrv'].min(), 2)}). Se rompe el patrón de bear market: "
                       f"tenés USD {fm(estado.get('usdc', 0))} en USDC esperando."))

    # 4) techo fuera de escala: euforia mucho mayor que la extrapolada
    f = rc.get("techo_sobre_umbral", 1.5)
    if a <= m <= b and ind.mvrv_max90 > ind.venta * f:
        nuevas.append((f"techo_extremo-{tag}", "Euforia fuera de escala",
                       f"El MVRV llegó a {fm(ind.mvrv_max90, 2)}, más de {f - 1:.0%} sobre el umbral de venta "
                       f"{fm(ind.venta, 2)}. El ciclo es más fuerte que lo extrapolado: conviene revisar si el umbral y "
                       "el ritmo de venta siguen teniendo sentido."))

    # 5) cambio de época: nuevo halving
    if estado.get("ultima_epoca_revisada") != tag:
        if estado.get("ultima_epoca_revisada"):
            nuevas.append((f"nueva_epoca-{tag}", f"Nuevo ciclo: halving de {h0:%m/%Y}",
                           f"Empezó un ciclo nuevo. Los umbrales quedan en venta {fm(ind.venta, 2)} y recompra "
                           f"{fm(ind.recompra, 2)}. Revisá que la fecha estimada del próximo halving en config.yml siga "
                           "siendo correcta y que el techo y el piso del ciclo que terminó se hayan registrado bien."))
        estado["ultima_epoca_revisada"] = tag

    # 6) datos raros: saltos de un día que suelen ser errores del proveedor
    if len(df) >= 2:
        p0, p1 = df["precio"].iloc[-2], df["precio"].iloc[-1]
        v0, v1 = df["mvrv"].iloc[-2], df["mvrv"].iloc[-1]
        if abs(p1 / p0 - 1) > rc.get("salto_precio", 0.3) or abs(v1 / v0 - 1) > rc.get("salto_mvrv", 0.25):
            d = df.index[-1].date().isoformat()
            nuevas.append((f"datos_raros-{d}", "Salto raro en los datos",
                           f"Del {df.index[-2]:%d/%m} al {df.index[-1]:%d/%m} el precio pasó de {fm(p0)} a {fm(p1)} y el "
                           f"MVRV de {fm(v0, 2)} a {fm(v1, 2)}. Puede ser un error del proveedor: verificá antes de operar."))

    # 7) el ciclo se salió de fecha: el calendario de ventas apuesta a que el techo cae cerca del día 500
    if cfg["ventas"].get("calendario"):
        from .ciclo import hitos
        for nombre, detalle, ok in hitos(df, pd.Timestamp(hoy) + pd.Timedelta(days=1), cfg):
            if ok is False:
                nuevas.append((f"fuera_de_fecha-{tag}-{nombre.lower()}", "El ciclo se salió de fecha",
                               f"{nombre} del ciclo: {detalle}. El calendario de ventas vende al doble entre los días "
                               f"{cfg['ventas']['calendario']['desde']} y {cfg['ventas']['calendario']['hasta']} del "
                               "halving porque los techos cayeron cerca del día 535. Si el ciclo se corrió, ese calendario "
                               "puede vender fuerte en el momento equivocado: conviene apagarlo (/calendario no). "
                               "El resto de la estrategia (MVRV, núcleo, recompras) sigue igual."))

    avisadas = estado.setdefault("alertas_modelo", {})
    salida = []
    for clave, titulo, texto in nuevas:
        if clave not in avisadas:
            avisadas[clave] = hoy.isoformat()
            salida.append((clave, titulo, texto))
    return salida


def prompt_claude(titulo: str, texto: str, ind: Indicadores, estado: dict, cfg: dict, precio: float, hoy: dt.date) -> str:
    """Texto para pegar en Claude con todo el contexto necesario."""
    ref = precio_referencia(estado)
    a, b = cfg["ventas"]["meses_desde_halving"]
    return (
        f"Tengo una estrategia de BTC por zonas: DCA de USD {cfg['aporte_mensual_usd']:.0f}/mes, en la zona de techo "
        f"{texto_venta(cfg)} (MVRV máx. 90 días ≥ umbral extrapolado, "
        f"meses {a}–{b} post-halving, precio ≥ 75% del máximo de 6 meses y debajo de su media de 20 días, núcleo "
        f"{cfg['ventas']['nucleo']:.0%}), pausa del aporte desde la primera venta hasta el piso, {texto_recompra(cfg)}.\n"
        f"Hoy {hoy:%d/%m/%Y}: BTC USD {precio:,.0f}, MVRV {ind.mvrv:.2f}, umbral de venta {ind.venta:.2f}, umbral de "
        f"recompra {ind.recompra:.2f}, {ind.meses_halving:.1f} meses desde el halving. Tengo {estado.get('btc', 0):.6f} BTC "
        f"y USD {estado.get('usdc', 0):,.0f} en USDC"
        + (f" (precio de referencia de venta USD {ref:,.0f})" if ref else "") + ".\n"
        f"La app me alertó: «{titulo}: {texto}»\n"
        + ("Buscá datos actuales de las señales de la lista (holders de largo plazo, flujos de ETF, funding y open "
           "interest, liquidez global) y decime si apuntan a un superciclo o a un ciclo que se atrasó, y qué harías con el "
           "tope de la red de seguridad.\n" if "superciclo" in titulo.lower() or "tope" in titulo.lower() else "")
        + "Sé crítico: ¿siguen siendo válidos los supuestos de la estrategia en esta situación? ¿Qué riesgos ves, qué "
        "ajustarías y cómo lo probarías con datos antes de cambiar algo?"
    )


# ---- recordatorio hasta que la marques como revisada -------------------------------------------------------

def registrar_pendiente(estado: dict, clave: str, titulo: str, texto: str, prompt: str, hoy: dt.date) -> None:
    """Guarda la alerta (con el texto para la IA) para recordarla hasta que respondas /revisado."""
    estado.setdefault("revisiones_pendientes", {})[clave] = {
        "titulo": titulo, "texto": texto, "prompt": prompt,
        "desde": hoy.isoformat(), "ultimo_aviso": hoy.isoformat(), "recordatorios": 0}


def para_recordar(estado: dict, hoy: dt.date, cada_dias: int = 3) -> list[str]:
    """Claves de las revisiones sin marcar cuyo último aviso fue hace `cada_dias` o más. Actualiza la fecha de aviso."""
    salida = []
    for clave, r in estado.get("revisiones_pendientes", {}).items():
        if (hoy - dt.date.fromisoformat(r["ultimo_aviso"])).days >= cada_dias:
            r["ultimo_aviso"] = hoy.isoformat()
            r["recordatorios"] = r.get("recordatorios", 0) + 1
            salida.append(clave)
    return salida


def marcar_revisada(estado: dict, clave: str | None = None) -> str:
    """Deja de recordar una revisión (o todas si no se indica cuál)."""
    pend = estado.get("revisiones_pendientes", {})
    if not pend:
        return "No tenés revisiones del modelo pendientes."
    if clave is None:
        if len(pend) > 1:
            return ("Tenés varias revisiones pendientes; indicá cuál:\n"
                    + "\n".join(f"<code>/revisado {k}</code> — {html_esc(v['titulo'])}" for k, v in pend.items())
                    + "\n<code>/revisado todas</code> — marcar todas")
        clave = next(iter(pend))
    if clave.lower() == "todas":
        n = len(pend)
        pend.clear()
        return f"Listo: marqué {n} revisiones como hechas. No te las vuelvo a recordar."
    if clave not in pend:
        return f"No encuentro la revisión <code>{html_esc(clave)}</code>. Mirá /pendientes."
    titulo = pend.pop(clave)["titulo"]
    return f"Listo: «{html_esc(titulo)}» quedó revisada. No te la vuelvo a recordar."


def interpretar_mail(texto: str) -> str | None:
    """'[BTC] REVISADO <clave>' en el asunto → clave."""
    import re
    m = re.search(r"\[BTC\]\s*REVISADO\s+(\S+)", texto, re.I)
    return m.group(1) if m else None


def html_esc(s: str) -> str:
    import html
    return html.escape(str(s), quote=False)


def mensaje(clave: str, r: dict, buzon: str | None = None, recordatorio: bool = False) -> tuple:
    """(asunto, html_telegram, texto, html_mail, botones) para la alerta o su recordatorio."""
    titulo, texto, pr = r["titulo"], r["texto"], r["prompt"]
    if recordatorio:
        dias = (dt.date.fromisoformat(r["ultimo_aviso"]) - dt.date.fromisoformat(r["desde"])).days
        asunto = f"🔔 Recordatorio — revisión del modelo: {titulo}"
        cab = f"🔔 <b>Recordatorio: revisión del modelo pendiente</b> (desde hace {dias} días)\n<b>{html_esc(titulo)}</b>"
        cab_t = f"Recordatorio: revisión del modelo pendiente (desde hace {dias} días)\n{titulo}"
    else:
        asunto = f"🧭 BTC: revisión del modelo — {titulo}"
        cab = f"🧭 <b>Revisión del modelo: {html_esc(titulo)}</b>"
        cab_t = f"Revisión del modelo: {titulo}"
    pie = (f"Cuando lo revises, tocá el botón o mandá <code>/revisado {clave}</code>. "
           "Hasta entonces te lo recuerdo.")
    html_tg = (f"{cab}\n{html_esc(texto)}\n\n<b>Para revisarlo con la IA, pegá esto:</b>\n<pre>{html_esc(pr)}</pre>\n\n{pie}")
    txt = (f"{cab_t}\n{texto}\n\nPara revisarlo con la IA, pegá esto:\n{pr}\n\n"
           f"Cuando lo revises, mandá /revisado {clave}. Hasta entonces te lo recuerdo.")
    boton_mail = ""
    if buzon:
        from urllib.parse import quote
        url = f"mailto:{buzon}?subject={quote(f'[BTC] REVISADO {clave}')}&body={quote('Ya lo revisé.')}"
        boton_mail = (f"<p><a href='{url}' style='display:inline-block;background:#00b894;color:#fff;padding:10px 16px;"
                      "border-radius:8px;text-decoration:none;font-weight:bold'>✅ Ya lo revisé</a></p>")
        if clave.startswith("fuera_de_fecha"):
            u2 = f"mailto:{buzon}?subject={quote('[BTC] CALENDARIO NO')}&body={quote('Apagar el calendario de ventas.')}"
            boton_mail = (f"<p><a href='{u2}' style='display:inline-block;background:#c2410c;color:#fff;padding:10px 16px;"
                          "border-radius:8px;text-decoration:none;font-weight:bold;margin-right:8px'>📅 Apagar calendario</a></p>"
                          + boton_mail)
    html_mail = (
        "<div style='font-family:Arial,sans-serif;max-width:560px;margin:auto;padding:16px'>"
        f"<h2 style='margin:0 0 8px'>{'🔔 Recordatorio: revisión pendiente' if recordatorio else '🧭 Revisión del modelo'}</h2>"
        f"<h3 style='margin:0 0 8px'>{html_esc(titulo)}</h3>"
        f"<p style='font-size:15px;line-height:1.5'>{html_esc(texto)}</p><p><b>Para revisarlo con la IA, pegá esto:</b></p>"
        f"<pre style='white-space:pre-wrap;background:#f3f4f6;padding:12px;border-radius:8px;font-size:13px'>{html_esc(pr)}</pre>"
        f"{boton_mail}<p style='color:#888;font-size:12px'>Te lo recuerdo hasta que lo marques como revisado. "
        "Esta alerta no cambia ninguna regla: avisa que un supuesto puede estar fallando.</p></div>")
    botones = [[{"text": "✅ Ya lo revisé", "callback_data": f"rev:{clave}"[:64]}]]
    if clave.startswith("fuera_de_fecha"):
        botones[0].insert(0, {"text": "📅 Apagar calendario", "callback_data": "cal:no"})
    return asunto, html_tg, txt, html_mail, botones
