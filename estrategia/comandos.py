"""Comandos que podés mandarle al bot de Telegram para registrar operaciones o corregir el estado."""
from __future__ import annotations

import datetime as dt

from . import ajustes, pendientes, revision
from .reglas import anotar

AYUDA = (
    "<b>Comandos</b>\n"
    "/estado — tu cartera y los umbrales\n"
    "/pendientes — lo que falta confirmar\n"
    "/hecho V250310 — confirmar una acción tal cual se recomendó\n"
    "/hecho V250310 1450 0.018 — confirmarla con otro monto (USD, BTC)\n"
    "/no V250310 — no la hiciste: deja de recordarla\n"
    "/calendario si · /calendario no — prender o apagar las ventas al doble cerca del día 500 del halving\n"
    "/tope si · /tope no — prender o apagar el tope de la red de seguridad (/tope para ver cómo está)\n"
    "/revisado superciclo-2024 — ya revisaste una alerta del modelo: deja de recordarla\n"
    "/panel — te mando el panel (resumen, gráficos y simulador)\n"
    "/compra 0.0123 1000 — registrar una compra (BTC, USD)\n"
    "/venta 0.02 2500 — registrar una venta\n"
    "/recompra 0.05 3000 — registrar una recompra con USDC\n"
    "/ajustar btc 0.85 — corregir un valor (btc, usdc, maximo, deuda)\n"
    "/prestamo saldado — dejar de vigilar el préstamo\n"
    "También podés confirmar con los botones del mensaje o del mail."
)

CAMPOS = {"btc": "btc", "usdc": "usdc", "maximo": "btc_maximo", "deuda": "deuda_adelanto_usd"}


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def procesar(texto: str, estado: dict, aporte: float = 0.0, cfg: dict | None = None) -> str:
    """Aplica un comando al estado y devuelve la respuesta para el usuario."""
    p = texto.split()
    if not p:
        return ""
    cmd = p[0].lower().split("@")[0]
    try:
        if cmd in ("/start", "/ayuda", "/help"):
            return AYUDA
        if cmd == "/estado":
            return "__ESTADO__"
        if cmd == "/panel":
            return "__PANEL__"
        if cmd == "/pendientes":
            pend = estado.get("pendientes", {})
            revs = estado.get("revisiones_pendientes", {})
            if not pend and not revs:
                return "No tenés nada pendiente de confirmar."
            partes = []
            if pend:
                partes.append("<b>Pendientes</b>\n" + "\n".join(
                    f"<code>{i}</code> {p['titulo']} — USD {p['usd']:,.0f} (vence {p['vence'][8:]}/{p['vence'][5:7]})"
                    for i, p in pend.items()))
            if revs:
                partes.append("<b>Revisiones del modelo sin marcar</b>\n" + "\n".join(
                    f"<code>/revisado {k}</code> — {revision.html_esc(r['titulo'])} (desde {r['desde'][8:]}/{r['desde'][5:7]})"
                    for k, r in revs.items()))
            return "\n\n".join(partes)
        if cmd == "/tope":
            op = p[1].lower() if len(p) > 1 else None
            if op not in (None, "si", "sí", "no"):
                raise ValueError
            return ajustes.cambiar_tope(estado, None if op is None else op != "no", cfg or {})
        if cmd == "/calendario":
            op = p[1].lower() if len(p) > 1 else None
            if op not in (None, "si", "sí", "no"):
                raise ValueError
            return ajustes.cambiar_calendario(estado, None if op is None else op != "no", cfg or {})
        if cmd == "/revisado":
            return revision.marcar_revisada(estado, p[1] if len(p) > 1 else None)
        if cmd == "/hecho":
            u = _num(p[2]) if len(p) > 2 else None
            b = _num(p[3]) if len(p) > 3 else None
            return pendientes.confirmar(p[1], estado, aporte, u, b, "telegram")
        if cmd == "/no":
            return pendientes.descartar(p[1], estado)
        if cmd in ("/compra", "/venta", "/recompra"):
            b, u = _num(p[1]), _num(p[2])
            if cmd == "/compra":
                estado["btc"] += b
                estado["aportado_usd"] += u
            elif cmd == "/venta":
                estado["btc"] -= b
                estado["usdc"] += u
            else:
                estado["btc"] += b
                estado["usdc"] = max(0.0, estado["usdc"] - u)
            estado["btc_maximo"] = max(estado["btc_maximo"], estado["btc"])
            anotar(estado, dt.date.today(), cmd[1:], u, b, "manual")
            return f"Registrado {cmd[1:]}: {b} BTC por USD {u:,.0f}. Ahora tenés {estado['btc']:.6f} BTC y USD {estado['usdc']:,.0f} en USDC."
        if cmd == "/ajustar":
            campo = CAMPOS[p[1].lower()]
            viejo = estado.get(campo, 0.0)
            estado[campo] = _num(p[2])
            if campo == "usdc":   # la referencia de precio de los USDC se escala con el ajuste
                estado["usdc_ref_btc"] = estado.get("usdc_ref_btc", 0.0) * (estado["usdc"] / viejo if viejo > 0 else 0.0)
            anotar(estado, dt.date.today(), "ajuste", 0, 0, f"{p[1].lower()} = {p[2]}")
            if campo == "btc":
                estado["btc_maximo"] = max(estado["btc_maximo"], estado["btc"])
            return f"Ajustado {p[1]} = {estado[campo]}"
        if cmd == "/prestamo" and len(p) > 1 and p[1].lower() == "saldado":
            estado["prestamo_saldado"] = True
            return "Listo: dejo de vigilar el préstamo."
    except (IndexError, KeyError, ValueError):
        return "No entendí el comando.\n\n" + AYUDA
    return "Comando desconocido.\n\n" + AYUDA
