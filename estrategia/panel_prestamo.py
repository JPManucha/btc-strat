"""Pestaña "Préstamo" del panel: estado de la deuda, qué hacer hoy, matriz de cuándo cancelar y
calculadora de ampliación. La matriz y la calculadora se recalculan en el navegador al cambiar los supuestos
(las fórmulas son las de estrategia/deuda.py)."""
from __future__ import annotations

import datetime as dt
import html
import json

from . import deuda


def fm(x: float, d: int = 0) -> str:
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct(x: float, d: int = 0) -> str:
    return fm(x * 100, d) + "%"


AYUDA = {
    "ltv": "Deuda (con el interés acumulado) ÷ valor de la garantía en BTC. Nexo te avisa desde 71,4% y repaga solo al 83,33%.",
    "caida": "Cuánto puede caer BTC desde hoy hasta que llegue el primer aviso de Nexo (LTV 71,4%), contando solo el BTC como garantía.",
    "zona": "Piso: MVRV debajo del umbral de recompra. Techo: MVRV sobre el umbral de venta o ya vendiste en este ciclo. Neutral: el resto.",
    "matriz": "Qué pasa si cancelás todo el préstamo con BTC a esa suba (desde tu precio de entrada) y después de esos días. "
              "Ganancia: cuánto mejor quedás que sin la parte apalancada, ya descontados interés y spread. Solo BTC como garantía.",
    "cp": "Pagar el préstamo rinde la tasa anual seguro. Comprar BTC conviene solo si su retorno esperado es mayor y el LTV lo permite.",
    "ampliar": "Solo con las condiciones a la vez: zona de piso, LTV final bajo el tope, reserva para otra caída y plata que no necesitás pronto.",
}


def _i(t: str) -> str:
    t = html.escape(t)
    return f"<span class='i' tabindex='0' role='button' aria-label='{t}' data-tip='{t}'>i</span>"


