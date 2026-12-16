"""Reglas de la estrategia BTC por zonas.

Todas las decisiones de una fecha usan solo datos hasta el día anterior (sin mirar el futuro).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


def fm(x: float, d: int = 0) -> str:
    """Número con formato argentino (1.234,5)."""
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- umbrales por ciclo
def techo_extrapolado(techos: list[float]) -> float:
    if len(techos) == 1:
        return techos[0] * 0.8
    r = [techos[i + 1] / techos[i] for i in range(len(techos) - 1)][-2:]
    return techos[-1] * min(r)


def piso_extrapolado(pisos: list[float]) -> float:
    if len(pisos) == 1:
        return pisos[0]
    d = [pisos[i + 1] - pisos[i] for i in range(len(pisos) - 1)][-2:]
    return min(0.95, pisos[-1] + float(np.mean(d)))


def umbrales(techos: list[float], pisos: list[float], cfg: dict) -> tuple[float, float]:
    """Umbral de venta y de recompra para la época actual (versión híbrida)."""
    if not techos:  # sin ciclos previos conocidos
        return 2.0, cfg["recompra"]["umbral_minimo"]
    v, r = cfg["ventas"], cfg["recompra"]
    venta = max(v["umbral_minimo"], min(v.get("factor_ultimo_techo", 0.55) * techos[-1],
                                        v.get("factor_techo_extrapolado", 0.70) * techo_extrapolado(techos)))
    recompra = max(r["umbral_minimo"], min(r.get("factor_piso_extrapolado", 1.25) * piso_extrapolado(pisos),
                                           r.get("factor_sobre_venta", 0.75) * venta))
    return venta, recompra


# ---------------------------------------------------------------- calendario de halvings
def halvings(cfg: dict) -> list[pd.Timestamp]:
    return [pd.Timestamp(x) for x in cfg["halvings"]]


DIAS_MES = 30.437


def dias_al_proximo_halving(fecha: pd.Timestamp, cfg: dict) -> int:
    prox = [h for h in halvings(cfg) if h > fecha]
    return (prox[0] - fecha).days if prox else 0


def epoca(fecha: pd.Timestamp, cfg: dict) -> int:
    return max(i for i, h in enumerate(halvings(cfg)) if h <= fecha)


def meses_desde_halving(fecha: pd.Timestamp, cfg: dict) -> float:
    h = halvings(cfg)[epoca(fecha, cfg)]
    return (fecha - h).days / 30.44


def historia_mvrv(df: pd.DataFrame, fecha: pd.Timestamp, cfg: dict, estado: dict) -> tuple[list, list]:
    """Techos y pisos conocidos para decidir en la época de 'fecha'.

    Agrega (y guarda en el estado) las épocas cerradas desde 2024 en adelante.
    """
    h = halvings(cfg)
    e = epoca(fecha, cfg)
    techos = list(cfg["historia_mvrv"]["techos"])[:e]   # solo épocas anteriores a la actual
    pisos = list(cfg["historia_mvrv"]["pisos"])[:e]
    primera_nueva = len(cfg["historia_mvrv"]["techos"])  # índice de época que sigue a la historia cargada (2024 -> 3)
    for k in range(primera_nueva, e):
        clave = h[k].strftime("%Y")
        if clave not in estado["epocas_cerradas"]:
            tramo = df.loc[(df.index >= h[k]) & (df.index < h[k + 1]), "mvrv"]
            if tramo.empty:
                raise RuntimeError(f"Faltan datos para cerrar la época {clave}")
            estado["epocas_cerradas"][clave] = {"techo": round(float(tramo.max()), 3), "piso": round(float(tramo.min()), 3)}
        techos.append(estado["epocas_cerradas"][clave]["techo"])
        pisos.append(estado["epocas_cerradas"][clave]["piso"])
    return techos, pisos


# ---------------------------------------------------------------- indicadores
@dataclass
class Indicadores:
    fecha_dato: pd.Timestamp
    precio: float
    mvrv: float
    media20: float
    max180: float
    max90: float
    mvrv_max90: float
    media200d: float
    media200s: float
    mvrv_max365: float
    meses_halving: float
    venta: float = 0.0
    recompra: float = 0.0
    calendario_ok: bool = True    # con calendario.solo_en_fecha: el piso previo cayó en la fecha histórica


def indicadores(df: pd.DataFrame, fecha: pd.Timestamp, cfg: dict, estado: dict) -> Indicadores:
    """Indicadores con datos hasta el día anterior a 'fecha'."""
    hist = df.loc[df.index < fecha]
    if len(hist) < 30:
        raise RuntimeError("No hay suficientes datos históricos")
    y = hist.index[-1]
    p, m = hist["precio"], hist["mvrv"]
    v = cfg["ventas"]
    ind = Indicadores(
        fecha_dato=y,
        precio=float(p.iloc[-1]),
        mvrv=float(m.iloc[-1]),
        media20=float(p.iloc[-v["dias_media_giro"]:].mean()),
        max180=float(p.iloc[-180:].max()),
        max90=float(p.iloc[-90:].max()),
        mvrv_max90=float(m.iloc[-v["dias_euforia"]:].max()),
        media200d=float(p.iloc[-200:].mean()),
        media200s=float(p.iloc[-1400:].mean()),
        mvrv_max365=float(m.iloc[-365:].max()),
        meses_halving=meses_desde_halving(y, cfg),
    )
    techos, pisos = historia_mvrv(df, y, cfg, estado)
    ind.venta, ind.recompra = umbrales(techos, pisos, cfg)
    if (cfg["ventas"].get("calendario") or {}).get("solo_en_fecha"):
        from .ciclo import en_fecha
        ind.calendario_ok = en_fecha(df, fecha, cfg)
    return ind


# ---------------------------------------------------------------- decisiones
@dataclass
class Condicion:
    nombre: str
    cumple: bool
    detalle: str


@dataclass
class Accion:
    tipo: str            # compra | guardar | venta | recompra | adelanto | pago | aviso
    titulo: str
    usd: float = 0.0
    btc: float = 0.0
    motivo: str = ""
    condiciones: list[Condicion] = field(default_factory=list)
    urgente: bool = False
    id: str = ""         # id de la pendiente cuando hay que confirmarla


def condiciones_techo(ind: Indicadores, cfg: dict) -> list[Condicion]:
    v = cfg["ventas"]
    a, b = v["meses_desde_halving"]
    return [
        Condicion("Ventana del halving", a <= ind.meses_halving <= b,
                  f"{fm(ind.meses_halving, 1)} meses desde el halving (ventana {a}–{b})"),
        Condicion("Euforia reciente", ind.mvrv_max90 >= ind.venta and ind.mvrv >= v.get("mvrv_actual_sobre_umbral", 0) * ind.venta,
                  f"MVRV máximo de 90 días {fm(ind.mvrv_max90, 2)} (umbral {fm(ind.venta, 2)})"
                  + (f"; hoy {fm(ind.mvrv, 2)} (mínimo {fm(v['mvrv_actual_sobre_umbral'] * ind.venta, 2)})"
                     if v.get("mvrv_actual_sobre_umbral") else "")),
        Condicion("Cerca del máximo", ind.precio >= v["cerca_del_maximo"] * ind.max180,
                  f"precio de ayer {fm(ind.precio)} vs {v['cerca_del_maximo']:.0%} del máximo de 6 meses ({fm(ind.max180)})"),
        Condicion("Giro de tendencia", ind.precio < ind.media20,
                  f"precio de ayer {fm(ind.precio)} vs media de 20 días {fm(ind.media20)}"),
    ]


def escala_venta(cfg: dict) -> dict:
    v = cfg["ventas"]
    return {"modo": v.get("escala", "fija"), "base": v["porcentaje_semanal"], "ini": v.get("escala_inicio", 0.01),
            "paso": v.get("escala_paso", 0.01), "tope": v.get("escala_tope", 0.06), "calendario": v.get("calendario")}


def texto_venta(cfg: dict) -> str:
    """Cómo se vende, en palabras (panel, simulador y prompt para la IA)."""
    e = escala_venta(cfg)
    if e["modo"] == "creciente":
        t = (f"vende de forma creciente: {e['ini']:.0%} la primera semana y {e['paso']:.0%} más por cada venta "
             f"del ciclo, hasta {e['tope']:.0%} por semana")
    else:
        t = f"vende de a {e['base']:.0%} por semana"
    c = e.get("calendario")
    if c:
        t += (f"; entre los días {c['desde']} y {c['hasta']} después del halving, al {c.get('multiplicador', 2):g}× "
              f"(hasta {c.get('tope', 0.12):.0%} por semana)")
    return t


def escala_recompra(cfg: dict) -> dict:
    r = cfg["recompra"]
    return {"modo": r.get("modo", "tercios"), "base": r["fraccion_mensual"], "red": r["fraccion_red"],
            "mes_red": r["red_seguridad_meses"], "tope": bool(r.get("red_con_tope")),
            "k": r.get("proteccion_sobre_referencia", 1.25), "escalones": r.get("escalones", [0.9, 0.8])}


def texto_recompra(cfg: dict) -> str:
    """Cómo se recompra, en palabras (panel, simulador y texto para la IA)."""
    e = escala_recompra(cfg)
    if e["modo"] == "escalonada":
        t = ("recompra escalonada con el MVRV bajo el umbral: 1/6 de los USDC por mes cerca del umbral, 1/3 si está 10% "
             "abajo y 1/2 si está 20% abajo")
    elif e["modo"] == "giro":
        t = "recompra 1/3 de los USDC por mes con el MVRV bajo el umbral, recién cuando el precio gira hacia arriba"
    else:
        t = "recompra 1/3 de los USDC por mes con el MVRV bajo el umbral"
    return t + (f"; red de seguridad de 1/6 por mes desde el mes {e['mes_red']}"
                + (" (con tope: no más caro que tu precio de venta)" if e["tope"] else ""))


def porcentaje_venta(ind: Indicadores, cfg: dict, estado: dict | None = None) -> float:
    """Porcentaje semanal a vender según ventas.escala:
    - fija: siempre porcentaje_semanal.
    - por_euforia: 1/3 del porcentaje bajo el umbral, completo hasta 25% arriba, doble más arriba.
    - creciente: empieza en escala_inicio (1%) y suma escala_paso (1%) por cada venta previa del ciclo, hasta escala_tope (6%).
    - temporal: según el mes del ciclo (los techos fueron cerca del mes 17–18): 1% hasta el mes 14, 3% hasta el 17, 5% después.
    - cercania: según qué tan cerca del máximo de 6 meses está el precio: 1% debajo del 85%, 3% hasta el 95%, 6% arriba.
    - euforia_fuerte: según el MVRV sobre el umbral: 2% hasta 10% arriba, 4% hasta 30%, 8% más arriba.
    """
    v = cfg["ventas"]
    base = v["porcentaje_semanal"]
    modo = v.get("escala", "fija")
    r = ind.mvrv / ind.venta if ind.venta else 1.0
    if modo == "por_euforia":
        return base / 3 if r < 1 else base if r < 1.25 else base * 2
    if modo == "euforia_fuerte":
        return 0.02 if r < 1.1 else 0.04 if r < 1.3 else 0.08
    if modo == "creciente":
        n = (estado or {}).get("ventas_ciclo_actual", 0)
        return min(v.get("escala_tope", 0.06), v.get("escala_inicio", 0.01) + v.get("escala_paso", 0.01) * n)
    if modo == "temporal":
        m = ind.meses_halving
        return 0.01 if m < 14 else 0.03 if m < 17 else 0.05
    if modo == "cercania":
        c = ind.precio / ind.max180 if ind.max180 else 0
        return 0.01 if c < 0.85 else 0.03 if c < 0.95 else 0.06
    return base


def evaluar_semana(ind: Indicadores, precio_ejec: float, cfg: dict, estado: dict) -> list[Accion]:
    acciones: list[Accion] = []
    cond = condiciones_techo(ind, cfg)
    if all(c.cumple for c in cond):
        piso_nucleo = cfg["ventas"]["nucleo"] * estado["btc_maximo"]
        pct = porcentaje_venta(ind, cfg, estado)
        por_que = ""
        if cfg["ventas"].get("escala") == "creciente":
            n = estado.get("ventas_ciclo_actual", 0) + 1
            por_que = f" Venta n.º {n} del ciclo: la regla creciente vende {pct:.0%} esta semana."
        cal = cfg["ventas"].get("calendario")
        dia = round(ind.meses_halving * DIAS_MES)
        if cal and ind.calendario_ok and cal["desde"] <= dia <= cal["hasta"]:
            base_pct = pct
            pct = min(cal.get("tope", 0.12), pct * cal.get("multiplicador", 2))   # cerca del día +500: más fuerte
            por_que += (f" Calendario: día {dia} del halving (ventana {cal['desde']}–{cal['hasta']}), se vende al "
                        f"{cal.get('multiplicador', 2):g}×: {base_pct:.0%} → {pct:.0%}.")
        btc = min(pct * estado["btc"], max(0.0, estado["btc"] - piso_nucleo))
        if btc > 0:
            if btc < pct * estado["btc"] - 1e-12:
                por_que += " Se vende menos porque se llega al núcleo que nunca se vende."
            acciones.append(Accion("venta", f"Vender {pct:.0%} de tus BTC", usd=btc * precio_ejec, btc=btc,
                                   motivo="Zona de techo: euforia reciente, cerca del máximo y la suba se está dando vuelta."
                                          + por_que,
                                   condiciones=cond, urgente=True))
        elif estado["btc"] <= 0:
            acciones.append(Accion("aviso", "Zona de techo, pero no tenés BTC registrados",
                                   motivo="Cargá tu tenencia con /ajustar btc o confirmá tus compras para que pueda calcular la venta.",
                                   condiciones=cond))
        else:
            acciones.append(Accion("aviso", "Zona de techo, pero estás en el núcleo",
                                   motivo="Ya vendiste hasta el 50% del máximo de BTC: no se vende más.", condiciones=cond))
    elif all(c.cumple for c in cond[:3]):
        acciones.append(Accion("aviso", "Zona de euforia: todavía no vender",
                               motivo="Se cumplen ventana, euforia y cercanía al máximo, pero el precio sigue arriba de su media de 20 días. "
                                      "Se vende recién cuando la suba empiece a darse vuelta.", condiciones=cond))
    # opción de adelantos en correcciones alcistas
    oa = cfg["opcion_adelantos"]
    if oa["activa"] and estado["deuda_adelanto_usd"] <= 0 and not all(c.cumple for c in cond[:3]):
        bajista = (ind.mvrv_max365 >= ind.venta and ind.precio < ind.media200d) or ind.mvrv < 1.2
        caida = 1 - ind.precio / ind.max90
        c2 = [Condicion("Mercado alcista", ind.precio > ind.media200s, f"precio {fm(ind.precio)} vs media de 200 semanas {fm(ind.media200s)}"),
              Condicion("Sin señal bajista", not bajista, f"MVRV {fm(ind.mvrv, 2)}; MVRV máximo del año {fm(ind.mvrv_max365, 2)}"),
              Condicion("Corrección", caida >= oa["caida_minima"], f"caída de {caida:.0%} desde el máximo de 90 días")]
        if all(c.cumple for c in c2):
            usd = oa["aportes"] * cfg["aporte_mensual_usd"]
            acciones.append(Accion("adelanto", f"Opcional: adelantar {oa['aportes']} aportes", usd=usd, btc=usd / precio_ejec,
                                   motivo=f"Corrección en mercado alcista. Préstamo corto de USD {fm(usd)} (LTV ≤ {oa['ltv_maximo']:.0%}), "
                                          "que se devuelve con los próximos aportes.", condiciones=c2))
    return acciones


def pausa_aporte(ind: Indicadores, cfg: dict, estado: dict) -> bool:
    """Pausa de techo: desde la primera venta del ciclo hasta la zona de recompra (o el mes de la red de seguridad).

    Mientras dura, el aporte mensual se guarda en USDC y se recompra en el piso junto con lo vendido.
    """
    if not cfg.get("pausa_aporte", {}).get("activa"):
        return False
    st = estado.setdefault("pausa", {})
    if st.get("epoca") != estado.get("epoca_actual"):
        st.clear()
        st["epoca"] = estado.get("epoca_actual")
    if st.get("fin") or estado.get("ventas_ciclo_actual", 0) <= 0:
        return False
    if ind.mvrv < ind.recompra or ind.meses_halving >= cfg["recompra"]["red_seguridad_meses"]:
        st["fin"] = True
        return False
    st.setdefault("desde", ind.fecha_dato.strftime("%Y-%m-%d"))
    return True


def en_pausa(estado: dict) -> bool:
    """Si la pausa de techo está corriendo (sin reevaluar)."""
    st = estado.get("pausa") or {}
    return (st.get("epoca") == estado.get("epoca_actual") and "desde" in st and not st.get("fin")
            and estado.get("ventas_ciclo_actual", 0) > 0)


def precio_referencia(estado: dict) -> float | None:
    """Precio al que 'salieron' los USDC: ventas al precio de venta y aportes guardados al precio de ese mes.
    Recomprar por debajo de este precio devuelve más BTC de los que se entregaron."""
    ref = estado.get("usdc_ref_btc", 0.0)
    return estado["usdc"] / ref if ref > 1e-9 and estado["usdc"] > 1 else None


def fraccion_recompra(ind: Indicadores, r: dict) -> tuple[float, str, str]:
    """Qué parte de los USDC recomprar este mes en zona de piso, según recompra.modo:
    - tercios: 1/3 por mes desde que el MVRV cruza el umbral.
    - escalonada: más cuanto más profundo: 1/6 cerca del umbral, 1/3 si el MVRV está 10% abajo, 1/2 si está 20% abajo.
    - giro: 1/3 recién cuando el precio vuelve sobre su media de 20 días (o si el MVRV está 15% bajo el umbral).
    """
    modo = r.get("modo", "tercios")
    base = r["fraccion_mensual"]
    d = ind.mvrv / ind.recompra if ind.recompra else 1.0
    if modo == "escalonada":
        c1, c2 = r.get("escalones", [0.9, 0.8])
        f = 0.5 if d < c2 else base if d < c1 else base / 2
        return f, f"Recomprar {'la mitad' if f >= 0.5 else 'un tercio' if f >= base else 'un sexto'} de los USDC", \
            f" Escalonada: cuanto más abajo del umbral, más se recompra (MVRV al {d:.0%} del umbral)."
    if modo == "giro":
        if ind.precio > ind.media20 or d < 0.85:
            return base, "Recomprar un tercio de los USDC", (" El precio ya giró sobre su media de 20 días." if ind.precio > ind.media20
                                                             else " El MVRV está muy por debajo del umbral.")
        return 0.0, "", (f"MVRV {fm(ind.mvrv, 2)} bajo el umbral, pero el precio sigue cayendo (debajo de su media de 20 días "
                         f"USD {fm(ind.media20)}): se espera el giro para no comprar en plena caída.")
    return base, "Recomprar un tercio de los USDC", ""


def evaluar_mes(ind: Indicadores, precio_ejec: float, cfg: dict, estado: dict) -> list[Accion]:
    acciones: list[Accion] = []
    ap = cfg["aporte_mensual_usd"]
    pago = min(estado["deuda_adelanto_usd"], ap) if estado["deuda_adelanto_usd"] > 0 else 0.0
    if pago:
        acciones.append(Accion("pago", "Pagar el adelanto", usd=pago, motivo="Este mes el aporte devuelve el préstamo del adelanto."))
    if ap - pago > 0 and pausa_aporte(ind, cfg, estado):
        acciones.append(Accion("guardar", "Guardar el aporte en USDC", usd=ap - pago, btc=(ap - pago) / precio_ejec,
                               motivo=f"Pausa de techo: ya vendiste en este ciclo, así que estamos en la zona cara. "
                                      f"El aporte se guarda hasta que el MVRV ({fm(ind.mvrv, 2)}) baje de "
                                      f"{fm(ind.recompra, 2)} o hasta el mes {cfg['recompra']['red_seguridad_meses']} del ciclo; "
                                      "ahí se recompra todo junto, en la zona barata."))
    elif ap - pago > 0:
        acciones.append(Accion("compra", "Compra mensual de BTC", usd=ap - pago, btc=(ap - pago) / precio_ejec,
                               motivo="Todo el aporte va a BTC, siempre."))
    r = cfg["recompra"]
    if estado["usdc"] > 1:
        if ind.mvrv < ind.recompra:
            f, titulo, motivo = fraccion_recompra(ind, r)
            if f > 0:
                usd = estado["usdc"] * f
                acciones.append(Accion("recompra", titulo, usd=usd, btc=usd / precio_ejec, urgente=True,
                                       motivo=f"Zona de piso: MVRV {fm(ind.mvrv, 2)} debajo del umbral de recompra "
                                              f"{fm(ind.recompra, 2)}." + motivo))
            else:
                acciones.append(Accion("aviso", "Zona de piso: se espera el giro para recomprar", motivo=motivo))
        elif (r.get("calendario") and estado.get("usdc", 0) > 1
              and 0 < dias_al_proximo_halving(ind.fecha_dato, cfg) <= r["calendario"]["dias_antes"]):
            f = r["calendario"]["fraccion"]
            usd = estado["usdc"] * f
            acciones.append(Accion("recompra", f"Recomprar {f:.0%} de los USDC (calendario del halving)", usd=usd,
                                   btc=usd / precio_ejec,
                                   motivo=f"Faltan {dias_al_proximo_halving(ind.fecha_dato, cfg)} días para el próximo halving: "
                                          "históricamente el piso cayó entre 510 y 540 días antes."))
        elif ind.meses_halving >= r["red_seguridad_meses"]:
            ref = precio_referencia(estado) if r.get("red_con_tope", True) else None
            k = r.get("proteccion_sobre_referencia", 1.25)
            if ref is None or precio_ejec <= ref:
                usd = estado["usdc"] * r["fraccion_red"]
                acciones.append(Accion("recompra", "Recomprar un sexto de los USDC (red de seguridad)", usd=usd, btc=usd / precio_ejec,
                                       motivo=f"Pasaron {ind.meses_halving:.0f} meses del halving sin llegar al piso esperado: "
                                              "se recompra de a poco para no quedar afuera del próximo ciclo"
                                              + (f" (precio debajo de tu referencia de venta, USD {fm(ref)})." if ref else ".")))
            elif ind.media20 > ref * k:
                usd = estado["usdc"] * r["fraccion_mensual"]
                acciones.append(Accion("recompra", "Recompra de protección (1/3 de los USDC)", usd=usd, btc=usd / precio_ejec, urgente=True,
                                       motivo=f"El precio (media de 20 días USD {fm(ind.media20)}) ya supera en más de {k - 1:.0%} "
                                              f"tu precio de referencia de venta (USD {fm(ref)}): el techo no fue el techo. "
                                              "Se recompra para cortar la pérdida antes de que crezca."))
            else:
                acciones.append(Accion("aviso", "Red de seguridad en espera",
                                       motivo=f"Recomprar hoy (USD {fm(precio_ejec)}) sería más caro que tu precio de referencia "
                                              f"de venta (USD {fm(ref)}): devolvería menos BTC de los que vendiste. Se espera a que "
                                              f"baje de USD {fm(ref)}, o a que supere USD {fm(ref * k)} (protección)."))
    return acciones


def evaluar_prestamo(precio: float, cfg: dict, hoy: dt.date, estado: dict) -> list[Accion]:
    p = cfg["prestamo"]
    if not p.get("activo") or estado.get("prestamo_saldado"):
        return []
    acc = []
    ltv = (p["monto_usd"] + p.get("apalancado_usd", 0)) / (p["colateral_btc"] * precio)
    dias = (hoy - dt.date.fromisoformat(p["fecha"])).days
    if ltv >= p["ltv_alerta"]:
        acc.append(Accion("aviso", "Préstamo: LTV alto", urgente=True,
                          motivo=f"LTV estimado {ltv:.0%} con BTC a {fm(precio)}. Pasá BTC al Credit Line o devolvé una parte."))
    elif precio < p["precio_alerta_devolver"]:
        acc.append(Accion("aviso", "Préstamo: aplicar tu regla de salida", urgente=True,
                          motivo=f"BTC ({fm(precio)}) está debajo de {fm(p['precio_alerta_devolver'])} (−15% desde la entrada): "
                                 f"devolvé el préstamo con el sueldo. LTV estimado {ltv:.0%}."))
    if dias == p["ventana_sin_recargo_dias"]:
        acc.append(Accion("aviso", "Préstamo: ya podés devolver sin recargo",
                          motivo=f"Pasaron {dias} días desde el último retiro. Devolvé en USDC para evitar la comisión de 0,26%."))
    return acc


def anotar(estado: dict, fecha, tipo: str, usd: float, btc: float, origen: str, ident: str = "",
           precio: float | None = None) -> None:
    """Agrega un paso ejecutado al historial (lo usa el panel)."""
    estado.setdefault("historial", []).append({
        "fecha": str(fecha), "tipo": tipo, "usd": round(float(usd), 2), "btc": round(float(btc), 8),
        "precio": round(precio if precio else (usd / btc if btc else 0)), "origen": origen, "id": ident,
        "btc_total": round(estado["btc"], 8), "usdc_total": round(estado["usdc"], 2)})


def aplicar(acciones: list[Accion], estado: dict, aporte: float, fecha=None, origen: str = "auto") -> None:
    """Registra en el estado las acciones como ejecutadas. Con `fecha`, las anota en el historial."""
    for a in acciones:
        if a.tipo == "compra":
            estado["btc"] += a.btc
            estado["aportado_usd"] += a.usd
        elif a.tipo == "pago":
            estado["deuda_adelanto_usd"] = max(0.0, estado["deuda_adelanto_usd"] - a.usd)
            estado["aportado_usd"] += a.usd
        elif a.tipo == "venta":
            estado["btc"] -= a.btc
            estado["usdc"] += a.usd
            estado["usdc_ref_btc"] = estado.get("usdc_ref_btc", 0.0) + a.btc   # BTC que se entregaron por estos USDC
            estado["ventas_ciclo_actual"] = estado.get("ventas_ciclo_actual", 0) + 1
        elif a.tipo == "recompra":
            if estado["usdc"] > 0:   # la referencia baja en la misma proporción que los USDC usados
                estado["usdc_ref_btc"] = estado.get("usdc_ref_btc", 0.0) * max(0.0, 1 - a.usd / estado["usdc"])
            estado["btc"] += a.btc
            estado["usdc"] -= a.usd
        elif a.tipo == "adelanto":
            estado["btc"] += a.btc
            estado["deuda_adelanto_usd"] += a.usd
        elif a.tipo == "guardar":
            estado["usdc"] += a.usd
            estado["usdc_ref_btc"] = estado.get("usdc_ref_btc", 0.0) + a.btc     # BTC que no se compraron ese mes
            estado["aportado_usd"] += a.usd
            if fecha is not None:  # en el historial va sin BTC, pero con el precio de ese día
                anotar(estado, fecha, a.tipo, a.usd, 0, origen, a.id, a.usd / a.btc if a.btc else 0)
            continue
        else:
            continue
        if fecha is not None:
            anotar(estado, fecha, a.tipo, a.usd, a.btc, origen, a.id)
    estado["btc_maximo"] = max(estado["btc_maximo"], estado["btc"])


def condiciones_compra(ind: Indicadores, cfg: dict, estado: dict) -> list[Condicion]:
    """Qué decide las compras: el aporte mensual y la recompra con los USDC (piso o red de seguridad)."""
    r = cfg["recompra"]
    usdc = estado.get("usdc", 0.0)
    pausa = en_pausa(estado)
    return [
        Condicion("Compra mensual", not pausa,
                  ("en pausa de techo: el aporte se guarda en USDC hasta la zona de recompra" if pausa else
                   f"USD {fm(cfg['aporte_mensual_usd'])} el día {cfg.get('dia_de_aporte', 5)} de cada mes")),
        Condicion("Zona de piso", ind.mvrv < ind.recompra,
                  f"MVRV {fm(ind.mvrv, 2)} (recompra debajo de {fm(ind.recompra, 2)})"),
        Condicion("USDC para recomprar", usdc > 1,
                  f"USD {fm(usdc)} en USDC" if usdc > 1 else "no tenés USDC guardados"),
        Condicion("Red de seguridad", ind.meses_halving >= r["red_seguridad_meses"],
                  f"{fm(ind.meses_halving, 1)} meses desde el halving (red desde el mes {r['red_seguridad_meses']})"
                  + (f"; con tope: no recompra sobre USD {fm(precio_referencia(estado))}"
                     if r.get("red_con_tope") and precio_referencia(estado) else
                     "; con tope activado" if r.get("red_con_tope") else "")),
    ]
