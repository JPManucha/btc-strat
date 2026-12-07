"""Corre la app real (estrategia.main.revisar) sobre caminos de precio simulados y sobre la historia."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from estrategia import datos
import estrategia.main as M

RAIZ = Path(__file__).resolve().parents[1]
INICIO = pd.Timestamp("2026-12-07")
FIN = pd.Timestamp("2034-12-07")
CORTE = pd.Timestamp("2032-12-06")


def historia() -> pd.DataFrame:
    """Historia real (Coin Metrics) + semanas de 2026 hasta el inicio de las simulaciones."""
    df = datos.leer_csv(str(RAIZ / "tests" / "btc_2015_2026.csv"))
    s = json.loads((RAIZ / "estres" / "datos_2026.json").read_text())
    h = pd.DataFrame({"precio": s["hist"]["p"], "mvrv": s["hist"]["m"]}, index=pd.to_datetime(s["hist"]["d"]))
    d = pd.concat([df, h[h.index > df.index[-1]]]).sort_index()
    d = d[~d.index.duplicated()].resample("D").mean().interpolate()
    return d[d.index < INICIO]


def camino(puntos: list, hist: pd.DataFrame, ruido: float = 0.0, semilla: int = 0) -> pd.DataFrame:
    """Precio diario siguiendo los puntos + desvíos realistas (shocks diarios que se disipan en ~1 mes).
    El MVRV sale del mismo modelo de precio realizado usado en las proyecciones (calibrado con la historia)."""
    dias = pd.date_range(INICIO, FIN, freq="D")
    m = np.array([(x - INICIO).days / 30.44 for x in dias])
    xs, ys, ult = [], [], -1
    for x, y in sorted(puntos):
        if x > ult:
            xs.append(x); ys.append(y); ult = x
    lp = np.interp(m, xs, np.log(ys))
    if ruido:
        rng = np.random.default_rng(semilla)
        z = np.zeros(len(dias))
        for i in range(1, len(dias)):
            z[i] = 0.977 * z[i - 1] + rng.normal(0, ruido)
        lp = lp + z
    p = np.exp(lp)
    R = float(hist["precio"].iloc[-1] / hist["mvrv"].iloc[-1])
    mv = []
    for x in p:
        R += ((0.002 * (x / R) ** 2) if x > R else 0.04) / 7 * (x - R)
        mv.append(x / R)
    return pd.DataFrame({"precio": p, "mvrv": mv}, index=dias)


def _estado0() -> dict:
    return {"btc": 0.0, "usdc": 0.0, "btc_maximo": 0.0, "deuda_adelanto_usd": 0.0, "aportado_usd": 0.0,
            "epocas_cerradas": {}, "ventas_ciclo_actual": 0}


def _cfg(cfg: dict) -> dict:
    c = json.loads(json.dumps(cfg))
    c["prestamo"]["activo"] = False
    c["confirmacion"]["activa"] = False          # en la simulación todo se ejecuta tal cual se recomienda
    c["notificaciones"]["resumen_semanal"] = False
    return c


def simular(df: pd.DataFrame, cfg: dict, desde: pd.Timestamp, hasta: pd.Timestamp, corte=None) -> dict:
    """Recorre los días de revisión (lunes y día 5) y devuelve métricas contra el DCA puro."""
    c = _cfg(cfg)
    e = _estado0()
    dca, snap, red, precios = 0.0, None, [], df["precio"]
    for d in pd.date_range(desde, hasta, freq="D"):
        if corte is not None and d == corte:
            pp = float(precios[precios.index <= d].iloc[-1])
            snap = (e["btc"] + e["usdc"] / pp) / dca - 1 if dca else None
        if d.weekday() != 0 and d.day != 5:
            continue
        sub = df[df.index < d]
        p = float(sub["precio"].iloc[-1])
        for _, acc in M.revisar(d.date(), sub, p, e, c):
            red += [(a.usd, p) for a in acc if a.tipo == "recompra" and "red de seguridad" in a.titulo]
        if d.day == 5:
            dca += c["aporte_mensual_usd"] / p
    p = float(precios[precios.index <= hasta].iloc[-1])
    h = e.get("historial", [])
    ven = [x for x in h if x["tipo"] == "venta"]
    pv = sum(x["usd"] for x in ven) / sum(x["btc"] for x in ven) if ven else None
    pr = sum(u for u, _ in red) / sum(u / q for u, q in red) if red else None
    eq = e["btc"] + e["usdc"] / p
    return {"btc_eq": round(eq, 4), "dca": round(dca, 4), "vs": round(eq / dca - 1, 4), "vs_2032": None if snap is None else round(snap, 4),
            "ventas": len(ven), "p_venta": round(pv) if pv else None, "p_red": round(pr) if pr else None,
            "red_mas_cara": bool(pv and pr and pr > pv), "usdc_final": round(e["usdc"])}


def correr_escenario(args) -> dict:
    nombre, desc, puntos, ruido, semilla, cfg = args
    hist = historia()
    df = pd.concat([hist, camino(puntos, hist, ruido, semilla)])
    r = simular(df, cfg, INICIO, FIN, CORTE)
    return {"escenario": nombre, "semilla": semilla, "ruido": ruido, **r}


def correr_historia(args) -> dict:
    nombre, desde, hasta, cfg = args
    df = datos.leer_csv(str(RAIZ / "tests" / "btc_2015_2026.csv"))
    r = simular(df, cfg, pd.Timestamp(desde), pd.Timestamp(hasta))
    return {"periodo": nombre, **r}