def seccion(precio: float, mvrv: float, venta: float, recompra: float, cfg: dict, estado: dict, hoy: dt.date) -> str:
    e = html.escape
    p = cfg.get("prestamo", {})
    dec = deuda.decidir(precio, mvrv, venta, recompra, cfg, estado, hoy)
    m, dd = deuda.parametros(cfg)
    if dec is None:
        estado_html = ("<div class='card'><h2>Tu préstamo</h2><p class='mut'>No hay préstamo activo "
                       "(<code>prestamo.activo: false</code> o <code>/prestamo saldado</code>). La matriz de abajo sirve para simular uno.</p></div>")
        hoy_html = ""
    else:
        zona_txt = {"piso": "🟢 Piso", "techo": "🔴 Techo", "neutral": "⚪ Neutral"}[dec.zona]
        estado_html = (
            "<div class='card'><h2>Tu préstamo hoy</h2><div class='kv'>"
            f"<div><span>Deuda con interés</span><b>USD {fm(dec.deuda_usd)}</b></div>"
            f"<div><span>LTV (solo BTC){_i(AYUDA['ltv'])}</span><b class='{'malo' if dec.ltv >= m['ltv_bajar'] else ''}'>{pct(dec.ltv)}</b></div>"
            f"<div><span>Días · interés</span><b>{dec.dias} d · USD {fm(dec.interes_usd)}</b></div>"
            f"<div><span>Caída hasta el aviso{_i(AYUDA['caida'])}</span><b>{pct(dec.caida_aviso)}</b></div>"
            f"<div><span>BTC vs entrada</span><b>{'+' if dec.suba >= 0 else '−'}{pct(abs(dec.suba), 1)}</b></div>"
            f"<div><span>Zona{_i(AYUDA['zona'])}</span><b>{zona_txt}</b></div>"
            "</div></div>")
        if dec.hoy:
            h = dec.hoy
            cancelar = (f"<div class='dec {h.accion}'><span>Parte apalancada (USD {fm(p.get('apalancado_usd', 0))})</span>"
                        f"<b>{deuda.TEXTO_ACCION[h.accion]}</b><em>Si cancelás hoy: {'+' if h.ganancia_usd >= 0 else '−'}USD "
                        f"{fm(abs(h.ganancia_usd))} contra no haberla pedido · LTV {pct(h.ltv)}</em></div>")
        else:
            cancelar = ("<div class='dec'><span>Cancelar</span><b>Sin parte apalancada</b><em>Cargá <code>prestamo.apalancado_usd</code> "
                        "si usás el préstamo para comprar BTC y la app te marca cuándo cancelar.</em></div>")
        conds = "".join(f"<li>{'✅' if ok else '❌'} <b>{e(n)}</b><br><span>{e(det)}</span></li>"
                        for n, ok, det in dec.condiciones_ampliar)
        hoy_html = (
            "<div class='card'><h2>¿Qué hacer hoy?</h2>" + cancelar +
            f"<div class='dec {'cancelar' if dec.comprar_o_pagar == 'comprar' else 'mantener'}'>"
            f"<span>Plata extra (aporte, sueldo){_i(AYUDA['cp'])}</span>"
            f"<b>{'🟢 Comprar BTC' if dec.comprar_o_pagar == 'comprar' else '💵 Pagar el préstamo'}</b><em>{e(dec.motivo_cp)}</em></div>"
            f"<div class='dec {'cancelar' if dec.ampliar_usd > 0 else 'esperar'}'><span>Ampliar la deuda{_i(AYUDA['ampliar'])}</span>"
            f"<b>{'Hasta USD ' + fm(dec.ampliar_usd) if dec.ampliar_usd > 0 else 'No ampliar'}</b><em>{e(dec.motivo_ampliar)}</em></div>"
            f"<ul class='conds'>{conds}</ul></div>")

    # supuestos por defecto de la matriz (editables en el navegador)
    entrada = p.get("precio_entrada") or precio
    apal = p.get("apalancado_usd", 0) or 0
    comprado = apal * (1 - m["spread"]) / entrada if entrada else 0
    btc_propio = max(0.0, p.get("colateral_btc", 0) - comprado)
    simulado = apal <= 0
    nota = ""
    if simulado:   # sin parte apalancada: simula pedir hasta el 50% de LTV para comprar BTC
        apal = round(deuda.ampliacion_maxima(btc_propio * entrada, p.get("monto_usd", 0), dd["ltv_maximo_nexo"], m["spread"]))
        if apal >= 100:
            nota = ("Todavía no usaste el préstamo para comprar BTC: la matriz simula pedir hasta 50% de LTV "
                    f"(USD {fm(apal)}) y comprar BTC. Cambiá los supuestos para probar otros montos.")
        else:
            apal = 1000
            nota = ("Todavía no usaste el préstamo para comprar BTC, y con tu garantía ya estás cerca del 50% de LTV. "
                    "La matriz simula USD 1.000 como ejemplo: cambiá los supuestos para probar otros montos.")
    dias_hoy = max(0, (hoy - dt.date.fromisoformat(p["fecha"])).days) if p.get("fecha") else 0
    datos = {"entrada": round(entrada), "btc": round(btc_propio, 6), "deuda": p.get("monto_usd", 0), "apal": apal,
             "tasa": p.get("tasa_anual", 0.1253), "spread": m["spread"], "obj": m["objetivo_usd"],
             "plazo": m["plazo_max_dias"], "ltvb": m["ltv_bajar"], "dias": deuda.DIAS, "subas": deuda.SUBAS,
             "hoy": {"suba": precio / entrada - 1 if entrada else 0, "dias": dias_hoy}, "precio": round(precio),
             "garantia": round(p.get("colateral_btc", 0) * precio), "deudaTotal": p.get("monto_usd", 0) + (p.get("apalancado_usd", 0) or 0),
             "tope": dd["ltv_tope_ampliar"]}
    campo = lambda k, t, paso: (f"<label>{t}<input data-k='{k}' type='number' step='{paso}'></label>")
    matriz_html = (
        f"<div class='card'><h2>Matriz: cuándo cancelar{_i(AYUDA['matriz'])}</h2>"
        + (f"<p class='mut'>{nota}</p>" if nota else "")
        + "<div class='sup'>"
        + campo("entrada", "Precio de entrada (USD)", "100") + campo("btc", "Tu BTC en garantía", "0.0001")
        + campo("deuda", "Deuda previa (USD)", "50") + campo("apal", "Préstamo para comprar BTC (USD)", "50")
        + campo("tasa", "Tasa anual", "0.0001") + campo("spread", "Spread por operación", "0.001")
        + campo("obj", "Ganancia objetivo (USD)", "25") + campo("plazo", "Plazo máximo (días)", "15")
        + campo("ltvb", "LTV para bajar deuda", "0.01")
        + "</div><div class='tb mtb'><button data-v='a' class='on'>Qué hacer</button><button data-v='g'>Ganancia USD</button>"
          "<button data-v='l'>LTV</button><button class='rs' data-v='reset' title='Volver a los valores de config.yml'>↺</button></div>"
          "<div class='scroll todo'><table class='mx' id='mx'></table></div>"
          "<p class='ayuda'>El recuadro marca dónde estás hoy. <b>✅ Cancelar</b>: ganancia ≥ objetivo · <b>⚠️ Bajar deuda</b>: LTV ≥ el de alerta · "
          "<b>⏱ Cerrar por tiempo</b>: pasó el plazo sin llegar al objetivo · <b>Mantener</b>: ganás poco · <b>Esperar</b>: vas perdiendo, sin riesgo de LTV.</p></div>")
    calc = ("<div class='card'><h2>Calculadora: cuánto ampliar</h2><div class='sup'>"
            "<label>Garantía en BTC (USD)<input id='cg' type='number' step='50'></label>"
            "<label>Deuda actual (USD)<input id='cd' type='number' step='50'></label>"
            "<label>LTV objetivo<input id='ct' type='number' step='0.01'></label></div>"
            "<p id='cr' class='res'></p><p class='ayuda'>Supone que lo que pedís lo pasás a BTC y queda como garantía: "
            "X = (LTV·Garantía − Deuda) ÷ (1 − LTV·(1 − spread)). Solo ampliá en zona de piso, con reserva y sin superar el tope.</p></div>")
    return (f"<div class='g2'><div class='col'>{estado_html}{calc}</div><div class='col'>{hoy_html}</div></div>"
            f"<div class='solo'>{matriz_html}</div>"
            f"<script type='application/json' id='pdata'>{json.dumps(datos)}</script>")


