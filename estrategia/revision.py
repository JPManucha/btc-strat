"""Alertas de revisión del modelo: situaciones en las que los supuestos de la estrategia pueden estar fallando.

No cambian ninguna regla. Avisan una sola vez por situación (y por ciclo) y traen un texto listo
para pegar en Claude con el contexto del momento.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from .reglas import Indicadores, epoca, fm, halvings, precio_referencia


def _meses(d: pd.Timestamp, m: float) -> pd.Timestamp:
    return d + pd.Timedelta(days=m * 30.44)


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
                       "la estrategia pierde contra el DCA: el techo pudo no haber sido el techo."))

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
                       "el ritmo de venta (3% semanal) siguen teniendo sentido."))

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
        f"Tengo una estrategia de BTC por zonas: DCA de USD {cfg['aporte_mensual_usd']:.0f}/mes, venta de "
        f"{cfg['ventas']['porcentaje_semanal']:.0%} semanal en la zona de techo (MVRV máx. 90 días ≥ umbral extrapolado, "
        f"meses {a}–{b} post-halving, precio ≥ 75% del máximo de 6 meses y debajo de su media de 20 días, núcleo "
        f"{cfg['ventas']['nucleo']:.0%}), pausa del aporte desde la primera venta hasta el piso, recompra de 1/3 de los "
        f"USDC por mes con MVRV bajo el umbral de recompra y red de seguridad de 1/6 por mes desde el mes "
        f"{cfg['recompra']['red_seguridad_meses']}.\n"
        f"Hoy {hoy:%d/%m/%Y}: BTC USD {precio:,.0f}, MVRV {ind.mvrv:.2f}, umbral de venta {ind.venta:.2f}, umbral de "
        f"recompra {ind.recompra:.2f}, {ind.meses_halving:.1f} meses desde el halving. Tengo {estado.get('btc', 0):.6f} BTC "
        f"y USD {estado.get('usdc', 0):,.0f} en USDC"
        + (f" (precio de referencia de venta USD {ref:,.0f})" if ref else "") + ".\n"
        f"La app me alertó: «{titulo}: {texto}»\n"
        "Sé crítico: ¿siguen siendo válidos los supuestos de la estrategia en esta situación? ¿Qué riesgos ves, qué "
        "ajustarías y cómo lo probarías con datos antes de cambiar algo?"
    )
