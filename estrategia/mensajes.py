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
# mismos colores que el panel (design system btc-strat): texto/botón ≥ 4,5:1 sobre blanco, y un fondo suave
COLOR = {"guardar": "#9a5b00", "venta": "#b8470f", "compra": "#1d6bc2", "recompra": "#00745c", "adelanto": "#5b3fd1",
         "pago": "#555555", "aviso": "#555555"}
FONDO = {"guardar": "#fff6e0", "venta": "#fff1e8", "compra": "#eaf2fc", "recompra": "#e8f7f1", "adelanto": "#f0edfc",
         "pago": "#f3f4f6", "aviso": "#f3f4f6"}
ETIQUETA = {"guardar": "Guardar en USDC", "venta": "Venta · zona de techo", "compra": "Compra mensual",
            "recompra": "Recompra · zona de piso", "adelanto": "Préstamo · adelanto", "pago": "Préstamo · pago", "aviso": "Aviso"}


def _boton(texto: str, href: str, fondo: str, color: str = "#fff", borde: str = "") -> str:
    return (f"<a href='{href}' style='display:block;background:{fondo};color:{color};text-decoration:none;text-align:center;"
            f"padding:14px 10px;border-radius:8px;font-size:16px;font-weight:bold;{('border:1px solid ' + borde + ';') if borde else ''}'>{texto}</a>")


def botones_mail(a: Accion, buzon: str) -> str:
    """Botones que abren un mail ya armado hacia la app: al enviarlo, la acción queda confirmada."""
    def mailto(asunto: str, cuerpo: str) -> str:
        return f"mailto:{buzon}?subject={quote(asunto)}&body={quote(cuerpo)}"
    ok = mailto(f"[BTC] HECHO {a.id}", "Confirmo que lo hice tal cual.")
    otro = mailto(f"[BTC] HECHO {a.id}",
                  "Cambiá los números por lo que hiciste realmente y enviá:\n"
                  f"usd={a.usd:.2f}\nbtc={a.btc:.8f}\n")
    no = mailto(f"[BTC] NO {a.id}", "No lo hice.")
    return ("<div style='margin-top:18px'>" + _boton("Lo hice", ok, "#00745c")
            + "<table role='presentation' style='width:100%;border-collapse:separate;border-spacing:0;margin-top:10px'><tr>"
            + f"<td style='width:50%;padding-right:5px'>{_boton('Otro monto', otro, '#ffffff', '#191919', '#d1d5db')}</td>"
            + f"<td style='width:50%;padding-left:5px'>{_boton('No lo hice', no, '#ffffff', '#191919', '#d1d5db')}</td></tr></table>"
            + "<div style='font-size:13px;color:#666;margin-top:10px'>Cada botón abre un mail ya escrito hacia la app: solo tocá Enviar.</div></div>")