CSS = """
.dec{background:#f9fafb;border-radius:8px;padding:8px 10px;margin:0 0 8px;border-left:4px solid #cfd8e3}
.dec>span{display:block;font-size:12px;color:var(--t2)}.dec b{display:block;font-size:17px;margin:2px 0}.dec em{display:block;font-style:normal;font-size:13px;color:var(--t2)}
.dec.cancelar{border-color:#00b894;background:#e8f7f1}.dec.bajar{border-color:#e5484d;background:#fdecec}.dec.cerrar{border-color:#f47230;background:#fff1e8}
.dec.mantener{border-color:#f2a600;background:#fff8e1}.dec.esperar{border-color:#b0b7c3}
b.malo{color:#c62828}
.sup{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px 10px;margin:0 0 8px}
.sup label{display:flex;flex-direction:column;font-size:12px;color:var(--t2);gap:2px}
.sup input{border:1px solid var(--line);border-radius:6px;padding:5px 7px;font:14px inherit;color:var(--t);width:100%}
.mx td,.mx th{text-align:center;padding:6px 5px;font-size:13px}.mx th:first-child,.mx td:first-child{text-align:right;position:sticky;left:0;background:#fff;font-weight:600}
.mx td.cancelar{background:#e8f7f1;color:#00664f;font-weight:600}.mx td.bajar{background:#fdecec;color:#b71c1c;font-weight:600}
.mx td.cerrar{background:#fff1e8;color:#a84300}.mx td.mantener{background:#fff8e1;color:#7a5a00}.mx td.esperar{background:#f3f4f6;color:#666}
.mx td.aqui{outline:2px solid #191919;outline-offset:-2px}
.res{font-size:16px;background:#f9fafb;border-radius:8px;padding:8px 10px}
@media(max-width:520px){.sup{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""

JS = r"""
(function(){const el=document.getElementById('pdata');if(!el)return;const D0=JSON.parse(el.textContent);let D={...D0},vista='a';
const T={bajar:'⚠️ Bajar deuda',cancelar:'✅ Cancelar',cerrar:'⏱ Cerrar x tiempo',esperar:'Esperar',mantener:'Mantener'};
const n=(v,d)=>v.toLocaleString('es-AR',{minimumFractionDigits:d,maximumFractionDigits:d});
function celda(r,d){const s=D.spread,bc=D.apal*(1-s)/D.entrada,p=D.entrada*(1+r),f=1+D.tasa*d/365;
  const g=bc*p*(1-s)-D.apal*f,l=(D.deuda+D.apal)*f/((D.btc+bc)*p);
  const a=l>=D.ltvb?'bajar':g>=D.obj?'cancelar':d>=D.plazo?'cerrar':g<0?'esperar':'mantener';return{g,l,a}}
function cerca(arr,v){let i=0;arr.forEach((x,k)=>{if(Math.abs(x-v)<Math.abs(arr[i]-v))i=k});return i}
function dibujar(){const ri=cerca(D.subas,D0.hoy.suba),di=cerca(D.dias,D0.hoy.dias);
  let h='<thead><tr><th>BTC</th>'+D.dias.map(d=>`<th>${d} d</th>`).join('')+'</tr></thead><tbody>';
  D.subas.forEach((r,i)=>{h+=`<tr><td>${r>0?'+':''}${Math.round(r*100)}%</td>`;D.dias.forEach((d,j)=>{const c=celda(r,d);
    const t=vista==='a'?T[c.a]:vista==='g'?(c.g>=0?'+':'−')+'$'+n(Math.abs(c.g),0):n(c.l*100,0)+'%';
    h+=`<td class="${c.a}${i===ri&&j===di?' aqui':''}" title="Ganancia ${c.g>=0?'+':'−'}USD ${n(Math.abs(c.g),0)} · LTV ${n(c.l*100,0)}%">${t}</td>`});h+='</tr>'});
  document.getElementById('mx').innerHTML=h+'</tbody>'}
const ins=[...document.querySelectorAll('.sup input[data-k]')];
const cargar=()=>ins.forEach(i=>i.value=D[i.dataset.k]);
ins.forEach(i=>i.oninput=()=>{const v=parseFloat(i.value);if(!isNaN(v)){D[i.dataset.k]=v;dibujar()}});
document.querySelector('.mtb').onclick=ev=>{const b=ev.target.closest('button');if(!b)return;
  if(b.dataset.v==='reset'){D={...D0};cargar()}else{vista=b.dataset.v;document.querySelectorAll('.mtb [data-v]').forEach(x=>x.classList.toggle('on',x===b))}dibujar()};
cargar();dibujar();
const cg=document.getElementById('cg'),cd=document.getElementById('cd'),ct=document.getElementById('ct'),cr=document.getElementById('cr');
cg.value=D0.garantia;cd.value=D0.deudaTotal;ct.value=D0.tope;
function calc(){const C=+cg.value,De=+cd.value,t=+ct.value,s=D.spread;if(!(C>0)||!(t>0&&t<1)){cr.textContent='';return}
  const l=De/C,x=(t*C-De)/(1-t*(1-s));
  cr.innerHTML=x>1?`LTV hoy <b>${n(l*100,0)}%</b> → podés pedir <b>USD ${n(x,0)}</b> y comprar BTC (≈ ${n(x*(1-s)/D0.precio,5)} BTC a USD ${n(D0.precio,0)}) para quedar en ${n(t*100,0)}%.`
    :`LTV hoy <b>${n(l*100,0)}%</b>: ya estás en ${n(t*100,0)}% o más. No hay margen para ampliar; para volver a ${n(t*100,0)}% tendrías que pagar ~USD ${n(De-t*C,0)}.`}
[cg,cd,ct].forEach(i=>i.oninput=calc);calc();
})();
"""
