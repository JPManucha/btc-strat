"""Panel HTML autocontenido: resumen de pasos ejecutados, tenencia, mercado y simulador.

Se genera en cada revisión (panel.html), se adjunta al resumen semanal y se manda con /panel.
Los gráficos son SVG hechos acá mismo (sin librerías); el simulador usa Chart.js desde un CDN.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from .reglas import (Indicadores, condiciones_compra, condiciones_techo, en_pausa, epoca, escala_recompra, escala_venta,
                     halvings, texto_recompra, texto_venta)
from .mensajes import confirmador, fase
from . import ciclo, panel_prestamo, salud

TPL_SIM = Path(__file__).with_name("simulador.tpl.html")
AYUDA = {
    "Tenés": "BTC que tenés según lo que confirmaste. El núcleo es el 50% del máximo que llegaste a tener: esa parte nunca se vende.",
    "Valor total": "BTC al precio de hoy + USDC guardados (de ventas o de la pausa de techo) − deuda de adelantos.",
    "Pusiste": "Suma de todos tus aportes en dólares. El resultado compara el valor total contra lo que pusiste.",
    "Vs. solo DCA": "Compara tus BTC (contando los USDC como si fueran BTC al precio de hoy) contra lo que tendrías si hubieras comprado todos los meses sin vender nunca.",
    "BTC": "Precio actual de Bitcoin en dólares (CoinGecko). Las condiciones usan el cierre de ayer (Coin Metrics).",
    "MVRV": "Precio ÷ precio realizado. El precio realizado (hoy USD {rp}) es el costo promedio al que se movió por última vez cada BTC: el 'costo de compra' del mercado. Debajo de 1 el mercado está en pérdida (zona de piso); muy arriba, en euforia (zona de techo).",
    "venta": "Umbral de euforia de este ciclo, extrapolado de los techos de MVRV de ciclos anteriores (5,88 → 4,72 → 3,96 → …), con piso 1,5. Hoy equivale a BTC sobre USD {usd}. Solo se vende dentro de la ventana del halving y con las 4 condiciones.",
    "recompra": "Umbral de piso de este ciclo, extrapolado de los pisos de MVRV anteriores. Hoy equivale a BTC bajo USD {usd}. Debajo, se recompra con los USDC: más cuanto más abajo esté el MVRV.",
    "rr": "Reserve Risk (BGeometrics): precio ÷ 'HODL Bank', la convicción acumulada de los holders de largo plazo. Cuando es muy bajo, el precio está barato frente a esa convicción. En todos los pisos quedó entre 0,0004 y 0,0007 (2015: 0,00063 · 2018: 0,00068 · 2020: 0,00070 · 2022: 0,00041). Debajo de {u} confirma una compra; no dispara ni frena nada, la regla de MVRV manda.",
    "salud": "Health check: cada corrida registra si respondieron los proveedores (Coin Metrics, CoinGecko, BGeometrics) y los canales (Telegram, mail). Si uno falla más que su tolerancia, te llega un aviso por el otro canal, y otro cuando se recupera.",
    "fase": "En qué etapa del ciclo está la estrategia y qué hace en esta etapa.",
    "reloj": "Para saber si darle peso al calendario: los techos de 2017, 2021 y 2025 cayeron 525–546 días después del halving y los pisos 513–542 días antes del siguiente. Si el último techo o piso cayó lejos de esas fechas, el ciclo se corrió y conviene apagar el calendario (/calendario no). Se sabe con certeza 60 días después de que pasa.",
    "ciclo": "Bitcoin repite un ciclo de unos 4 años entre halvings. Históricamente el techo llegó entre 10 y 24 meses después del halving: solo en esa ventana se vende.",
    "condiciones": "Para vender (cada lunes) tienen que cumplirse las cuatro a la vez. {venta}.",
    "condiciones_compra": "La compra mensual corre siempre, salvo en la pausa de techo. La recompra con los USDC se hace si tenés USDC y estás en zona de piso, o desde el mes de la red de seguridad. {recompra}.",
    "Compra mensual": "El aporte mensual se compra en BTC el día fijado. Desde la primera venta del ciclo hasta la zona de piso se guarda en USDC (pausa de techo).",
    "Zona de piso": "MVRV debajo del umbral de recompra del ciclo: el mercado está cerca de su costo promedio. Ahí se recompra con los USDC, más cuanto más profundo esté el MVRV bajo el umbral.",
    "USDC para recomprar": "Las recompras usan los USDC que juntaste vendiendo y en la pausa de techo. Sin USDC no hay nada que recomprar.",
    "Red de seguridad": "Si el piso no llega, desde este mes del ciclo se recompra 1/6 de los USDC por mes para no quedar afuera del próximo ciclo.",
    "Ventana del halving": "Que estemos entre 10 y 24 meses después del último halving, cuando históricamente estuvieron los techos.",
    "Euforia reciente": "Que el MVRV haya superado el umbral de venta en algún momento de los últimos 90 días.",
    "Cerca del máximo": "Que el precio de ayer esté a menos de 25% del máximo de los últimos 6 meses: no se vende después de que ya cayó fuerte.",
    "Giro de tendencia": "Que el precio de ayer esté debajo de su media de 20 días: espera a que la suba pierda fuerza para vender.",
}


def info(texto: str) -> str:
    """Ícono ⓘ con tooltip (mouse: pasar por encima; dedo: tocar)."""
    if not texto:
        return ""
    return f"<span class='i' tabindex='0' role='button' aria-label='{html.escape(texto)}' data-tip='{html.escape(texto)}'>i</span>"


MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
# color para texto y botones (≥ 4,5:1 sobre blanco), mismo orden que COL
COL_T = {"guardar": "#9a5b00", "compra": "#1d6bc2", "venta": "#b8470f", "recompra": "#00745c", "adelanto": "#5b3fd1", "pago": "#555555"}
COL = {"guardar": "#f2a600", "compra": "#257de0", "venta": "#f47230", "recompra": "#00b894", "adelanto": "#6a4ce2", "pago": "#888888"}
NOMBRE = {"guardar": "Guardado", "compra": "Compra", "venta": "Venta", "recompra": "Recompra", "adelanto": "Adelanto", "pago": "Pago",
          "ajuste": "Ajuste"}


def fm(x: float, d: int = 0) -> str:
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ------------------------------------------------------------------ gráficos SVG
def _escala(v0, v1, p0, p1, log=False):
    if log:
        a, b = math.log(v0), math.log(v1)
        return lambda v: p0 + (math.log(max(v, 1e-9)) - a) / (b - a or 1) * (p1 - p0)
    return lambda v: p0 + (v - v0) / ((v1 - v0) or 1) * (p1 - p0)


def grafico(series: list[dict], fechas: list[pd.Timestamp], alto=220, log=False, lineas_h=(), marcas=(),
            fmt_y=None, escalon=False, cid="g", dias=None, grupo=None) -> str:
    """Gráfico de líneas: se dibuja en el navegador (SVG al ancho real del contenedor, trazo y letra fijos)."""
    fmt = "btc" if fmt_y is _fbtc else ("mvrv" if fmt_y is _fmvrv else "usd")
    spec = {
        "id": cid, "h": alto, "log": log, "step": escalon, "fmt": fmt, "dias": dias, "grupo": grupo or cid,
        "t": [int(f.value // 10**6) for f in fechas],
        "s": [{"n": x["nombre"], "c": x["color"], "d": x.get("trazo", ""),
               "v": [None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 6)
                     for v in x["valores"]]} for x in series],
        "hl": [{"y": y, "n": n, "c": c} for y, n, c in lineas_h],
        "mk": [{"t": int(pd.Timestamp(m["fecha"]).value // 10**6), "y": m["y"], "c": m["color"], "txt": m["texto"]}
               for m in marcas],
    }
    return (f"<div class='chart' id='{cid}' style='height:{alto}px'></div>"
            f"<script type='application/json' class='spec'>{json.dumps(spec, separators=(',', ':'))}</script>")


def _fbtc(v):
    return fm(v, 3)


def _fmvrv(v):
    return fm(v, 1)


def _fusd(v):
    return fm(v / 1000) + "k" if v >= 1000 else fm(v)


# ------------------------------------------------------------------ datos para el simulador
def semilla_simulador(df: pd.DataFrame, semanas: int = 210) -> dict:
    d = df.dropna()
    fin = d.index[-1]
    W = pd.date_range(end=fin, periods=semanas, freq="7D")
    p = d["precio"].reindex(W, method="ffill")
    m = d["mvrv"].reindex(W, method="ffill")
    return {"hist": {"d": [x.strftime("%Y-%m-%d") for x in W], "p": [round(float(v)) for v in p],
                     "m": [round(float(v), 3) for v in m]},
            "R0": round(float(d["precio"].iloc[-1] / d["mvrv"].iloc[-1]))}


def simulador(df: pd.DataFrame, estado: dict, cfg: dict) -> str:
    seed = semilla_simulador(df)
    s = (TPL_SIM.read_text("utf-8").replace("__SEED__", json.dumps(seed, separators=(",", ":")))
         .replace("__R0__", str(seed["R0"]))
         .replace("__VENTA__", json.dumps(escala_venta(cfg)))
         .replace("__VENTA_TXT__", texto_venta(cfg))
         .replace("__RECOMPRA__", json.dumps(escala_recompra(cfg)))
         .replace("__RECOMPRA_TXT__", texto_recompra(cfg)))
    s = s.replace('id="b0" type="number" min="0" step="0.001" value="0"',
                  f'id="b0" type="number" min="0" step="0.001" value="{estado["btc"]:.4f}"')
    s = s.replace('id="ap" type="number" min="0" step="100" value="1000"',
                  f'id="ap" type="number" min="0" step="100" value="{cfg["aporte_mensual_usd"]:.0f}"')
    return s


# ------------------------------------------------------------------ panel
def _prox_dia(hoy: dt.date, dia: int) -> dt.date:
    d = hoy.replace(day=dia) if hoy.day < dia else (hoy.replace(day=1) + dt.timedelta(days=32)).replace(day=dia)
    return d


def que_toca(estado: dict, cfg: dict, ind: Indicadores, hoy: dt.date, txt_fase: str) -> str:
    """La tarjeta de arriba de todo: lo que hay que hacer ahora (o lo próximo, si no hay nada)."""
    e = html.escape
    pend = sorted(estado.get("pendientes", {}).items(), key=lambda x: x[1]["vence"])
    buzon = os.getenv("SMTP_USER")
    if pend:
        pid, p = pend[0]
        tipo = p["tipo"]
        monto = (f" <span class='n' style='color:{COL_T.get(tipo, '#191919')}'>USD {fm(p['usd'])}</span>" if p.get("usd") else "")
        vence = dt.date.fromisoformat(p["vence"])
        if buzon:
            mt = lambda asunto, cuerpo: f"mailto:{buzon}?subject={quote(asunto)}&body={quote(cuerpo)}"
            btns = (f"<a class='b1' href='{mt('[BTC] HECHO ' + pid, 'Confirmo que lo hice tal cual.')}'>Lo hice</a>"
                    f"<a class='b2' href='{mt('[BTC] HECHO ' + pid, 'Cambiá los números por lo que hiciste y enviá:' + chr(10) + 'usd=' + format(p['usd'], '.2f') + chr(10) + 'btc=' + format(p.get('btc') or 0, '.8f'))}'>Otro monto</a>"
                    f"<a class='b2' href='{mt('[BTC] NO ' + pid, 'No lo hice.')}'>No lo hice</a>")
        else:
            btns = f"<p class='cmd'>En Telegram: <code>/hecho {e(pid)}</code> · <code>/no {e(pid)}</code></p>"
        mas = f" · y {len(pend) - 1} pendiente{'s' if len(pend) > 2 else ''} más abajo" if len(pend) > 1 else ""
        return (f"<section class='accion'><div class='ac-t'><span class='ac-k'>Qué te toca hacer</span>"
                f"<h2>{e(p['titulo'])}:{monto}</h2>"
                + (f"<p>{e(p.get('motivo', ''))}</p>" if p.get("motivo") else "")
                + f"<span class='ac-s'>Vence el {vence:%d/%m} · te lo recuerdo cada día hasta que lo confirmes{mas}</span></div>"
                f"<div class='ac-b'>{btns}</div></section>")
    dia = cfg.get("dia_de_aporte", 5)
    prox = _prox_dia(hoy, dia)
    aporte = cfg["aporte_mensual_usd"]
    hacer = (f"Guardar USD {fm(aporte)} en USDC el {prox:%d/%m}" if en_pausa(estado)
             else f"Comprar USD {fm(aporte)} de BTC el {prox:%d/%m}")
    return (f"<section class='accion'><div class='ac-t'><span class='ac-k'>Qué te toca hacer</span>"
            f"<h2>Nada por ahora</h2><p>Lo próximo: {e(hacer)}. {e(txt_fase)}</p></div></section>")


def proximos(estado: dict, cfg: dict, ind: Indicadores, hoy: dt.date) -> str:
    """Las próximas fechas que importan, en orden."""
    e = html.escape
    t = pd.Timestamp(hoy)
    hv = halvings(cfg)
    h0 = max(x for x in hv if x <= t)
    items = []
    prox = _prox_dia(hoy, cfg.get("dia_de_aporte", 5))
    items.append((prox, "compra", f"{'Aporte a USDC (pausa de techo)' if en_pausa(estado) else 'Compra mensual'} de USD {fm(cfg['aporte_mensual_usd'])}"))
    if estado.get("usdc", 0) > 1 and ind.mvrv < ind.recompra:
        items.append((prox, "recompra", f"Revisión de la recompra (sigue si el MVRV sigue bajo {fm(ind.recompra, 2)})"))
    red = h0 + pd.Timedelta(days=cfg["recompra"]["red_seguridad_meses"] * 30.44)
    if red.date() > hoy and estado.get("usdc", 0) > 1:
        items.append((red.date(), "pago", f"Empieza la red de seguridad: 1/6 de los USDC por mes (mes {cfg['recompra']['red_seguridad_meses']})"))
    a, _ = cfg["ventas"]["meses_desde_halving"]
    for h in hv:
        v0 = h + pd.Timedelta(days=a * 30.44)
        if v0.date() > hoy:
            items.append((v0.date(), "venta", f"Se abre la ventana de venta (mes {a} del halving de {h.year})"))
            break
    cal = cfg["ventas"].get("calendario")
    if cal:
        for h in hv:
            c0 = h + pd.Timedelta(days=cal["desde"])
            if c0.date() > hoy:
                items.append((c0.date(), "venta", f"Empieza el calendario de ventas: al {cal.get('multiplicador', 2):g}× hasta el día {cal['hasta']}"))
                break
    items.sort(key=lambda x: x[0])
    fila = lambda d, tipo, txt: (f"<li><span class='n' style='color:{COL_T.get(tipo, '#555')}'>"
                                 f"{d:%d/%m/%y}</span><span>{e(txt)}</span></li>")
    return (f"<div class='card'><h2>Próximo en el calendario</h2><ul class='prox'>"
            + "".join(fila(*x) for x in items[:5]) + "</ul></div>")


def generar(df: pd.DataFrame, estado: dict, cfg: dict, ind: Indicadores, precio: float, hoy: dt.date) -> str:
    e = html.escape
    hist = estado.get("historial", [])
    ops = [h for h in hist if h["tipo"] in COL]
    btc, usdc = estado["btc"], estado["usdc"]
    valor = btc * precio + usdc - estado.get("deuda_adelanto_usd", 0)
    aportado = estado.get("aportado_usd", 0)
    dca_btc = sum(h["btc"] if h["tipo"] == "compra" else h["usd"] / h["precio"]
                  for h in ops if h["tipo"] == "compra" or (h["tipo"] == "guardar" and h["precio"]))
    nuc = cfg["ventas"]["nucleo"] * estado["btc_maximo"]

    def ck(ok):
        """Marca de estado: tilde lleno (sí), círculo vacío (no), punteado (todavía no se sabe)."""
        return ("<span class='ck si' aria-label='se cumple'>✓</span>" if ok else
                "<span class='ck pend' aria-label='provisorio'></span>" if ok is None else
                "<span class='ck no' aria-label='no se cumple'></span>")

    def tile(titulo, valor_, sub=""):
        return (f"<div class='tile'><div class='tt'>{titulo}{info(AYUDA[titulo])}</div><div class='tv'>{valor_}</div>"
                f"<div class='ts'>{sub}</div></div>")

    res = valor - aportado
    equiv = btc + (usdc - estado.get("deuda_adelanto_usd", 0)) / precio
    tiles = "".join([
        tile("Tenés", f"{fm(btc, 6)} BTC", f"núcleo {fm(nuc, 4)} BTC"),
        tile("Valor total", f"USD {fm(valor)}", f"incluye USD {fm(usdc)} en USDC"),
        tile("Pusiste", f"USD {fm(aportado)}",
             (f"resultado {'+' if res >= 0 else '−'}USD {fm(abs(res))} ({res / aportado:+.0%})" if aportado else "")),
        tile("Vs. solo DCA", f"{'+' if equiv - dca_btc >= 0 else '−'}{fm(abs(equiv - dca_btc), 4)} BTC",
             (f"contando los USDC como BTC ({fm(equiv, 4)}); solo comprando tendrías {fm(dca_btc, 4)}"
              if usdc > 1 else f"solo comprando tendrías {fm(dca_btc, 4)} BTC") if ops else "sin pasos registrados aún"),
    ])

    # ---- mercado
    a, b = cfg["ventas"]["meses_desde_halving"]
    conds = condiciones_techo(ind, cfg)
    filas_c = "".join(f"<li>{ck(c.cumple)}<b>{e(c.nombre)}</b>{info(AYUDA.get(c.nombre, ''))}<br><span>{e(c.detalle)}</span></li>"
                      for c in conds)
    conds_k = condiciones_compra(ind, cfg, estado)
    filas_k = "".join(f"<li>{ck(c.cumple)}<b>{e(c.nombre)}</b>{info(AYUDA.get(c.nombre, ''))}<br><span>{e(c.detalle)}</span></li>"
                      for c in conds_k)
    hacia_venta = ind.venta / ind.mvrv - 1
    hacia_recompra = ind.recompra / ind.mvrv - 1
    if ind.mvrv < ind.recompra:
        dist = "Estás en <b>zona de piso</b>: el MVRV está debajo del umbral de recompra."
    elif ind.mvrv >= ind.venta:
        dist = "El MVRV está en <b>zona de euforia</b> (sobre el umbral de venta)."
    else:
        dist = (f"El MVRV tiene que subir <b>{hacia_venta:.0%}</b> para la zona de venta "
                f"o bajar <b>{-hacia_recompra:.0%}</b> para la de recompra.")
    hv = halvings(cfg)
    ep = epoca(pd.Timestamp(hoy), cfg)
    h0, h1 = hv[ep], hv[min(ep + 1, len(hv) - 1)]
    total = max(1.0, (h1 - h0).days / 30.44)
    pasado = (pd.Timestamp(hoy) - h0).days / 30.44
    falta = max(0.0, total - pasado)
    fmes = lambda d: f"{MESES[d.month - 1]} {d.year}"
    pos = min(1, max(0, pasado / total))
    cal = cfg["ventas"].get("calendario")
    cal_a, cal_b = ((cal["desde"] / 30.44, cal["hasta"] / 30.44) if cal else (0, 0))
    barra = (f"<div class='ciclo'><div class='cl'><span><b>Halving {fmes(h0)}</b><br>hace {fm(pasado, 1)} meses</span>"
             f"<span class='r'><b>Próximo halving ≈ {fmes(h1)}</b><br>faltan {fm(falta, 1)} meses</span></div>"
             f"<div class='bar'><div class='done' style='width:{pos:.1%}'></div>"
             f"<div class='win' style='left:{a / total:.1%};width:{(b - a) / total:.1%}' title='Ventana de venta'></div>"
             + (f"<div class='calw' style='left:{cal_a / total:.1%};width:{(cal_b - cal_a) / total:.1%}' title='Calendario: ventas al doble'></div>" if cal else "")
             + f"<div class='now' style='left:{pos:.1%}'><span class='{'a0' if pos < .08 else 'a1' if pos > .92 else ''}'>hoy</span></div></div>"
             f"<div class='barl'><span style='left:{(a + b) / 2 / total:.1%}'>ventana de venta (meses {a}–{b})"
             + (f"<br><i class='calk'></i>rayado: calendario, ventas al {cal.get('multiplicador', 2):g}× (días {cal['desde']}–{cal['hasta']})" if cal else "")
             + "</span></div></div>")
    # ---- reloj del ciclo: ¿viene en fecha?
    hits = ciclo.hitos(df, pd.Timestamp(hoy) + pd.Timedelta(days=1), cfg)
    filas_h = "".join(f"<li>{ck(ok) if ok is not False else chr(60) + 'span class=' + chr(39) + 'ck mal' + chr(39) + ' aria-label=' + chr(39) + 'fuera de fecha' + chr(39) + '>!</span>'}<b>{e(n)}{'' if ok is None else ' en fecha' if ok else ' fuera de fecha'}</b><br><span>{e(d)}</span></li>"
                      for n, d, ok in hits)
    if cal:
        dia0 = lambda h_: (h_ + pd.Timedelta(days=cal["desde"]), h_ + pd.Timedelta(days=cal["hasta"]))
        prox_v = next((dia0(x) for x in hv if dia0(x)[1] >= pd.Timestamp(hoy)), None)
        fd = lambda d: f"{d.day} {MESES[d.month - 1].lower()} {d.year}"
        pesa = ind.calendario_ok
        cal_txt = (f"Activo: ventas al {cal.get('multiplicador', 2):g}× entre los días {cal['desde']} y {cal['hasta']} del halving"
                   + (f" (próxima vez: {fd(prox_v[0])} – {fd(prox_v[1])})" if prox_v else "")
                   + ("" if pesa else ". En pausa: el piso previo no cayó en fecha") + ". /calendario no para apagarlo.")
    else:
        cal_txt = "Apagado. /calendario si para prenderlo."
    filas_h += f"<li>{ck(bool(cal))}<b>Calendario de ventas</b><br><span>{e(cal_txt)}</span></li>"
    reloj_html = f"<h3>¿El ciclo viene en fecha?{info(AYUDA['reloj'])}</h3><ul class='conds'>{filas_h}</ul>"
    rp = precio / ind.mvrv if ind.mvrv else 0
    conf = confirmador(estado, cfg)
    rrd = estado.get("reserve_risk") or {}
    u_rr = cfg.get("confirmadores", {}).get("reserve_risk", {}).get("umbral_piso", 0.0007)
    tarjeta_rr = (f"<div class='rrc {'ok' if conf[1] else ''}'><span>Reserve Risk · confirmador de compras"
                  f"{info(AYUDA['rr'].format(u=fm(u_rr, 4)))}</span><b>{fm(rrd['valor'], 5)}</b>"
                  f"<em>{'Confirma: zona de piso histórica' if conf[1] else 'No confirma: fuera de la zona de piso'}"
                  f"{' · dato del ' + rrd['fecha'][8:10] + '/' + rrd['fecha'][5:7] if rrd.get('fecha') else ''}</em></div>"
                  if conf else "")
    tope_m = max(ind.venta * 1.25, ind.mvrv * 1.1)
    zx = lambda v: f"{min(100, max(0, v / tope_m * 100)):.1f}%"
    barra_mvrv = (f"<div class='zm' role='img' aria-label='MVRV {fm(ind.mvrv, 2)}: recompra debajo de {fm(ind.recompra, 2)}, "
                  f"venta desde {fm(ind.venta, 2)}'><div class='zm-r' style='width:{zx(ind.recompra)}'></div>"
                  f"<div class='zm-v' style='left:{zx(ind.venta)}'></div><div class='zm-h' style='left:{zx(ind.mvrv)}'></div></div>"
                  f"<div class='zml'><span>recompra &lt; {fm(ind.recompra, 2)}</span><span>MVRV hoy <b>{fm(ind.mvrv, 2)}</b></span>"
                  f"<span>venta ≥ {fm(ind.venta, 2)}</span></div>")
    txt_fase = fase(ind, cfg, estado)
    cl_fase = "piso" if txt_fase.startswith("Zona de piso") else "techo" if txt_fase.startswith(("Ventana", "Pausa")) else ""
    nombre_fase, _, resto_fase = txt_fase.partition(":")
    mercado = (f"<div class='card'><h2>Mercado hoy</h2>"
               f"<div class='kv'><div><span>BTC{info(AYUDA['BTC'])}</span><b>USD {fm(precio)}</b></div>"
               f"<div><span>MVRV{info(AYUDA['MVRV'].format(rp=fm(rp)))}</span><b>{fm(ind.mvrv, 2)}</b></div>"
               f"<div><span>Venta: MVRV ≥{info(AYUDA['venta'].format(usd=fm(ind.venta * rp)))}</span><b>{fm(ind.venta, 2)}</b></div>"
               f"<div><span>Recompra: MVRV &lt;{info(AYUDA['recompra'].format(usd=fm(ind.recompra * rp)))}</span><b>{fm(ind.recompra, 2)}</b></div>"
               + tarjeta_rr + "</div>" + barra_mvrv +
               f"<p class='fase {cl_fase}'><b>{e(nombre_fase)}</b>{':' + e(resto_fase) if resto_fase else ''}{info(AYUDA['fase'])}</p><p>{dist}</p>"
               f"<h3>Ciclo de halving{info(AYUDA['ciclo'])}</h3>{barra}{reloj_html}"
               f"<h3>Condiciones de venta{info(AYUDA['condiciones'].format(venta=texto_venta(cfg).capitalize()))}</h3><ul class='conds'>{filas_c}</ul>"
               f"<h3>Condiciones de compra y recompra{info(AYUDA['condiciones_compra'].format(recompra=texto_recompra(cfg).capitalize()))}</h3><ul class='conds'>{filas_k}</ul></div>")

    # ---- gráficos
    d2 = df[df.index >= pd.Timestamp(hoy) - pd.Timedelta(days=1830)].dropna()  # 5 años; se ven 2 por defecto
    fechas = list(d2.index)
    marcas = [{"fecha": h["fecha"], "y": h["precio"], "color": COL[h["tipo"]],
               "texto": f"{h['fecha']}: {NOMBRE[h['tipo']]} USD {fm(h['usd'])}"
               + (f" ≈ {fm(h['btc'], 6)} BTC" if h['btc'] else " en USDC") + f" a {fm(h['precio'])}"}
              for h in ops if h["precio"] and pd.Timestamp(h["fecha"]) >= fechas[0]]
    tipos = sorted({m["color"] for m in marcas})
    ley = "".join(f"<span><i style='background:{COL[t]}'></i>{NOMBRE[t]}</span>" for t in COL
                  if COL[t] in tipos)
    g_precio = grafico([{"nombre": "Precio", "valores": list(d2["precio"]), "color": "#191919"}], fechas, 230, True,
                       marcas=marcas, fmt_y=_fusd, cid="gp", dias=730, grupo="mkt")
    g_mvrv = grafico([{"nombre": "MVRV", "valores": list(d2["mvrv"]), "color": "#191919"}], fechas, 170,
                     lineas_h=[(ind.venta, "vende", "#f47230"), (ind.recompra, "recompra", "#00b894")],
                     fmt_y=_fmvrv, cid="gm", dias=730, grupo="mkt")
    g_tenencia = ""
    if ops:
        fh = sorted({pd.Timestamp(h["fecha"]) for h in ops} | {pd.Timestamp(hoy)})
        est, eq, dca, acum_e, acum_u, acum_d = [], [], [], 0.0, 0.0, 0.0
        pr = df["precio"].dropna()
        por_fecha = {}
        for h in hist:
            por_fecha.setdefault(pd.Timestamp(h["fecha"]), []).append(h)
        for f in fh:
            for h in por_fecha.get(f, []):
                acum_e, acum_u = h["btc_total"], h.get("usdc_total", 0)
                if h["tipo"] == "compra":
                    acum_d += h["btc"]
                elif h["tipo"] == "guardar" and h["precio"]:
                    acum_d += h["usd"] / h["precio"]
            est.append(acum_e)
            px = float(pr.asof(f)) if f >= pr.index[0] else precio
            eq.append(acum_e + acum_u / px)
            dca.append(acum_d)
        if len(fh) > 1:
            g_tenencia = ("<div class='card'><h2>Tus BTC en el tiempo</h2>"
                          "<div class='ley'><span><i style='background:#257de0'></i>Tus BTC</span>"
                          "<span><i style='background:#00b894'></i>BTC + USDC (en BTC, punteada)</span>"
                          "<span><i style='background:#999'></i>Solo DCA (rayada)</span></div>"
                          + grafico([{"nombre": "Tus BTC", "valores": est, "color": "#257de0"},
                                     {"nombre": "Con USDC", "valores": eq, "color": "#00b894", "trazo": "2 3"},
                                     {"nombre": "Solo DCA", "valores": dca, "color": "#999999", "trazo": "5 4"}],
                                    fh, 190, escalon=True, fmt_y=_fbtc, cid="gt") + "</div>")

    # ---- pendientes y pasos
    pend = estado.get("pendientes", {})
    t_pend = "".join(f"<tr><td><code>{i}</code></td><td>{e(p['titulo'])}</td><td class='n'>USD {fm(p['usd'])}</td>"
                     f"<td>vence {dt.date.fromisoformat(p['vence']):%d/%m}</td></tr>" for i, p in pend.items())
    t_pasos = "".join(
        f"<tr><td>{dt.date.fromisoformat(h['fecha'][:10]):%d/%m/%y}</td>"
        f"<td style='color:{COL_T.get(h['tipo'], '#555')};font-weight:600'><i class='dot' style='background:{COL.get(h['tipo'], '#ccc')}'></i>{NOMBRE.get(h['tipo'], h['tipo'])}</td>"
        f"<td class='n'>{'USD ' + fm(h['usd']) if h['usd'] else ''}</td>"
        f"<td class='n'>{fm(h['btc'], 6) if h['btc'] else ''}</td>"
        f"<td class='n'>{fm(h['precio']) if h['precio'] else ''}</td>"
        f"<td class='mut'>{e(h['origen'])}</td><td class='n'>{fm(h['btc_total'], 6)}</td></tr>"
        for h in reversed(hist[-200:]))
    filas_s = "".join(f"<tr><td>{'🟢' if ok else '🔴'} {e(n)}</td><td class='mut'>{e(det)}</td></tr>" for n, ok, det in salud.resumen(estado))
    revs = estado.get("revisiones_pendientes", {})
    todas = {**estado.get("alertas_modelo", {}), **{k: r["desde"] for k, r in revs.items()}}
    alertas = sorted(todas.items(), key=lambda x: (x[0] in revs, x[1]), reverse=True)[:max(5, len(revs))]
    filas_a = "".join(f"<li>{e(f)} · {e(revs[k]['titulo'] if k in revs else k.split('-')[0].replace('_', ' '))}"
                      + (f" · <b>⏳ sin revisar</b> (<code>/revisado {e(k)}</code>)" if k in revs else " · ✅")
                      + "</li>" for k, f in alertas)
    rs = salud.resumen(estado)
    malos = [n for n, ok, _ in rs if not ok]
    if not rs:
        hc = ("gris", "⚪", "Datos: sin chequeos aún")
    elif malos:
        hc = ("mal", "🔴", f"{len(malos)} fuente{'s' if len(malos) > 1 else ''} con fallas" + (f": {malos[0]}" if len(malos) == 1 else ""))
    else:
        hc = ("ok", "🟢", f"Datos OK · {len(rs)}/{len(rs)} fuentes")
    hc_html = (f"<a class='hc {hc[0]}' href='#salud' title='Ver el estado de cada fuente'>"
               f"<span>{hc[1]}</span><b>{e(hc[2])}</b><small>ver detalle ↓</small></a>")
    salud_html = (f"<div class='card' id='salud'><h2>Estado de los datos{info(AYUDA['salud'])}</h2>"
                  + (f"<div class='scroll'><table>{filas_s}</table></div>" if filas_s else "<p class='mut'>Todavía sin chequeos.</p>")
                  + (f"<h3>Últimas alertas de revisión del modelo</h3><ul class='mut'>{filas_a}</ul>" if filas_a else "")
                  + "</div>")
    pendientes = (f"<div class='card'><h2>Pendientes de confirmar</h2>"
                  + (f"<div class='scroll'><table>{t_pend}</table></div>" if t_pend else "<p class='mut'>Nada pendiente.</p>")
                  + "</div>")
    pasos = (f"<div class='card'><h2>Pasos ejecutados</h2>"
             + ("<div class='scroll'><table><thead><tr><th>Fecha</th><th>Paso</th><th class='n'>USD</th>"
                "<th class='n'>BTC</th><th class='n'>Precio</th><th>Origen</th><th class='n'>BTC total</th></tr></thead>"
                f"<tbody>{t_pasos}</tbody></table></div>"
                + ("<button class='mas' onclick=\"this.previousElementSibling.classList.add('todo');this.remove()\">"
                   f"Ver todos ({len(hist)})</button>" if len(hist) > 10 else "") if t_pasos else "<p class='mut'>Todavía no hay pasos registrados.</p>")
             + "</div>")

    accion_html = que_toca(estado, cfg, ind, hoy, txt_fase)
    proximo_html = proximos(estado, cfg, ind, hoy)

    sim = json.dumps(simulador(df, estado, cfg))
    try:
        prestamo = panel_prestamo.seccion(precio, ind.mvrv, ind.venta, ind.recompra, cfg, estado, hoy)
    except Exception as ex:  # el panel no se cae por la pestaña del préstamo
        prestamo = f"<div class='card'><h2>Préstamo</h2><p class='mut'>No pude armar esta pestaña: {e(str(ex))}</p></div>"
    return PLANTILLA.format(
        fecha=f"{hoy:%d/%m/%Y}", dato=f"{ind.fecha_dato:%d/%m/%Y}", hc=hc_html,
        h_precio=f"USD {fm(precio)}", h_mvrv=fm(ind.mvrv, 2), h_btc=f"{fm(btc, 4)} BTC", tiles=tiles, mercado=mercado,
        g_precio=g_precio, g_mvrv=g_mvrv, ley=ley or "<span class='mut'>Los puntos son tus operaciones.</span>",
        g_tenencia=g_tenencia or "<div class='card'><h2>Tus BTC en el tiempo</h2><p class='mut'>Aparece cuando haya pasos registrados.</p></div>",
        accion=accion_html, pendientes=proximo_html + pendientes + salud_html, pasos=pasos, prestamo=prestamo, sim=sim.replace("</", "<\\/")
    ).replace("/*GRAFICOS*/", JS_GRAFICOS).replace("/*PRESTAMO*/", panel_prestamo.JS).replace("/*CSS_PRESTAMO*/", panel_prestamo.CSS)


PLANTILLA = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Panel estrategia BTC</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 64 64%27%3E%3Ccircle cx=%2732%27 cy=%2732%27 r=%2732%27 fill=%27%23f7931a%27/%3E%3Ctext x=%2732%27 y=%2746%27 font-size=%2740%27 font-weight=%27700%27 text-anchor=%27middle%27 fill=%27white%27 font-family=%27Arial,sans-serif%27%3E%E2%82%BF%3C/text%3E%3C/svg%3E">
<style>
:root{{--bg:#f3f4f6;--s:#fff;--t:#191919;--t2:#666;--line:#e5e7eb;--acc:#f7931a;--blue:#257de0;--sell:#f47230;--buy:#00b894;--blue-t:#1d6bc2;--sell-t:#b8470f;--buy-t:#00745c}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--t);font:15px/1.45 -apple-system,"Segoe UI",Roboto,Arial,sans-serif}}
.in{{max-width:1480px;margin:0 auto;padding:0 clamp(10px,2vw,28px)}}
header{{background:#111827;color:#fff}}header .in{{padding-top:clamp(18px,2.6vw,32px);padding-bottom:clamp(18px,2.6vw,32px);display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px}}
header small{{color:var(--acc);font-weight:700;letter-spacing:1px;width:100%;font-size:clamp(13px,1.1vw,15px)}}.logo{{width:clamp(40px,4vw,56px);height:clamp(40px,4vw,56px);flex:none}}
header h1{{margin:0;font-size:clamp(26px,3.2vw,40px);font-weight:700;letter-spacing:-.5px}}header p{{margin:0;color:#aab;font-size:clamp(13px,1.1vw,16px)}}.htx{{display:flex;flex-direction:column;gap:2px}}
html{{scroll-behavior:smooth}}.hc{{margin-left:auto;display:grid;grid-template-columns:auto auto;column-gap:8px;align-items:center;text-decoration:none;color:#fff;background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.16);border-radius:10px;padding:8px 12px}}
.hc:hover{{background:rgba(255,255,255,.15)}}.hc span{{grid-row:span 2;font-size:18px}}.hc b{{font-size:14px}}.hc small{{color:#aab;font-size:12px}}
.hc.mal{{border-color:#f87171;background:rgba(248,113,113,.15)}}#salud{{scroll-margin-top:12px}}#salud:target{{outline:2px solid var(--acc)}}
@media(max-width:520px){{.hc{{margin-left:0;width:100%;box-sizing:border-box}}}}
nav{{display:flex;gap:6px;padding-top:10px}}
nav button{{flex:0 1 220px;border:0;padding:10px 14px;border-radius:10px 10px 0 0;background:#e5e7eb;font:600 15px inherit;color:var(--t2);cursor:pointer}}
nav button.on{{background:var(--s);color:var(--t)}}
.tab{{display:none}}.tab.on{{display:block}}
.tiles{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:12px}}
.tile{{background:var(--s);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
.accion{{background:var(--s);border-radius:0 12px 12px 12px;padding:clamp(16px,2vw,24px);display:flex;flex-wrap:wrap;gap:16px 24px;align-items:center}}
.ac-t{{flex:999 1 480px;display:flex;flex-direction:column;gap:6px}}.ac-k{{font-size:12px;letter-spacing:.5px;text-transform:uppercase;color:var(--t2);font-weight:700}}
.accion h2{{margin:0;font-size:clamp(20px,2vw,26px);line-height:1.2}}.accion p{{margin:0;color:#444;max-width:720px}}.ac-s{{font-size:13px;color:var(--t2)}}
.ac-b{{flex:1 1 260px;display:flex;flex-wrap:wrap;gap:8px}}.ac-b a{{display:flex;align-items:center;justify-content:center;min-height:44px;border-radius:8px;font-weight:700;text-decoration:none;flex:1 1 120px}}
.ac-b .b1{{flex-basis:100%;min-height:48px;background:var(--buy-t);color:#fff;font-size:16px}}.ac-b .b2{{border:1px solid #d1d5db;color:var(--t);background:#fff}}.cmd{{font-size:14px}}
.ck{{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;margin-right:8px;vertical-align:-5px;font-size:12px;font-weight:700;box-sizing:border-box}}
.ck.si{{background:var(--buy-t);color:#fff}}.ck.no{{border:2px solid #9ca3af}}.ck.pend{{border:2px dashed #9a5b00}}.ck.mal{{background:var(--sell-t);color:#fff}}
.zm{{position:relative;height:10px;border-radius:5px;background:#e5e7eb;margin:16px 0 6px}}.zm-r{{position:absolute;left:0;top:0;bottom:0;background:var(--buy-t);border-radius:5px 0 0 5px}}
.zm-v{{position:absolute;right:0;top:0;bottom:0;background:var(--sell-t);border-radius:0 5px 5px 0}}.zm-h{{position:absolute;top:-4px;width:4px;height:18px;margin-left:-2px;border-radius:2px;background:var(--t)}}
.zml{{display:flex;justify-content:space-between;gap:8px;font-size:12px;color:var(--t2)}}.zml b{{color:var(--t)}}
.prox{{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}}.prox li{{display:flex;gap:12px;align-items:baseline}}.prox .n{{flex:none;width:72px;font-weight:700}}.tt{{font-size:12px;color:var(--t2);text-transform:uppercase;letter-spacing:.5px}}
.tv{{font-size:clamp(20px,1.8vw,28px);font-weight:700;margin:4px 0;font-variant-numeric:tabular-nums}}.ts{{font-size:13px;color:var(--t2)}}
.g2{{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:12px;margin-top:12px;align-items:start}}
.col{{display:grid;gap:12px}}
.card{{background:var(--s);border:1px solid var(--line);border-radius:12px;padding:14px 16px;position:relative}}
.g2>.card,.col>.card{{margin:0}}.solo{{margin-top:12px}}
h2{{font-size:17px;margin:0 0 8px}}h3{{font-size:14px;margin:16px 0 6px}}
.kv{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.kv>div{{background:#f9fafb;border-radius:8px;padding:8px 10px;display:flex;flex-direction:column;justify-content:space-between;gap:2px;min-height:62px}}.kv>div.rrc{{min-height:0}}
.rrc{{grid-column:1/-1;grid-row:span 1}}.rrc.ok{{background:#e8f7f1!important}}.rrc em{{display:block;font-style:normal;font-size:13px;color:var(--t2)}}.rrc.ok em{{color:#00664f}}
.kv>div>span{{display:block;font-size:12px;color:var(--t2);line-height:1.35;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.kv>div.rrc>span{{white-space:normal}}.kv b{{font-size:18px;font-variant-numeric:tabular-nums}}
.fase{{background:#fff7e6;color:#7a4b00;border-radius:8px;padding:10px 12px}}.fase.piso{{background:#e8f7f1;color:#00664f}}.fase.techo{{background:#fff1e8;color:#8a3a0c}}.mut{{color:var(--t2)}}
.cl{{display:flex;justify-content:space-between;gap:10px;font-size:13px;color:var(--t2)}}.cl b{{color:var(--t)}}.cl .r{{text-align:right}}
.bar{{position:relative;height:12px;background:#e5e7eb;border-radius:6px;margin:28px 0 4px}}
.done{{position:absolute;left:0;top:0;bottom:0;background:#cfd8e3;border-radius:6px}}
.win{{position:absolute;top:0;bottom:0;background:rgba(244,114,48,.35);border-radius:4px}}.calk{{display:inline-block;width:14px;height:8px;margin-right:4px;vertical-align:middle;border-radius:2px;background:repeating-linear-gradient(45deg,rgba(194,65,12,.7) 0 3px,transparent 3px 6px)}}.calw{{position:absolute;top:0;bottom:0;background:repeating-linear-gradient(45deg,rgba(194,65,12,.55) 0 3px,transparent 3px 6px);border-radius:4px}}
.now{{position:absolute;top:-5px;width:4px;height:22px;margin-left:-2px;background:#191919;border-radius:2px}}
.now span{{position:absolute;top:-19px;left:50%;transform:translateX(-50%);font-size:11px;font-weight:700;background:#191919;color:#fff;padding:1px 6px;border-radius:4px;line-height:14px;white-space:nowrap}}.now span.a0{{left:-2px;transform:none}}.now span.a1{{left:auto;right:-2px;transform:none}}
.barl{{font-size:12px;color:var(--sell-t);margin:6px 0 14px;line-height:1.5}}.barl span{{display:block}}
.conds{{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}}
.conds li{{background:#f9fafb;border-radius:8px;padding:8px 10px;font-size:14px}}.conds span{{color:var(--t2);font-size:13px}}
.chart{{position:relative;width:100%}}.chart svg{{display:block;width:100%;height:100%;overflow:visible}}
.chart .ax{{font-size:11px;fill:#888}}.chart .lb{{font-size:11px;fill:#444}}.chart .grid{{stroke:#eef0f3}}
.ley{{display:flex;flex-wrap:wrap;gap:12px;font-size:13px;color:var(--t2);margin-bottom:4px}}.ley i,.dot{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:middle}}
.tb{{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin:0 0 6px}}
.tb button{{border:1px solid var(--line);background:#fff;border-radius:6px;padding:3px 8px;font:600 12px inherit;color:var(--t2);cursor:pointer}}
.tb button.on{{background:#191919;border-color:#191919;color:#fff}}.tb .rs{{margin-left:auto}}
.tb .ym{{display:inline-flex;gap:4px;margin-left:6px}}.tb input{{width:76px;border:1px solid var(--line);border-radius:6px;padding:3px 6px;font:12px inherit}}
.chart svg{{touch-action:pan-y;cursor:grab}}.chart svg:active{{cursor:grabbing}}.chart .eje{{cursor:ns-resize}}
.i{{display:inline-flex;align-items:center;justify-content:center;width:15px;height:15px;margin-left:5px;border-radius:50%;background:#e5e7eb;color:#555;font:700 10px/1 Georgia,serif;font-style:italic;cursor:help;position:relative;vertical-align:1px;text-transform:none;letter-spacing:0}}
.i:hover,.i:focus{{background:#191919;color:#fff;outline:none}}.kv span.i{{display:inline-flex;font-size:10px;color:#555}}.kv span.i:hover,.kv span.i:focus{{color:#fff}}
.i:hover::after,.i:focus::after{{content:attr(data-tip);position:absolute;z-index:30;left:var(--tx,-6px);top:calc(100% + 8px);width:var(--tw,max-content);max-width:min(300px,calc(100vw - 16px));box-sizing:border-box;background:#111827;color:#fff;font:400 13px/1.4 -apple-system,"Segoe UI",Roboto,Arial,sans-serif;font-style:normal;padding:8px 10px;border-radius:8px;white-space:normal;box-shadow:0 6px 20px rgba(0,0,0,.18);text-align:left}}
.ayuda{{font-size:12px;color:var(--t2);margin:4px 0 0}}
.tip{{position:absolute;pointer-events:none;background:#111827;color:#fff;font-size:12px;padding:6px 8px;border-radius:6px;white-space:nowrap;display:none;z-index:5}}
table{{width:100%;border-collapse:collapse;font-size:14px}}td,th{{padding:7px 6px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}}
th{{font-size:12px;color:var(--t2);font-weight:600}}.n{{text-align:right;font-variant-numeric:tabular-nums}}.scroll{{overflow-x:auto}}
.scroll:not(.todo) tbody tr:nth-child(n+11){{display:none}}
.mas{{margin-top:8px;border:0;background:#e5e7eb;border-radius:8px;padding:8px 12px;font:600 14px inherit;cursor:pointer}}
iframe{{width:100%;height:1600px;border:0;display:block;background:var(--bg)}}
footer{{text-align:center;color:var(--t2);font-size:12px;margin:14px 0 24px}}
@media(max-width:1100px){{.g2{{grid-template-columns:minmax(0,1fr)}}}}
@media(max-width:820px){{.tiles{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
/*CSS_PRESTAMO*/
@media(max-width:520px){{.conds{{grid-template-columns:minmax(0,1fr)}}.tv{{font-size:18px}}nav button{{flex:1}}}}
</style></head><body>
<header><div class="in"><small>ESTRATEGIA BTC POR ZONAS</small>
<svg class="logo" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="32" fill="#f7931a"/><text x="32" y="46" font-size="40" font-weight="700" text-anchor="middle" fill="#fff" font-family="Arial,sans-serif">₿</text></svg>
<div class="htx"><h1>Panel al {fecha}</h1><p>Datos de mercado al {dato}</p></div>{hc}</div></header>
<div class="in"><nav><button class="on" data-t="r">Resumen</button><button data-t="s">Simulador</button><button data-t="p">Préstamo</button></nav></div>
<main>
<section class="tab on" id="t-r"><div class="in">
{accion}
<div class="tiles">{tiles}</div>
<div class="g2">{mercado}
<div class="col">
<div class="card"><h2>Precio y tus operaciones</h2><div class="ley">{ley}</div>{g_precio}</div>
<div class="card"><h2>MVRV y umbrales del ciclo</h2>{g_mvrv}<p class="ayuda"><b>Mouse:</b> rueda = zoom de fechas · Shift+rueda o rueda sobre el eje = zoom de precio · arrastrar = mover · arrastrar sobre el eje = estirar la escala · doble clic = volver. <b>Dedos:</b> arrastrar = mover fechas · pellizco horizontal = fechas · pellizco vertical = precio · doble toque = volver. Precio y MVRV se mueven juntos.</p></div>
</div></div>
<div class="g2"><div class="col">{pendientes}</div><div class="col">{g_tenencia}</div></div>
<div class="solo">{pasos}</div>
<footer>La app avisa; la decisión y la operación son tuyas. No es asesoramiento financiero.</footer>
</div></section>
<section class="tab" id="t-s"><iframe id="sim" title="Simulador"></iframe></section>
<section class="tab" id="t-p"><div class="in">{prestamo}
<footer>Solo BTC como garantía. La app avisa; la decisión y la operación son tuyas. No es asesoramiento financiero.</footer>
</div></section>
</main>
<script>
const SIM={sim};
// tooltips: se ubican dentro de la pantalla (en celular ocupan casi todo el ancho)
document.querySelectorAll('.i').forEach(el=>{{const lado=()=>{{const r=el.getBoundingClientRect(),W=document.documentElement.clientWidth,
  w=Math.min(300,W-16),x=Math.min(Math.max(8,r.left+r.width/2-w/2),W-8-w);el.style.setProperty('--tw',w+'px');el.style.setProperty('--tx',(x-r.left)+'px')}};
  el.addEventListener('pointerenter',lado);el.addEventListener('pointerdown',lado);el.addEventListener('focus',lado)}});
const sim=document.getElementById('sim');
function ajustar(){{try{{const d=sim.contentDocument;if(d&&d.body)sim.style.height=Math.max(600,d.documentElement.scrollHeight)+'px'}}catch(e){{}}}}
sim.addEventListener('load',()=>{{ajustar();try{{new ResizeObserver(ajustar).observe(sim.contentDocument.body)}}catch(e){{setInterval(ajustar,1000)}}}});
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{{
 document.querySelectorAll('nav button,.tab').forEach(x=>x.classList.remove('on'));
 b.classList.add('on');document.getElementById('t-'+b.dataset.t).classList.add('on');
 if(b.dataset.t==='s'&&!sim.srcdoc)sim.srcdoc=SIM;}});
/*GRAFICOS*/
/*PRESTAMO*/
</script></body></html>"""


