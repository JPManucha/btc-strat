"""Panel HTML autocontenido: resumen de pasos ejecutados, tenencia, mercado y simulador.

Se genera en cada revisión (panel.html), se adjunta al resumen semanal y se manda con /panel.
Los gráficos son SVG hechos acá mismo (sin librerías); el simulador usa Chart.js desde un CDN.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
from pathlib import Path

import pandas as pd

from .reglas import Indicadores, condiciones_techo
from .mensajes import fase

TPL_SIM = Path(__file__).with_name("simulador.tpl.html")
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
            fmt_y=lambda v: fm(v), escalon=False, cid="g") -> str:
    """Gráfico de líneas con eje de fechas común. series: [{nombre, valores, color}]."""
    W, H, ml, mr, mt, mb = 440, alto, 44, 66, 10, 22
    vals = [v for s in series for v in s["valores"] if v is not None] + [y for y, *_ in lineas_h]
    vals += [m["y"] for m in marcas]
    lo, hi = min(vals), max(vals)
    if log:
        lo, hi = lo * 0.92, hi * 1.08
    else:
        pad = (hi - lo) * 0.08 or 1
        lo, hi = max(0, lo - pad) if lo >= 0 else lo - pad, hi + pad
    t0, t1 = fechas[0].value, fechas[-1].value
    X = _escala(t0, t1, ml, W - mr)
    Y = _escala(lo, hi, H - mb, mt, log)
    o = [f"<svg viewBox='0 0 {W} {H}' class='chart' id='{cid}' role='img'>"]
    # grilla y eje y
    if log:
        ticks = [10 ** e * k for e in range(0, 8) for k in (1, 2, 5) if lo <= 10 ** e * k <= hi]
    else:
        paso = 10 ** math.floor(math.log10((hi - lo) / 4 or 1))
        paso *= next(k for k in (1, 2, 2.5, 5, 10) if (hi - lo) / (paso * k) <= 5)
        ticks = [paso * i for i in range(math.ceil(lo / paso), math.floor(hi / paso) + 1)]
    for t in ticks:
        o.append(f"<line x1='{ml}' x2='{W - mr}' y1='{Y(t):.1f}' y2='{Y(t):.1f}' class='grid'/>"
                 f"<text x='{ml - 6}' y='{Y(t) + 4:.1f}' class='ax' text-anchor='end'>{fmt_y(t)}</text>")
    # eje x: un rótulo por trimestre o por mes
    meses = pd.date_range(fechas[0].normalize().replace(day=1), fechas[-1], freq="MS")
    salto = max(1, len(meses) // 4)
    for m in meses[::salto]:
        if m < fechas[0]:
            continue
        o.append(f"<text x='{X(m.value):.1f}' y='{H - 8}' class='ax' text-anchor='middle'>{m:%m/%y}</text>")
    # umbrales horizontales
    for y, nombre, color in lineas_h:
        o.append(f"<line x1='{ml}' x2='{W - mr}' y1='{Y(y):.1f}' y2='{Y(y):.1f}' stroke='{color}' stroke-width='1.5' "
                 f"stroke-dasharray='5 4'/><text x='{W - mr + 6}' y='{Y(y) + 4:.1f}' class='lb'>{nombre}</text>")
    # series
    datos_js = []
    for s in series:
        pts, prev = [], None
        for f, v in zip(fechas, s["valores"]):
            if v is None:
                continue
            x, y = X(f.value), Y(v)
            if escalon and prev is not None:
                pts.append(f"{x:.1f},{prev:.1f}")
            pts.append(f"{x:.1f},{y:.1f}")
            prev = y
        o.append(f"<polyline points='{' '.join(pts)}' fill='none' stroke='{s['color']}' stroke-width='2' "
                 "stroke-linejoin='round' stroke-linecap='round'/>")
        ult = next((v for v in reversed(s["valores"]) if v is not None), None)
        if ult is not None and len(series) > 1:
            o.append(f"<text x='{W - mr + 6}' y='{Y(ult) + 4:.1f}' class='lb'>{html.escape(s['nombre'])}</text>")
        datos_js.append({"n": s["nombre"], "c": s["color"], "v": s["valores"]})
    # marcas (pasos ejecutados)
    for m in marcas:
        x, y = X(pd.Timestamp(m["fecha"]).value), Y(m["y"])
        o.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='5' fill='{m['color']}' stroke='#fff' stroke-width='2'>"
                 f"<title>{html.escape(m['texto'])}</title></circle>")
    o.append(f"<line class='cross' x1='0' x2='0' y1='{mt}' y2='{H - mb}' visibility='hidden'/>")
    o.append("</svg>")
    meta = {"x0": ml, "x1": W - mr, "W": W, "xs": [round(X(f.value), 1) for f in fechas], "f": [f"{f:%d/%m/%Y}" for f in fechas], "s": datos_js,
            "fmt": "btc" if fmt_y is _fbtc else ("mvrv" if fmt_y is _fmvrv else "usd")}
    return "".join(o) + f"<script type='application/json' data-for='{cid}'>{json.dumps(meta)}</script>"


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
         .replace("__R0__", str(seed["R0"])))
    s = s.replace('id="b0" type="number" min="0" step="0.001" value="0"',
                  f'id="b0" type="number" min="0" step="0.001" value="{estado["btc"]:.4f}"')
    s = s.replace('id="ap" type="number" min="0" step="100" value="1000"',
                  f'id="ap" type="number" min="0" step="100" value="{cfg["aporte_mensual_usd"]:.0f}"')
    return s


# ------------------------------------------------------------------ panel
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

    def tile(titulo, valor_, sub=""):
        return (f"<div class='tile'><div class='tt'>{titulo}</div><div class='tv'>{valor_}</div>"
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
    filas_c = "".join(f"<li>{'✅' if c.cumple else '❌'} <b>{e(c.nombre)}</b><br><span>{e(c.detalle)}</span></li>"
                      for c in conds)
    hacia_venta = ind.venta / ind.mvrv - 1
    hacia_recompra = ind.recompra / ind.mvrv - 1
    if ind.mvrv < ind.recompra:
        dist = "Estás en <b>zona de piso</b>: el MVRV está debajo del umbral de recompra."
    elif ind.mvrv >= ind.venta:
        dist = "El MVRV está en <b>zona de euforia</b> (sobre el umbral de venta)."
    else:
        dist = (f"El MVRV tiene que subir <b>{hacia_venta:.0%}</b> para la zona de venta "
                f"o bajar <b>{-hacia_recompra:.0%}</b> para la de recompra.")
    pos = min(1, max(0, ind.meses_halving / 48))
    barra = (f"<div class='bar'><div class='win' style='left:{a / 48:.1%};width:{(b - a) / 48:.1%}'></div>"
             f"<div class='now' style='left:{pos:.1%}'></div></div>"
             f"<div class='barl'><span>halving</span><span>ventana de venta {a}–{b} meses</span><span>48 meses</span></div>")
    mercado = (f"<div class='card'><h2>Mercado hoy</h2>"
               f"<div class='kv'><div><span>BTC</span><b>USD {fm(precio)}</b></div>"
               f"<div><span>MVRV</span><b>{fm(ind.mvrv, 2)}</b></div>"
               f"<div><span>Vende con MVRV ≥</span><b>{fm(ind.venta, 2)}</b></div>"
               f"<div><span>Recompra con MVRV &lt;</span><b>{fm(ind.recompra, 2)}</b></div></div>"
               f"<p class='fase'>{e(fase(ind, cfg, estado))}</p><p>{dist}</p>"
               f"<p class='mut'>Meses desde el halving: <b>{fm(ind.meses_halving, 1)}</b></p>{barra}"
               f"<h3>Condiciones de venta</h3><ul class='conds'>{filas_c}</ul></div>")

    # ---- gráficos
    d2 = df[df.index >= pd.Timestamp(hoy) - pd.Timedelta(days=730)].dropna()
    fechas = list(d2.index)
    marcas = [{"fecha": h["fecha"], "y": h["precio"], "color": COL[h["tipo"]],
               "texto": f"{h['fecha']}: {NOMBRE[h['tipo']]} USD {fm(h['usd'])}"
               + (f" ≈ {fm(h['btc'], 6)} BTC" if h['btc'] else " en USDC") + f" a {fm(h['precio'])}"}
              for h in ops if h["precio"] and pd.Timestamp(h["fecha"]) >= fechas[0]]
    tipos = sorted({m["color"] for m in marcas})
    ley = "".join(f"<span><i style='background:{COL[t]}'></i>{NOMBRE[t]}</span>" for t in COL
                  if COL[t] in tipos)
    g_precio = grafico([{"nombre": "Precio", "valores": list(d2["precio"]), "color": "#191919"}], fechas, 230, True,
                       marcas=marcas, fmt_y=_fusd, cid="gp")
    g_mvrv = grafico([{"nombre": "MVRV", "valores": list(d2["mvrv"]), "color": "#191919"}], fechas, 170,
                     lineas_h=[(ind.venta, "vende", "#f47230"), (ind.recompra, "recompra", "#00b894")],
                     fmt_y=_fmvrv, cid="gm")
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
                          "<span><i style='background:#00b894'></i>BTC + USDC (en BTC)</span>"
                          "<span><i style='background:#999'></i>Solo DCA</span></div>"
                          + grafico([{"nombre": "Tus BTC", "valores": est, "color": "#257de0"},
                                     {"nombre": "Con USDC", "valores": eq, "color": "#00b894"},
                                     {"nombre": "Solo DCA", "valores": dca, "color": "#999999"}],
                                    fh, 190, escalon=True, fmt_y=_fbtc, cid="gt") + "</div>")

    # ---- pendientes y pasos
    pend = estado.get("pendientes", {})
    t_pend = "".join(f"<tr><td><code>{i}</code></td><td>{e(p['titulo'])}</td><td class='n'>USD {fm(p['usd'])}</td>"
                     f"<td>vence {dt.date.fromisoformat(p['vence']):%d/%m}</td></tr>" for i, p in pend.items())
    t_pasos = "".join(
        f"<tr><td>{dt.date.fromisoformat(h['fecha'][:10]):%d/%m/%y}</td>"
        f"<td><i class='dot' style='background:{COL.get(h['tipo'], '#ccc')}'></i>{NOMBRE.get(h['tipo'], h['tipo'])}</td>"
        f"<td class='n'>{'USD ' + fm(h['usd']) if h['usd'] else ''}</td>"
        f"<td class='n'>{fm(h['btc'], 6) if h['btc'] else ''}</td>"
        f"<td class='n'>{fm(h['precio']) if h['precio'] else ''}</td>"
        f"<td class='mut'>{e(h['origen'])}</td><td class='n'>{fm(h['btc_total'], 6)}</td></tr>"
        for h in reversed(hist[-200:]))
    pasos = (f"<div class='card'><h2>Pendientes de confirmar</h2>"
             + (f"<table>{t_pend}</table>" if t_pend else "<p class='mut'>Nada pendiente.</p>") + "</div>"
             f"<div class='card'><h2>Pasos ejecutados</h2>"
             + ("<div class='scroll'><table><thead><tr><th>Fecha</th><th>Paso</th><th class='n'>USD</th>"
                "<th class='n'>BTC</th><th class='n'>Precio</th><th>Origen</th><th class='n'>BTC total</th></tr></thead>"
                f"<tbody>{t_pasos}</tbody></table></div>"
                + ("<button class='mas' onclick=\"this.previousElementSibling.classList.add('todo');this.remove()\">"
                   f"Ver todos ({len(hist)})</button>" if len(hist) > 10 else "") if t_pasos else "<p class='mut'>Todavía no hay pasos registrados.</p>")
             + "</div>")

    sim = json.dumps(simulador(df, estado, cfg))
    return PLANTILLA.format(
        fecha=f"{hoy:%d/%m/%Y}", dato=f"{ind.fecha_dato:%d/%m/%Y}", tiles=tiles, mercado=mercado,
        g_precio=g_precio, g_mvrv=g_mvrv, ley=ley or "<span class='mut'>Los puntos son tus operaciones.</span>",
        g_tenencia=g_tenencia, pasos=pasos, sim=sim.replace("</", "<\\/"))


PLANTILLA = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Panel estrategia BTC</title>
<style>
:root{{--bg:#f3f4f6;--s:#fff;--t:#191919;--t2:#666;--line:#e5e7eb;--acc:#f7931a}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--t);font:15px/1.45 -apple-system,Segoe UI,Roboto,Arial,sans-serif}}
header{{background:#111827;color:#fff;padding:16px 18px}}header small{{color:var(--acc);font-weight:700;letter-spacing:.5px}}
header h1{{margin:4px 0 0;font-size:20px;font-weight:600}}header p{{margin:2px 0 0;color:#aab;font-size:13px}}
nav{{display:flex;gap:6px;padding:10px 12px 0;max-width:980px;margin:0 auto}}
nav button{{flex:1;border:0;padding:10px;border-radius:10px 10px 0 0;background:#e5e7eb;font:600 15px inherit;color:var(--t2);cursor:pointer}}
nav button.on{{background:var(--s);color:var(--t)}}
main{{max-width:980px;margin:0 auto;padding:0 12px 24px}}
.tab{{display:none}}.tab.on{{display:block}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;background:var(--s);padding:12px;border-radius:0 0 12px 12px}}
.tile{{border:1px solid var(--line);border-radius:10px;padding:10px 12px}}.tt{{font-size:12px;color:var(--t2);text-transform:uppercase;letter-spacing:.5px}}
.tv{{font-size:19px;font-weight:700;margin:2px 0}}.ts{{font-size:13px;color:var(--t2)}}
.card{{background:var(--s);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-top:12px;position:relative}}
h2{{font-size:17px;margin:0 0 8px}}h3{{font-size:14px;margin:14px 0 6px}}
.kv{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px}}.kv div{{background:#f9fafb;border-radius:8px;padding:8px 10px}}
.kv span{{display:block;font-size:12px;color:var(--t2)}}.kv b{{font-size:18px}}
.fase{{background:#fff7e6;color:#7a4b00;border-radius:8px;padding:8px 10px}}.mut{{color:var(--t2)}}
.bar{{position:relative;height:10px;background:#e5e7eb;border-radius:5px;margin:6px 0 2px}}.win{{position:absolute;top:0;bottom:0;background:#fcd9c4;border-radius:5px}}
.now{{position:absolute;top:-4px;width:4px;height:18px;margin-left:-2px;background:#191919;border-radius:2px}}
.barl{{display:flex;justify-content:space-between;font-size:11px;color:var(--t2)}}
.conds{{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:6px}}
.conds li{{background:#f9fafb;border-radius:8px;padding:8px 10px;font-size:14px}}.conds span{{color:var(--t2);font-size:13px}}
.chart{{width:100%;height:auto;display:block}}.grid{{stroke:#eee}}.ax{{font-size:10px;fill:#777}}.lb{{font-size:11px;fill:#444}}
.cross{{stroke:#999;stroke-width:1}}
.ley{{display:flex;flex-wrap:wrap;gap:12px;font-size:13px;color:var(--t2);margin-bottom:4px}}.ley i,.dot{{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:middle}}
.tip{{position:absolute;pointer-events:none;background:#111827;color:#fff;font-size:12px;padding:6px 8px;border-radius:6px;white-space:nowrap;display:none;z-index:5}}
table{{width:100%;border-collapse:collapse;font-size:14px}}td,th{{padding:7px 6px;border-bottom:1px solid var(--line);text-align:left}}
th{{font-size:12px;color:var(--t2);font-weight:600}}td{{white-space:nowrap}}.scroll:not(.todo) tbody tr:nth-child(n+11){{display:none}}
.mas{{margin-top:8px;border:0;background:#e5e7eb;border-radius:8px;padding:8px 12px;font:600 14px inherit;cursor:pointer}}.n{{text-align:right;font-variant-numeric:tabular-nums}}.scroll{{overflow-x:auto}}
iframe{{width:100%;height:1500px;border:0;background:var(--s);border-radius:0 0 12px 12px}}
footer{{text-align:center;color:var(--t2);font-size:12px;margin-top:14px}}
</style></head><body>
<header><small>₿ ESTRATEGIA BTC POR ZONAS</small><h1>Panel al {fecha}</h1><p>Datos de mercado al {dato}</p></header>
<nav><button class="on" data-t="r">Resumen</button><button data-t="s">Simulador</button></nav>
<main>
<section class="tab on" id="t-r">
<div class="tiles">{tiles}</div>
{mercado}
<div class="card"><h2>Precio (2 años) y tus operaciones</h2><div class="ley">{ley}</div>{g_precio}</div>
<div class="card"><h2>MVRV y umbrales del ciclo</h2>{g_mvrv}</div>
{g_tenencia}
{pasos}
<footer>La app avisa; la decisión y la operación son tuyas. No es asesoramiento financiero.</footer>
</section>
<section class="tab" id="t-s"><iframe id="sim" title="Simulador"></iframe></section>
</main>
<script>
const SIM={sim};
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{{
 document.querySelectorAll('nav button,.tab').forEach(x=>x.classList.remove('on'));
 b.classList.add('on');document.getElementById('t-'+b.dataset.t).classList.add('on');
 const f=document.getElementById('sim');if(b.dataset.t==='s'&&!f.srcdoc)f.srcdoc=SIM;}});
const nf=(v,d)=>v==null?'—':v.toLocaleString('es-AR',{{minimumFractionDigits:d,maximumFractionDigits:d}});
document.querySelectorAll('script[data-for]').forEach(s=>{{
 const M=JSON.parse(s.textContent),svg=document.getElementById(s.dataset.for),card=svg.parentNode,
  cr=svg.querySelector('.cross'),tip=document.createElement('div');tip.className='tip';card.appendChild(tip);
 const d=M.fmt==='btc'?6:M.fmt==='mvrv'?2:0,pre=M.fmt==='usd'?'USD ':'';
 const mv=ev=>{{const r=svg.getBoundingClientRect(),x=(ev.clientX-r.left)*M.W/r.width;
  if(x<M.x0||x>M.x1){{cr.setAttribute('visibility','hidden');tip.style.display='none';return}}
  let i=0;for(let k=1;k<M.xs.length;k++)if(Math.abs(M.xs[k]-x)<Math.abs(M.xs[i]-x))i=k;
  const px=M.xs[i];cr.setAttribute('x1',px);cr.setAttribute('x2',px);cr.setAttribute('visibility','visible');
  tip.innerHTML='<b>'+M.f[i]+'</b>'+M.s.map(z=>'<br>'+z.n+': '+pre+nf(z.v[i],d)).join('');
  const cb=card.getBoundingClientRect();tip.style.display='block';
  let L=ev.clientX-cb.left+12;if(L+tip.offsetWidth>cb.width)L=ev.clientX-cb.left-tip.offsetWidth-12;
  tip.style.left=L+'px';tip.style.top=(ev.clientY-cb.top-10)+'px';}};
 svg.addEventListener('pointermove',mv);svg.addEventListener('pointerleave',()=>{{cr.setAttribute('visibility','hidden');tip.style.display='none'}});
}});
</script></body></html>"""