def email(titulo: str, acciones: list[Accion], ind: Indicadores, precio: float, estado: dict, cfg: dict,
          buzon: str | None = None) -> str:
    """Mail HTML con estilos en línea (compatible con Gmail)."""
    e = html.escape
    tarjetas = []
    conf = confirmador(estado, cfg)
    for a in acciones:
        c, f = COLOR.get(a.tipo, "#555555"), FONDO.get(a.tipo, "#f3f4f6")
        conds = "".join(
            f"<tr><td style='padding:9px 0;width:26px;border-top:1px solid #eef0f3;color:{'#00745c' if x.cumple else '#9ca3af'};"
            f"font-weight:bold;font-size:15px;vertical-align:top'>{'✓' if x.cumple else '○'}</td>"
            f"<td style='padding:9px 0;border-top:1px solid #eef0f3;font-size:14px;color:#191919'><b>{e(x.nombre)}</b><br>"
            f"<span style='color:#666'>{e(x.detalle)}</span></td></tr>" for x in a.condiciones)
        monto = ((f"<div style='font-size:17px;color:#191919;margin:4px 0 0'><b>{usd(a.usd)}</b>"
                  + (f" ≈ {btc(a.btc)}" if a.btc and a.tipo != "guardar" else "") + f" a {usd(precio)}</div>") if a.usd else "")
        tarjetas.append(
            "<div style='padding:24px 24px 8px'>"
            f"<span style='display:inline-block;font-size:12px;font-weight:bold;letter-spacing:.5px;text-transform:uppercase;"
            f"color:{c};background:{f};border-radius:6px;padding:4px 8px'>{e(ETIQUETA.get(a.tipo, a.tipo))}</span>"
            f"<div style='font-size:24px;line-height:1.25;font-weight:bold;color:#191919;margin:12px 0 0'>{e(a.titulo)}</div>{monto}"
            + (f"<div style='margin:18px 0 0;background:#f9fafb;border-radius:8px;padding:14px 16px;font-size:15px;line-height:1.55;"
               f"color:#191919'><b>Por qué:</b> {e(a.motivo)}</div>" if a.motivo else "")
            + (botones_mail(a, buzon) if a.id and buzon else "")
            + (f"<div style='margin:22px 0 6px;font-size:15px;font-weight:bold;color:#191919'>Las condiciones de hoy</div>"
               f"<table role='presentation' style='width:100%;border-collapse:collapse'>{conds}</table>" if conds else "")
            + (f"<div style='margin-top:12px;padding:10px 12px;border-radius:8px;font-size:13px;"
               f"background:{'#e8f7f1' if conf[1] else '#f3f4f6'};color:{'#00664f' if conf[1] else '#555'}'>"
               f"<b>Confirmador:</b> {e(conf[0])}</div>" if conf and a.tipo in ('compra', 'recompra') else "")
            + "</div>")
    if not tarjetas:
        tarjetas = ["<div style='padding:24px;font-size:15px;color:#444'>Sin operaciones esta vez.</div>"]
    a_, b_ = cfg["ventas"]["meses_desde_halving"]
    nuc = cfg["ventas"]["nucleo"] * estado["btc_maximo"]
    fila = lambda k, v: (f"<tr><td style='padding:6px 0;color:#666;font-size:14px;border-top:1px solid #eef0f3'>{k}</td>"
                         f"<td style='padding:6px 0;text-align:right;font-size:14px;color:#191919;border-top:1px solid #eef0f3'><b>{v}</b></td></tr>")
    datos = "".join([
        fila("BTC ahora", usd(precio)),
        fila(f"MVRV (dato del {ind.fecha_dato:%d/%m})", _n(ind.mvrv, 2)),
        fila("Vende con MVRV ≥", _n(ind.venta, 2)),
        fila("Recompra con MVRV &lt;", _n(ind.recompra, 2)),
        *([fila("Reserve Risk (confirmador)", ("confirma · " if conf[1] else "no confirma · ") + _n(estado["reserve_risk"]["valor"], 5))] if conf else []),
        fila("Meses desde el halving", f"{_n(ind.meses_halving, 1)} (ventana {a_}–{b_})"),
    ])
    cartera = "".join([
        fila("BTC", btc(estado["btc"])),
        fila("USDC", usd(estado["usdc"])),
        fila("Núcleo (no se vende)", btc(nuc)),
    ] + ([fila("Deuda de adelanto", usd(estado["deuda_adelanto_usd"]))] if estado["deuda_adelanto_usd"] > 0 else [])
      + ([fila("Pendientes de confirmar", str(len(estado.get("pendientes", {}))))] if estado.get("pendientes") else []))
    caja = lambda t, x: (f"<div style='padding:8px 24px 16px'>"
                         f"<div style='font-weight:bold;color:#191919;font-size:15px;margin-bottom:4px'>{t}</div>"
                         f"<table role='presentation' style='width:100%;border-collapse:collapse'>{x}</table></div>")
    tf = fase(ind, cfg, estado)
    fondo_f, tinta_f = (("#e8f7f1", "#00664f") if tf.startswith("Zona de piso") else ("#fff1e8", "#8a3a0c")
                        if tf.startswith(("Ventana", "Pausa")) else ("#fff7e6", "#7a4b00"))
    nombre_f, _, resto_f = tf.partition(":")
    return (
        "<div style='background:#f3f4f6;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;color:#191919'>"
        "<div style='max-width:560px;margin:0 auto;background:#ffffff;border-radius:12px;overflow:hidden;"
        "box-shadow:0 1px 3px rgba(0,0,0,0.05)'>"
        "<div style='background:#111827;color:#ffffff;padding:16px 24px'>"
        "<span style='display:inline-block;width:28px;height:28px;line-height:28px;border-radius:14px;background:#f7931a;"
        "color:#ffffff;text-align:center;font-weight:bold;font-size:17px;vertical-align:middle'>₿</span>"
        "<span style='font-size:13px;color:#f7931a;font-weight:bold;letter-spacing:1px;margin-left:10px;vertical-align:middle'>"
        "ESTRATEGIA BTC POR ZONAS</span>"
        f"<div style='font-size:15px;margin-top:8px;color:#d1d5db'>{e(titulo)}</div></div>"
        + "".join(tarjetas)
        + f"<div style='margin:8px 24px 16px;background:{fondo_f};border-radius:8px;padding:12px 14px;color:{tinta_f};font-size:14px'>"
          f"<b>{e(nombre_f)}</b>{':' + e(resto_f) if resto_f else ''}</div>"
        + caja("Mercado y umbrales", datos)
        + caja(f"Tu cartera <span style='font-weight:normal;color:#666;font-size:12px'>({_etiqueta_cartera(cfg)})</span>", cartera)
        + "<div style='border-top:1px solid #e5e7eb;padding:16px 24px;color:#666;font-size:12px;line-height:1.5'>"
        + ("Si no confirmás, te lo vuelvo a recordar cada día hasta que venza. " if _confirma(cfg)
           else "Si hiciste otra cosa, corregilo en Telegram con /ajustar. ")
        + "La app avisa; la decisión y la operación son tuyas. No es asesoramiento financiero.</div>"
        "</div></div>")
