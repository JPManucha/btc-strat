"""Decisiones sobre la deuda del préstamo (Nexo): cuándo cancelar, si conviene comprar BTC o pagar,
y cuándo y cuánto ampliar.

Todo se calcula contando solo el BTC como garantía (el caso conservador). Las fórmulas son las mismas
de la planilla "Matriz para cancelar préstamo Nexo" y las del panel (pestaña Préstamo), que las repite
en JavaScript para poder cambiar los supuestos en el navegador.

Supuestos de la parte apalancada (lo que pediste para comprar BTC):
- se compra con un spread `s` y se vende con el mismo spread al cancelar;
- el interés es simple por día (Nexo lo suma a diario, pero en meses la diferencia es de centavos).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

DIAS = [30, 45, 60, 90, 120, 180, 270, 365]
SUBAS = [-0.30, -0.20, -0.10, -0.05, 0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.75, 1.0]

DEFECTOS_MATRIZ = {"objetivo_usd": 200, "plazo_max_dias": 180, "ltv_bajar": 0.65, "spread": 0.005}
DEFECTOS_DECISION = {"ltv_tope_ampliar": 0.40, "ltv_maximo_nexo": 0.50, "ltv_pagar": 0.60, "ltv_comprar_max": 0.55,
                     "caida_reserva": 0.40}


def parametros(cfg: dict) -> tuple[dict, dict]:
    p = cfg.get("prestamo", {})
    return {**DEFECTOS_MATRIZ, **(p.get("matriz") or {})}, {**DEFECTOS_DECISION, **(p.get("decision") or {})}


def ltv(deuda_usd: float, btc: float, precio: float) -> float:
    return deuda_usd / (btc * precio) if btc > 0 and precio > 0 else float("inf")


def interes(usd: float, tasa: float, dias: float) -> float:
    return usd * tasa * dias / 365


@dataclass
class Escenario:
    """Una celda de la matriz: qué pasa si cancelás todo con BTC `suba` arriba del precio de entrada y `dias` de préstamo."""
    suba: float
    dias: int
    ganancia_usd: float   # contra no haber pedido la parte apalancada
    ltv: float            # antes de cancelar
    accion: str


def escenario(suba: float, dias: int, *, precio_entrada: float, btc_propio: float, deuda_previa: float,
              apalancado_usd: float, tasa: float, m: dict) -> Escenario:
    s = m["spread"]
    btc_comprado = apalancado_usd * (1 - s) / precio_entrada if precio_entrada else 0.0
    precio = precio_entrada * (1 + suba)
    gan = btc_comprado * precio * (1 - s) - apalancado_usd * (1 + tasa * dias / 365)
    l = ltv((deuda_previa + apalancado_usd) * (1 + tasa * dias / 365), btc_propio + btc_comprado, precio)
    return Escenario(suba, dias, gan, l, accion(gan, l, dias, m))


def accion(ganancia: float, ltv_: float, dias: int, m: dict) -> str:
    """El mismo orden que la planilla: primero el riesgo, después la ganancia, después el tiempo."""
    if ltv_ >= m["ltv_bajar"]:
        return "bajar"            # ⚠️ Bajar deuda
    if ganancia >= m["objetivo_usd"]:
        return "cancelar"         # ✅ Cancelar
    if dias >= m["plazo_max_dias"]:
        return "cerrar"           # ⏱ Cerrar por tiempo
    if ganancia < 0:
        return "esperar"
    return "mantener"


TEXTO_ACCION = {"bajar": "⚠️ Bajar deuda", "cancelar": "✅ Cancelar", "cerrar": "⏱ Cerrar por tiempo",
                "esperar": "Esperar", "mantener": "Mantener"}


def matriz(cfg: dict, btc_propio: float | None = None, precio_entrada: float | None = None,
           apalancado_usd: float | None = None) -> list[list[Escenario]]:
    p = cfg["prestamo"]
    m, _ = parametros(cfg)
    kw = dict(precio_entrada=precio_entrada or p["precio_entrada"],
              btc_propio=p["colateral_btc"] if btc_propio is None else btc_propio,
              deuda_previa=p["monto_usd"], tasa=p["tasa_anual"], m=m,
              apalancado_usd=p.get("apalancado_usd", 0) if apalancado_usd is None else apalancado_usd)
    return [[escenario(r, d, **kw) for d in DIAS] for r in SUBAS]


def ampliacion_maxima(garantia_usd: float, deuda_usd: float, ltv_objetivo: float, spread: float = 0.0) -> float:
    """Cuánto pedir para comprar BTC (que queda como garantía) y llegar justo a `ltv_objetivo`.

    (D + X) / (C + X·(1−s)) = t  →  X = (t·C − D) / (1 − t·(1−s))
    """
    x = (ltv_objetivo * garantia_usd - deuda_usd) / (1 - ltv_objetivo * (1 - spread))
    return max(0.0, x)


def zona(mvrv: float, venta: float, recompra: float, estado: dict) -> str:
    """'piso' (MVRV bajo el umbral de recompra), 'techo' (euforia o pausa de techo en curso) o 'neutral'."""
    if mvrv < recompra:
        return "piso"
    if mvrv >= venta or estado.get("ventas_ciclo_actual", 0) > 0:
        return "techo"
    return "neutral"


@dataclass
class Decision:
    zona: str
    deuda_usd: float
    garantia_btc: float
    ltv: float
    dias: int
    suba: float
    interes_usd: float
    hoy: Escenario | None            # dónde estás hoy en la matriz (si hay parte apalancada)
    comprar_o_pagar: str             # 'comprar' | 'pagar'
    motivo_cp: str
    ampliar_usd: float               # 0 si no conviene ampliar
    motivo_ampliar: str
    condiciones_ampliar: list[tuple[str, bool, str]] = field(default_factory=list)
    caida_aviso: float = 0.0         # cuánto puede caer BTC hasta el primer aviso de Nexo (71,4%)


def decidir(precio: float, mvrv: float, venta: float, recompra: float, cfg: dict, estado: dict,
            hoy: dt.date) -> Decision | None:
    p = cfg.get("prestamo", {})
    if not p.get("activo") or estado.get("prestamo_saldado"):
        return None
    m, d = parametros(cfg)
    z = zona(mvrv, venta, recompra, estado)
    dias = max(0, (hoy - dt.date.fromisoformat(p["fecha"])).days)
    deuda0 = p["monto_usd"] + p.get("apalancado_usd", 0)
    int_ = interes(deuda0, p["tasa_anual"], dias)
    deuda = deuda0 + int_
    btc = p["colateral_btc"]
    l = ltv(deuda, btc, precio)
    entrada = p.get("precio_entrada") or precio
    suba = precio / entrada - 1
    esc = None
    if p.get("apalancado_usd", 0) > 0:
        # la garantía de config ya incluye lo comprado con el préstamo: la matriz se arma sin duplicarlo
        comprado = p["apalancado_usd"] * (1 - m["spread"]) / entrada
        esc = escenario(suba, dias, precio_entrada=entrada, btc_propio=max(0.0, btc - comprado),
                        deuda_previa=p["monto_usd"], apalancado_usd=p["apalancado_usd"], tasa=p["tasa_anual"], m=m)

    # ¿comprar BTC o pagar? (para el aporte o cualquier plata extra)
    costo = p["tasa_anual"]
    if l >= d["ltv_pagar"]:
        cp, mcp = "pagar", f"LTV {l:.0%} ≥ {d['ltv_pagar']:.0%}: primero bajá el riesgo, aunque BTC esté barato."
    elif z == "techo":
        cp, mcp = "pagar", "Zona de techo: el retorno esperado de BTC es bajo y pagar rinde un {:.1%} anual seguro.".format(costo)
    elif z == "piso" and l < d["ltv_comprar_max"]:
        cp, mcp = "comprar", (f"Zona de piso y LTV {l:.0%} < {d['ltv_comprar_max']:.0%}: el retorno esperado de BTC "
                              f"le gana con margen al {costo:.1%} anual que te ahorrás pagando.")
    else:
        cp, mcp = "pagar", (f"Zona {z}: comprar solo le gana a pagar si BTC sube más de ~{costo + 2 * m['spread']:.0%} "
                            "en un año. Sin señal de piso, bajar la deuda es la opción segura.")

    # ¿ampliar?
    garantia = btc * precio
    tope = min(d["ltv_tope_ampliar"], d["ltv_maximo_nexo"])
    x = ampliacion_maxima(garantia, deuda, tope, m["spread"])
    # reserva: aportes del mes + USDC, contra lo que haría falta para volver al tope tras otra caída
    reserva = estado.get("usdc", 0.0) + cfg.get("aporte_mensual_usd", 0)
    c_post = garantia + x * (1 - m["spread"])
    falta = max(0.0, (deuda + x) - d["ltv_pagar"] * c_post * (1 - d["caida_reserva"]))
    conds = [
        ("Zona de piso o recompra", z == "piso", f"MVRV {mvrv:.2f} vs umbral de recompra {recompra:.2f}"),
        (f"LTV después de ampliar ≤ {tope:.0%}", x > 1, f"hoy {l:.0%}; con USD {x:,.0f} más quedarías en {tope:.0%}"
         if x > 1 else f"hoy {l:.0%}: ya estás en el tope o arriba"),
        (f"Reserva para otra caída de {d['caida_reserva']:.0%}", reserva >= falta,
         f"tenés ~USD {reserva:,.0f} (USDC + aporte); harían falta ~USD {falta:,.0f}"),
        ("Plata que no necesitás en 12–18 meses", True, "Esto lo confirmás vos."),
    ]
    if all(ok for _, ok, _ in conds[:3]):
        amp, mamp = x, f"Se cumplen las condiciones: podés pedir hasta USD {x:,.0f} y comprar BTC (LTV final {tope:.0%})."
    else:
        amp = 0.0
        no = [n for n, ok, _ in conds[:3] if not ok]
        mamp = "No ampliar todavía. Falta: " + "; ".join(no).lower() + "."
        if z == "techo":
            mamp = "No ampliar nunca en zona de techo: usá las ventas para cancelar."
    caida = 1 - l / 0.714 if l < 0.714 else 0.0
    return Decision(z, deuda, btc, l, dias, suba, int_, esc, cp, mcp, amp, mamp, conds, caida)
