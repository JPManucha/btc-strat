"""Armado de mensajes para Telegram (HTML) y mail (HTML + texto)."""
from __future__ import annotations

import html
import re
from urllib.parse import quote

from .reglas import Accion, Indicadores, en_pausa

ICONO = {"guardar": "🟪", "compra": "🟦", "recompra": "🟦", "venta": "🟥", "adelanto": "🟩", "pago": "⬜", "aviso": "🟨"}


def _n(x: float, d: int = 0) -> str:
    s = f"{x:,.{d}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def usd(x: float) -> str:
    return "USD " + _n(x)


def btc(x: float) -> str:
    return _n(x, 6) + " BTC"


def confirmador(estado: dict, cfg: dict) -> tuple[str, bool] | None:
    """Reserve Risk como confirmador de compras: no dispara nada, solo dice si acompaña."""
    c = cfg.get("confirmadores", {}).get("reserve_risk", {})
    rr = estado.get("reserve_risk") or {}
    if not c.get("activo", True) or rr.get("valor") is None:
        return None
    u = c.get("umbral_piso", 0.0007)
    v = rr["valor"]
    if v < u:
        return (f"Reserve Risk {_n(v, 5)} < {_n(u, 4)}: zona de piso histórica, confirma la compra", True)
    return (f"Reserve Risk {_n(v, 5)} ≥ {_n(u, 4)}: fuera de la zona de piso histórica, no confirma (la regla igual vale)", False)


def bloque_accion(a: Accion, conf: tuple[str, bool] | None = None) -> str:
    e = html.escape
    out = [f"{ICONO.get(a.tipo, '•')} <b>{e(a.titulo)}</b>"]
    if a.usd:
        out.append(f"Monto: <b>{usd(a.usd)}</b>" + (f" ≈ {btc(a.btc)}" if a.btc and a.tipo != "guardar" else ""))
    if a.motivo:
        out.append(f"Por qué: {e(a.motivo)}")
    for c in a.condiciones:
        out.append(f"  {'✅' if c.cumple else '❌'} {e(c.nombre)}: {e(c.detalle)}")
    if conf and a.tipo in ("compra", "recompra"):
        out.append(f"🔎 Confirmador: {'✅' if conf[1] else '⚪'} {e(conf[0])}")
    if a.id:
        out.append(f"👉 Confirmá con los botones o con /hecho {a.id} (id <code>{a.id}</code>)")
    return "\n".join(out)


def botones(acciones: list[Accion]) -> list | None:
    """Teclado de Telegram: ✅ / ✖️ por cada acción a confirmar."""
    filas = [[{"text": f"✅ Hice: {a.titulo[:28]}", "callback_data": f"ok:{a.id}"},
              {"text": "✖️ No", "callback_data": f"no:{a.id}"}] for a in acciones if a.id]
    return filas or None


def contexto(ind: Indicadores, precio: float, estado: dict, cfg: dict) -> str:
    nuc = cfg["ventas"]["nucleo"] * estado["btc_maximo"]
    lineas = [
        f"<b>Mercado</b>: BTC ahora {usd(precio)} · MVRV {_n(ind.mvrv, 2)} (dato del {ind.fecha_dato:%d/%m/%Y})",
        f"Umbrales del ciclo: vende con MVRV ≥ {_n(ind.venta, 2)} · recompra con MVRV &lt; {_n(ind.recompra, 2)}",
        *([f"Confirmador de compras: {html.escape(conf[0])}"] if (conf := confirmador(estado, cfg)) else []),
        f"Meses desde el halving: {_n(ind.meses_halving, 1)} (ventana de venta: {cfg['ventas']['meses_desde_halving'][0]}–{cfg['ventas']['meses_desde_halving'][1]})",
        f"<b>Tu cartera</b> ({_etiqueta_cartera(cfg)}): {btc(estado['btc'])} + {usd(estado['usdc'])} en USDC · núcleo {btc(nuc)}"
        + (f" · deuda de adelanto {usd(estado['deuda_adelanto_usd'])}" if estado["deuda_adelanto_usd"] > 0 else ""),
    ]
    return "\n".join(lineas)


def _confirma(cfg: dict) -> bool:
    return bool(cfg.get("confirmacion", {}).get("activa"))


def _etiqueta_cartera(cfg: dict) -> str:
    return "lo que confirmaste" if _confirma(cfg) else "con lo recomendado ya hecho"