JS_GRAFICOS = r"""
const MES=['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'],DIA=864e5;
const nf=(v,d)=>v==null||!isFinite(v)?'—':v.toLocaleString('es-AR',{minimumFractionDigits:d,maximumFractionDigits:d});
const fy={usd:v=>v>=1e6?nf(v/1e6,2)+'M':v>=1000?nf(v/1000,v<1e4?1:0)+'k':nf(v,0),btc:v=>nf(v,3),mvrv:v=>nf(v,2)};
const fd=t=>{const d=new Date(t);return d.getDate()+'/'+(d.getMonth()+1)+'/'+d.getFullYear()};
const SPECS=[...document.querySelectorAll('script.spec')].map(s=>JSON.parse(s.textContent));
const XR={},YV={};   // rango de fechas por grupo (precio y MVRV van juntos) y escala Y por gráfico
const RANGOS=[['1S',7],['1M',30],['3M',91],['6M',182],['1A',365],['2A',730],['5A',1830]];
// fin del eje: último dato o última operación (las operaciones de hoy pueden ser posteriores al último dato)
function fin(S){return Math.max(...SPECS.filter(Z=>Z.grupo===S.grupo).flatMap(Z=>[Z.t[Z.t.length-1],...Z.mk.map(m=>m.t)]))}
function inicio(S){const t0=S.t[0],t1=fin(S);return{a:S.dias?Math.max(t0,t1-S.dias*DIA):t0,b:t1}}
function barra(S){
  const box=document.getElementById(S.id);if(box.previousElementSibling&&box.previousElementSibling.classList.contains('tb'))return;
  const tb=document.createElement('div');tb.className='tb';
  const span=(fin(S)-S.t[0])/DIA;
  let h=RANGOS.filter(r=>r[1]<span*1.05).map(r=>`<button data-d="${r[1]}">${r[0]}</button>`).join('')+'<button data-d="all">Todo</button>';
  if(S.fmt==='usd')h+=`<button class="lg">${S.log?'Escala: log':'Escala: lineal'}</button>`;
  h+=`<span class="ym"><input type="number" class="ymin" placeholder="Y mín" step="any"><input type="number" class="ymax" placeholder="Y máx" step="any"></span><button class="rs" title="Volver a la vista inicial">↺</button>`;
  tb.innerHTML=h;box.parentNode.insertBefore(tb,box);
  tb.onclick=ev=>{const b=ev.target.closest('button');if(!b)return;const g=S.grupo,t1=fin(S);
    if(b.dataset.d){XR[g]={a:b.dataset.d==='all'?S.t[0]:Math.max(S.t[0],t1-b.dataset.d*DIA),b:t1}}
    else if(b.classList.contains('lg')){YV[S.id].log=!YV[S.id].log;b.textContent=YV[S.id].log?'Escala: log':'Escala: lineal'}
    else if(b.classList.contains('rs')){XR[g]=inicio(S);YV[S.id]={log:S.log,min:null,max:null};tb.querySelector('.ymin').value='';tb.querySelector('.ymax').value='';const l=tb.querySelector('.lg');if(l)l.textContent=S.log?'Escala: log':'Escala: lineal'}
    marcar(g);redibujar(g)};
  tb.querySelectorAll('input').forEach(i=>i.oninput=()=>{const v=parseFloat(i.value);YV[S.id][i.classList.contains('ymin')?'min':'max']=isNaN(v)?null:v;dibujar(S)});
}
function marcar(g){SPECS.filter(S=>S.grupo===g).forEach(S=>{const box=document.getElementById(S.id),tb=box.previousElementSibling;if(!tb)return;
  const r=XR[g],t1=fin(S),d=Math.round((r.b-r.a)/DIA);
  tb.querySelectorAll('[data-d]').forEach(b=>b.classList.toggle('on',Math.abs(r.b-t1)<2*DIA&&(b.dataset.d==='all'?Math.abs(r.a-S.t[0])<2*DIA:Math.abs(d-b.dataset.d)<3)))})}
const redibujar=g=>SPECS.filter(S=>S.grupo===g).forEach(dibujar);
function dibujar(S){
  const box=document.getElementById(S.id);const W=box.clientWidth,H=S.h;if(W<50)return;
  const ml=W<480?42:54,mr=W<480?64:84,mt=12,mb=22,pw=W-ml-mr;
  const R=XR[S.grupo],Yv=YV[S.id],log=Yv.log;
  let i0=0,i1=S.t.length-1;while(i0<i1&&S.t[i0+1]<R.a)i0++;while(i1>i0&&S.t[i1-1]>R.b)i1--;
  const vis=[];S.s.forEach(z=>{for(let i=i0;i<=i1;i++)if(z.v[i]!=null&&S.t[i]>=R.a&&S.t[i]<=R.b)vis.push(z.v[i])});
  S.mk.forEach(m=>{if(m.t>=R.a&&m.t<=R.b)vis.push(m.y)});
  let lo=vis.length?Math.min(...vis):0,hi=vis.length?Math.max(...vis):1;
  if(S.hl.length&&!S.log)S.hl.forEach(l=>{lo=Math.min(lo,l.y);hi=Math.max(hi,l.y)});
  if(log){lo=Math.max(lo*.94,1e-6);hi*=1.06}else{const p=(hi-lo)*.08||Math.abs(hi)*.05||1;lo=lo>=0?Math.max(0,lo-p):lo-p;hi+=p}
  if(Yv.min!=null)lo=log?Math.max(Yv.min,1e-6):Yv.min;if(Yv.max!=null)hi=Yv.max;if(hi<=lo)hi=lo*1.1+1e-6;
  S._lo=lo;S._hi=hi;const ph=H-mb-mt;
  const X=t=>ml+6+(t-R.a)/((R.b-R.a)||1)*(pw-14);
  const Y=v=>log?H-mb-(Math.log(Math.max(v,1e-9))-Math.log(lo))/(Math.log(hi)-Math.log(lo))*(H-mb-mt):H-mb-(v-lo)/((hi-lo)||1)*(H-mb-mt);
  let o=`<defs><clipPath id="c-${S.id}"><rect x="${ml}" y="${mt-4}" width="${pw}" height="${H-mb-mt+8}"/></clipPath></defs>`,tk=[];
  if(log){for(let e=-2;e<9;e++)for(const k of [1,2,5]){const v=k*10**e;if(v>=lo&&v<=hi)tk.push(v)}if(tk.length<3){tk=[];const n=4;for(let i=0;i<=n;i++)tk.push(Math.exp(Math.log(lo)+(Math.log(hi)-Math.log(lo))*i/n))}}
  else{let st=10**Math.floor(Math.log10((hi-lo)/4||1));st*=[1,2,2.5,5,10].find(k=>(hi-lo)/(st*k)<=5);for(let v=Math.ceil(lo/st)*st;v<=hi+1e-9;v+=st)tk.push(v)}
  const dTk=tk.length>1?Math.max(0,Math.ceil(-Math.log10(Math.abs(tk[1]-tk[0]))-1e-9)):2;
  const fTk=v=>S.fmt==='usd'||log?fy[S.fmt](v):nf(v,Math.min(8,Math.max(S.fmt==='btc'?3:2,dTk)));
  tk.forEach(v=>{o+=`<line class="grid" x1="${ml}" x2="${W-mr}" y1="${Y(v)}" y2="${Y(v)}"/><text class="ax" x="${ml-6}" y="${Y(v)+4}" text-anchor="end">${fTk(v)}</text>`});
  const dias=(R.b-R.a)/DIA,cada=Math.max(1,Math.floor(pw/72));
  let paso=dias/cada;
  if(paso<20){const st=paso<3?1:paso<8?7:14;for(let t=Math.ceil(R.a/DIA/st)*st*DIA;t<=R.b;t+=st*DIA){const d=new Date(t);o+=`<text class="ax" x="${X(t)}" y="${H-6}" text-anchor="middle">${d.getDate()} ${MES[d.getMonth()]}</text>`}}
  else{const m=Math.max(1,Math.round(paso/30.4)),sal=[1,2,3,6,12,24].find(k=>k>=m)||24;const d0=new Date(R.a);
    for(let d=new Date(d0.getFullYear(),d0.getMonth()+1,1);d.getTime()<=R.b;d=new Date(d.getFullYear(),d.getMonth()+1,1))
      if(d.getMonth()%sal===0)o+=`<text class="ax" x="${X(d.getTime())}" y="${H-6}" text-anchor="middle">${MES[d.getMonth()]} ${String(d.getFullYear()).slice(2)}</text>`}
  S.hl.forEach(l=>{if(l.y<lo||l.y>hi)return;o+=`<line x1="${ml}" x2="${W-mr}" y1="${Y(l.y)}" y2="${Y(l.y)}" stroke="${l.c}" stroke-width="1.2" stroke-dasharray="5 4"/><text class="lb" x="${W-mr+6}" y="${Y(l.y)+4}">${l.n} ${nf(l.y,2)}</text>`});
  o+=`<g clip-path="url(#c-${S.id})">`;
  S.s.forEach(z=>{let p='',prev=null;for(let i=Math.max(0,i0-1);i<=Math.min(S.t.length-1,i1+1);i++){const v=z.v[i];if(v==null)continue;const x=X(S.t[i]),y=Y(v);if(S.step&&prev!==null)p+=`${x.toFixed(1)},${prev.toFixed(1)} `;p+=`${x.toFixed(1)},${y.toFixed(1)} `;prev=y}
    o+=`<polyline points="${p}" fill="none" stroke="${z.c}" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round"${z.d?` stroke-dasharray="${z.d}"`:''}/>`});
  o+='</g>';
  S.mk.forEach(m=>{if(m.t<R.a||m.t>R.b||m.y<lo||m.y>hi)return;o+=`<circle cx="${X(m.t)}" cy="${Y(m.y)}" r="4" fill="${m.c}" stroke="#fff" stroke-width="1.5"><title>${m.txt}</title></circle>`});
  if(S.s.length>1){const lb=[];S.s.forEach(z=>{let u=null;for(let i=i1;i>=i0;i--)if(z.v[i]!=null){u=z.v[i];break}
      if(u!=null&&u>=lo&&u<=hi)lb.push({y:Y(u),n:z.n,c:z.c})});
    lb.sort((a,b)=>a.y-b.y);for(let i=1;i<lb.length;i++)lb[i].y=Math.max(lb[i].y,lb[i-1].y+13);
    for(let i=lb.length-1;i>=0;i--){const tope=i<lb.length-1?lb[i+1].y-13:H-mb;if(lb[i].y>tope)lb[i].y=tope}
    lb.forEach(q=>{o+=`<text class="lb" x="${W-mr+6}" y="${q.y+4}" style="fill:${q.c}">${q.n}</text>`})}
  o+=`<rect class="eje" x="0" y="${mt}" width="${ml}" height="${ph}" fill="transparent"/>`;
  o+=`<line class="cross" x1="0" x2="0" y1="${mt}" y2="${H-mb}" stroke="#999" visibility="hidden"/>`;
  let svg=box.querySelector('svg');
  if(!svg){box.innerHTML='<svg></svg><div class="tip"></div>';svg=box.querySelector('svg');instalar(S,box,svg)}
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('width',W);svg.setAttribute('height',H);svg.innerHTML=o;
  S._c={R,ml,mr,pw,ph,mt,mb,W,H,log,i0,i1,X};
}
// El SVG se crea una sola vez por gráfico: así el arrastre y el pellizco no se cortan al redibujar.
function instalar(S,box,svg){
  const tip=box.querySelector('.tip'),dec=S.fmt==='btc'?6:S.fmt==='mvrv'?2:0,pre=S.fmt==='usd'?'USD ':'';
  const C=()=>S._c,cross=()=>svg.querySelector('.cross');
  const ocultar=()=>{const c=cross();if(c)c.setAttribute('visibility','hidden');tip.style.display='none'};
  const mostrar=(x,yy)=>{const c=C();if(x<c.ml||x>c.W-c.mr)return ocultar();const t=c.R.a+(x-c.ml-6)/(c.pw-14)*(c.R.b-c.R.a);let i=c.i0,b=1e18;
    for(let k=Math.max(0,c.i0-1);k<=Math.min(S.t.length-1,c.i1+1);k++){const dx=Math.abs(S.t[k]-t);if(dx<b){b=dx;i=k}}
    const cr=cross();cr.setAttribute('x1',c.X(S.t[i]));cr.setAttribute('x2',c.X(S.t[i]));cr.setAttribute('visibility','visible');
    tip.innerHTML='<b>'+fd(S.t[i])+'</b>'+S.s.map(z=>'<br>'+z.n+': '+pre+nf(z.v[i],dec)).join('');tip.style.display='block';
    let L=x+12;if(L+tip.offsetWidth>c.W)L=x-tip.offsetWidth-12;L=Math.max(0,Math.min(L,c.W-tip.offsetWidth));tip.style.left=L+'px';tip.style.top=Math.max(0,yy-30)+'px'};
  // Interacción (mouse y dedos):
  //  · rueda: zoom de fechas · Shift+rueda o rueda sobre el eje de precios: zoom de precio
  //  · arrastrar: mover fechas (con mouse también el precio) · arrastrar sobre el eje: estirar la escala
  //  · pellizco: horizontal = fechas, vertical = precio · doble clic / doble toque: volver
  const lim=(a,b)=>{const t0=S.t[0],t1=fin(S),min=Math.min(4*DIA,t1-t0);let w=Math.max(min,Math.min(b-a,t1-t0));if(a<t0){a=t0}if(a+w>t1){a=t1-w}return{a,b:a+w}};
  const aplicar=r=>{XR[S.grupo]=r;marcar(S.grupo);redibujar(S.grupo)};
  const T=v=>C().log?Math.log(Math.max(v,1e-9)):v,Ti=u=>C().log?Math.exp(u):u;
  const tbInputs=(l0,h0)=>{const tb=box.previousElementSibling;if(!tb||!tb.classList.contains('tb'))return;
    const d=S.fmt==='usd'?0:S.fmt==='btc'?4:2;tb.querySelector('.ymin').value=l0==null?'':+l0.toFixed(d);tb.querySelector('.ymax').value=h0==null?'':+h0.toFixed(d)};
  const fijarY=(l0,h0)=>{if(!(h0>l0))return;YV[S.id].min=l0;YV[S.id].max=h0;tbInputs(l0,h0);dibujar(S)};
  const zoomY=(f,yPx,l0,h0)=>{const c=C(),a0=T(l0),b0=T(h0),m=a0+(c.H-c.mb-yPx)/c.ph*(b0-a0);fijarY(Ti(m-(m-a0)*f),Ti(m+(b0-m)*f))};
  const panY=(dy,l0,h0)=>{const c=C(),a0=T(l0),b0=T(h0),d=dy/c.ph*(b0-a0);fijarY(Ti(a0+d),Ti(b0+d))};
  const volver=()=>{YV[S.id].min=YV[S.id].max=null;tbInputs(null,null);aplicar(inicio(S))};
  svg.addEventListener('wheel',ev=>{ev.preventDefault();const c=C(),r=svg.getBoundingClientRect(),x=ev.clientX-r.left,y=ev.clientY-r.top,f=ev.deltaY>0?1.25:0.8;
    if(ev.shiftKey||x<c.ml){zoomY(f,Math.min(Math.max(y,c.mt),c.H-c.mb),S._lo,S._hi);return}
    const R=c.R,t=R.a+(Math.min(Math.max(x,c.ml+6),c.W-c.mr-8)-c.ml-6)/(c.pw-14)*(R.b-R.a);aplicar(lim(t-(t-R.a)*f,t+(R.b-t)*f))},{passive:false});
  const pts=new Map();let ini=null,ult=0;
  const foto=()=>{const p=[...pts.values()].map(q=>({...q}));return{R:{...XR[S.grupo]},lo:S._lo,hi:S._hi,p,eje:p.length?p[0].x<C().ml:false}};
  svg.addEventListener('pointerdown',ev=>{const r=svg.getBoundingClientRect();svg.setPointerCapture(ev.pointerId);
    pts.set(ev.pointerId,{x:ev.clientX-r.left,y:ev.clientY-r.top,mouse:ev.pointerType==='mouse'});ini=foto();ocultar();
    const ahora=Date.now();if(ev.pointerType!=='mouse'&&pts.size===1&&ahora-ult<300)volver();ult=ahora});
  svg.addEventListener('pointermove',ev=>{const c=C(),r=svg.getBoundingClientRect(),x=ev.clientX-r.left,y=ev.clientY-r.top;
    if(!pts.has(ev.pointerId)){if(ev.pointerType==='mouse')mostrar(x,y);return}
    const q=pts.get(ev.pointerId);q.x=x;q.y=y;const P=[...pts.values()],span=ini.R.b-ini.R.a;
    if(P.length>=2&&ini.p.length>=2){
      const dx0=Math.abs(ini.p[1].x-ini.p[0].x),dy0=Math.abs(ini.p[1].y-ini.p[0].y),dx1=Math.abs(P[1].x-P[0].x),dy1=Math.abs(P[1].y-P[0].y);
      if(dx0>=dy0){const m=(ini.p[0].x+ini.p[1].x)/2,tc=ini.R.a+(m-c.ml)/c.pw*span,f=(dx0||1)/(dx1||1);aplicar(lim(tc-(tc-ini.R.a)*f,tc+(ini.R.b-tc)*f))}
      else zoomY((dy0||1)/(dy1||1),(ini.p[0].y+ini.p[1].y)/2,ini.lo,ini.hi);
      return}
    const dx=P[0].x-ini.p[0].x,dy=P[0].y-ini.p[0].y;
    if(ini.eje){zoomY(Math.exp(dy/120),(c.mt+c.H-c.mb)/2,ini.lo,ini.hi);return}
    if(Math.abs(dx)>2)aplicar(lim(ini.R.a-dx/c.pw*span,ini.R.b-dx/c.pw*span));
    if(P[0].mouse&&Math.abs(dy)>2)panY(dy,ini.lo,ini.hi)});
  const fin=ev=>{pts.delete(ev.pointerId);ini=foto()};
  svg.addEventListener('pointerup',fin);svg.addEventListener('pointercancel',fin);
  svg.addEventListener('pointerleave',ev=>{if(ev.pointerType==='mouse')ocultar()});
  svg.addEventListener('dblclick',volver);
}
SPECS.forEach(S=>{if(!XR[S.grupo])XR[S.grupo]=inicio(S);YV[S.id]={log:S.log,min:null,max:null};barra(S)});
[...new Set(SPECS.map(S=>S.grupo))].forEach(marcar);
const todo=()=>SPECS.forEach(dibujar);todo();
let rt;window.addEventListener('resize',()=>{clearTimeout(rt);rt=setTimeout(todo,120)});
"""