def fase(ind: Indicadores, cfg: dict, estado: dict | None = None) -> str:
    a, b = cfg["ventas"]["meses_desde_halving"]
    m = ind.meses_halving
    if ind.mvrv < ind.recompra:
        return "Zona de piso: se recompra lo vendido y el aporte va completo a BTC."
    if estado and en_pausa(estado):
        return "Pausa de techo: ya se vendió en este ciclo; el aporte se guarda en USDC hasta la zona de recompra."
    if m < a:
        return f"Acumulación: faltan {a - m:.0f} meses para la ventana de venta."
    if m <= b:
        return "Ventana de venta abierta: se vende solo con euforia y giro de tendencia."
    return "Mercado bajista esperado: se espera el piso para recomprar."


def armar(titulo: str, acciones: list[Accion], ind: Indicadores, precio: float, estado: dict, cfg: dict) -> tuple[str, str, str]:
    """Devuelve (asunto, html, texto)."""
    partes = [f"<b>{html.escape(titulo)}</b>"]
    conf = confirmador(estado, cfg)
    partes += [bloque_accion(a, conf) for a in acciones] or ["Sin operaciones esta vez."]
    partes += [f"<i>{html.escape(fase(ind, cfg, estado))}</i>", contexto(ind, precio, estado, cfg)]
    cuerpo = "\n\n".join(partes)
    urg = any(a.urgente for a in acciones)
    orden = {"venta": 0, "recompra": 1, "adelanto": 2, "pago": 3, "guardar": 4, "compra": 4, "aviso": 5}
    principal = min(acciones, key=lambda a: (not a.urgente, orden.get(a.tipo, 9))).titulo if acciones else "sin operaciones"
    asunto = f"{'⚠️ ' if urg else ''}BTC: {principal}"
    if titulo.startswith("Recordatorio"):
        asunto = f"🔔 Recordatorio — {principal}"
    texto = (re.sub(r"<[^>]+>", "", cuerpo)
             .replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"))
    return asunto, cuerpo, texto


# ---------------------------------------------------------------- mail con diseño
COLOR = {"guardar": "#7c3aed", "venta": "#c0392b", "compra": "#1f6feb", "recompra": "#1f6feb", "adelanto": "#2e8b57",
         "pago": "#6b7280", "aviso": "#b7791f"}


def _boton(texto: str, href: str, fondo: str, color: str = "#fff") -> str:
    return (f"<a href='{href}' style='display:inline-block;background:{fondo};color:{color};text-decoration:none;"
            f"padding:10px 14px;border-radius:8px;font-size:14px;font-weight:bold;margin:4px 6px 4px 0'>{texto}</a>")


def botones_mail(a: Accion, buzon: str) -> str:
    """Botones que abren un mail ya armado hacia la app: al enviarlo, la acción queda confirmada."""
    def mailto(asunto: str, cuerpo: str) -> str:
        return f"mailto:{buzon}?subject={quote(asunto)}&body={quote(cuerpo)}"
    ok = mailto(f"[BTC] HECHO {a.id}", "Confirmo que lo hice tal cual.")
    otro = mailto(f"[BTC] HECHO {a.id}",
                  "Cambiá los números por lo que hiciste realmente y enviá:\n"
                  f"usd={a.usd:.2f}\nbtc={a.btc:.8f}\n")
    no = mailto(f"[BTC] NO {a.id}", "No lo hice.")
    return ("<div style='margin-top:14px;padding-top:12px;border-top:1px solid #eee'>"
            + _boton("✅ Lo hice", ok, "#16a34a") + _boton("✏️ Otro monto", otro, "#e5e7eb", "#111")
            + _boton("✖️ No lo hice", no, "#e5e7eb", "#111")
            + "<div style='font-size:12px;color:#888;margin-top:4px'>Cada botón abre un mail ya escrito: solo tocá Enviar.</div></div>")


def email(titulo: str, acciones: list[Accion], ind: Indicadores, precio: float, estado: dict, cfg: dict,
          buzon: str | None = None) -> str:
    """Mail HTML con estilos en línea (compatible con Gmail)."""
    e = html.escape
    tarjetas = []
    conf = confirmador(estado, cfg)
    for a in acciones:
        c = COLOR.get(a.tipo, "#6b7280")
        conds = "".join(
            f"<tr><td style='padding:6px 8px;font-size:18px;vertical-align:top'>{'✅' if x.cumple else '❌'}</td>"
            f"<td style='padding:6px 0;font-size:14px;color:#333'><b>{e(x.nombre)}</b><br>"
            f"<span style='color:#666'>{e(x.detalle)}</span></td></tr>" for x in a.condiciones)
        monto = (f"<div style='font-size:26px;font-weight:bold;color:{c};margin:8px 0 2px'>{usd(a.usd)}</div>"
                 + (f"<div style='color:#555;font-size:14px'>≈ {btc(a.btc)}</div>" if a.btc and a.tipo != "guardar" else "")) if a.usd else ""
        tarjetas.append(
            f"<div style='border:1px solid #e5e7eb;border-left:6px solid {c};border-radius:10px;padding:16px 18px;margin:0 0 16px;background:#fff'>"
            f"<div style='font-size:12px;letter-spacing:1px;text-transform:uppercase;color:{c};font-weight:bold'>{e(a.tipo)}</div>"
            f"<div style='font-size:20px;font-weight:bold;color:#111;margin-top:4px'>{e(a.titulo)}</div>{monto}"
            + (f"<p style='font-size:15px;color:#333;margin:12px 0 6px'><b>Por qué:</b> {e(a.motivo)}</p>" if a.motivo else "")
            + (f"<table style='border-collapse:collapse;margin-top:4px'>{conds}</table>" if conds else "")
            + (f"<div style='margin-top:8px;padding:8px 10px;border-radius:8px;font-size:13px;"
               f"background:{'#e8f7f1' if conf[1] else '#f3f4f6'};color:{'#00664f' if conf[1] else '#555'}'>"
               f"🔎 <b>Confirmador:</b> {e(conf[0])}</div>" if conf and a.tipo in ('compra', 'recompra') else "")
            + (botones_mail(a, buzon) if a.id and buzon else "")
            + "</div>")
    if not tarjetas:
        tarjetas = ["<div style='padding:16px;background:#fff;border-radius:10px;border:1px solid #e5e7eb'>Sin operaciones esta vez.</div>"]
    a_, b_ = cfg["ventas"]["meses_desde_halving"]
    nuc = cfg["ventas"]["nucleo"] * estado["btc_maximo"]
    fila = lambda k, v: (f"<tr><td style='padding:5px 0;color:#666;font-size:14px'>{k}</td>"
                         f"<td style='padding:5px 0;text-align:right;font-size:14px;color:#111'><b>{v}</b></td></tr>")
    datos = "".join([
        fila("BTC ahora", usd(precio)),
        fila(f"MVRV (dato del {ind.fecha_dato:%d/%m})", _n(ind.mvrv, 2)),
        fila("Vende con MVRV ≥", _n(ind.venta, 2)),
        fila("Recompra con MVRV &lt;", _n(ind.recompra, 2)),
        *([fila("Reserve Risk (confirmador)", ("✅ " if conf[1] else "⚪ ") + _n(estado["reserve_risk"]["valor"], 5))] if conf else []),
        fila("Meses desde el halving", f"{_n(ind.meses_halving, 1)} (ventana {a_}–{b_})"),
    ])
    cartera = "".join([
        fila("BTC", btc(estado["btc"])),
        fila("USDC", usd(estado["usdc"])),
        fila("Núcleo (no se vende)", btc(nuc)),
    ] + ([fila("Deuda de adelanto", usd(estado["deuda_adelanto_usd"]))] if estado["deuda_adelanto_usd"] > 0 else [])
      + ([fila("Pendientes de confirmar", str(len(estado.get("pendientes", {}))))] if estado.get("pendientes") else []))
    caja = lambda t, x: (f"<div style='background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:14px 18px;margin-bottom:16px'>"
                         f"<div style='font-weight:bold;color:#111;margin-bottom:6px'>{t}</div>"
                         f"<table style='width:100%;border-collapse:collapse'>{x}</table></div>")
    return (
        "<div style='background:#f3f4f6;padding:24px 12px;font-family:Arial,Helvetica,sans-serif'>"
        "<div style='max-width:560px;margin:0 auto'>"
        f"<div style='background:#111827;color:#fff;border-radius:10px;padding:16px 18px;margin-bottom:16px'>"
        f"<div style='font-size:13px;color:#f7931a;font-weight:bold'>₿ ESTRATEGIA BTC POR ZONAS</div>"
        f"<div style='font-size:18px;margin-top:4px'>{e(titulo)}</div></div>"
        + "".join(tarjetas)
        + f"<div style='background:#fff7e6;border-radius:10px;padding:12px 18px;margin-bottom:16px;color:#7a4b00;font-size:14px'>"
          f"<b>Fase:</b> {e(fase(ind, cfg, estado))}</div>"
        + caja("Mercado y umbrales", datos)
        + caja(f"Tu cartera <span style='font-weight:normal;color:#888;font-size:12px'>({_etiqueta_cartera(cfg)})</span>", cartera)
        + "<div style='color:#888;font-size:12px;text-align:center;line-height:1.5'>"
        + ("Si no confirmás, te lo vuelvo a recordar cada día hasta que venza.<br>" if _confirma(cfg)
           else "Si hiciste otra cosa, corregilo en Telegram con /ajustar.<br>")
        + "La app avisa; la decisión y la operación son tuyas.</div>"
        "</div></div>")
