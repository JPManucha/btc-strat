"""Pruebas de robustez de la estrategia (más duras que la suite de estrés).

Uso:
  python -m estres.robustez                 # todo (tarda varios minutos)
  python -m estres.robustez sensibilidad    # cada parámetro movido alrededor del valor elegido
  python -m estres.robustez fuera           # elegir con 2016–2020 / 2016–2024 y medir en lo que no se vio
  python -m estres.robustez bootstrap       # caminos armados con pedazos reales de la historia (con y sin ciclo)
  python -m estres.robustez ejecucion       # semanas salteadas, confirmación tarde, datos atrasados
  --rapido                                  # menos caminos

Escribe estres/robustez.md. No frena nada: es para revisar si lo que ajustamos es real o casualidad.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd
import yaml

from estrategia import datos, pendientes
import estrategia.main as M

from .escenarios import ESCENARIOS, montecarlo
from .motor import FIN, INICIO, RAIZ, _cfg, _estado0, correr_escenario, historia, simular

PERIODOS = {"2016–2020": ("2016-07-09", "2020-05-01"), "2020–2024": ("2020-05-11", "2024-04-01"),
            "2024–2026": ("2024-04-20", "2026-05-22")}
TODO = ("2016-01-01", "2026-05-22")


def base_cfg() -> dict:
    return yaml.safe_load((RAIZ / "config.yml").read_text("utf-8"))


def con(cfg: dict, cambios: dict) -> dict:
    """Copia de cfg con cambios {"seccion.clave": valor}."""
    c = copy.deepcopy(cfg)
    for ruta, v in cambios.items():
        s, k = ruta.split(".")
        c[s][k] = v
    return c


def _csv() -> pd.DataFrame:
    return datos.leer_csv(str(RAIZ / "tests" / "btc_2015_2026.csv"))


# ------------------------------------------------------------------ evaluación común
def _hist(args):
    nombre, desde, hasta, cfg = args
    return nombre, simular(_csv(), cfg, pd.Timestamp(desde), pd.Timestamp(hasta))["vs"]


def evaluar(cfgs: dict[str, dict], pool: Pool, sims: bool = True, rapido: bool = False) -> dict:
    """Para cada configuración: ventaja vs DCA en cada período real, en 2016–2026 y en la suite de escenarios."""
    out = {n: {"hist": {}} for n in cfgs}
    tareas = [(f"{n}|{p}", a, b, c) for n, c in cfgs.items() for p, (a, b) in {**PERIODOS, "2016–2026": TODO}.items()]
    for clave, vs in pool.map(_hist, tareas):
        n, p = clave.split("|")
        out[n]["hist"][p] = vs
    if sims:
        sem = range(2) if rapido else range(4)
        nmc = 16 if rapido else 40
        caminos = [(e, d, pts, 0.03, s) for e, (d, pts) in ESCENARIOS.items() for s in sem]
        caminos += [(e, d, pts, 0.03, 0) for e, (d, pts) in montecarlo(nmc).items()]
        tareas = [(f"{n}|{e}", d, pts, r, s, c) for n, c in cfgs.items() for e, d, pts, r, s in caminos]
        res = pool.map(correr_escenario, tareas, chunksize=4)
        for r in res:
            n = r["escenario"].split("|")[0]
            out[n].setdefault("vs", []).append(r["vs"])
        for n in out:
            v = np.array(out[n].pop("vs"))
            out[n]["sim"] = {"media": float(v.mean()), "p10": float(np.percentile(v, 10)), "pierden": int((v < 0).sum()),
                             "n": len(v)}
    return out


# ------------------------------------------------------------------ 2a. sensibilidad
SENSIBILIDAD = {
    "ventas.escala_inicio": [0.005, 0.01, 0.015, 0.02],
    "ventas.escala_paso": [0.005, 0.01, 0.015, 0.02],
    "ventas.escala_tope": [0.04, 0.05, 0.06, 0.07, 0.08],
    "recompra.escalones": [[0.95, 0.85], [0.9, 0.8], [0.85, 0.75]],
    "ventas.meses_desde_halving": [[9, 24], [11, 24], [10, 22], [10, 26]],
    "ventas.cerca_del_maximo": [0.7, 0.75, 0.8],
    "ventas.dias_media_giro": [15, 20, 25],
    "ventas.dias_euforia": [60, 90, 120],
    "ventas.umbral_minimo": [1.4, 1.5, 1.6],
    "ventas.nucleo": [0.45, 0.5, 0.55],
    "ventas.factor_ultimo_techo": [0.5, 0.55, 0.6],
    "ventas.factor_techo_extrapolado": [0.65, 0.7, 0.75],
    "recompra.factor_piso_extrapolado": [1.15, 1.25, 1.35],
    "recompra.red_seguridad_meses": [30, 33, 36],
}


def sensibilidad(pool: Pool, rapido: bool) -> str:
    cfg = base_cfg()
    cfgs = {"elegida": cfg}
    for ruta, valores in SENSIBILIDAD.items():
        s, k = ruta.split(".")
        for v in valores:
            if cfg[s].get(k) != v:
                cfgs[f"{ruta}={json.dumps(v)}"] = con(cfg, {ruta: v})
    r = evaluar(cfgs, pool, sims=True, rapido=rapido)
    b = r["elegida"]
    L = ["## Sensibilidad: cada parámetro movido alrededor del valor elegido", "",
         f"Elegida: historia 2016–26 {b['hist']['2016–2026']:+.1%} · simulaciones {b['sim']['media']:+.1%} "
         f"(p10 {b['sim']['p10']:+.1%}).", "",
         "| Parámetro = valor | Historia 2016–26 | 2016–20 | 2020–24 | 2024–26 | Simulaciones | p10 |", "|---|---|---|---|---|---|---|"]
    for n, x in r.items():
        if n == "elegida":
            continue
        h, s = x["hist"], x["sim"]
        L.append(f"| {n} | {h['2016–2026']:+.1%} ({h['2016–2026'] - b['hist']['2016–2026']:+.1%}) | {h['2016–2020']:+.1%} | "
                 f"{h['2020–2024']:+.1%} | {h['2024–2026']:+.1%} | {s['media']:+.1%} ({s['media'] - b['sim']['media']:+.1%}) | "
                 f"{s['p10']:+.1%} |")
    return "\n".join(L), r


# ------------------------------------------------------------------ 2b. fuera de muestra
def candidatas(cfg: dict) -> dict[str, dict]:
    """Las reglas que estuvimos comparando, todas sobre la misma base."""
    out = {}
    for ve, vc in [("3% fijo", {"ventas.escala": "fija"}),
                   ("creciente tope 4%", {"ventas.escala": "creciente", "ventas.escala_tope": 0.04}),
                   ("creciente tope 6%", {"ventas.escala": "creciente", "ventas.escala_tope": 0.06}),
                   ("creciente tope 8%", {"ventas.escala": "creciente", "ventas.escala_tope": 0.08}),
                   ("temporal", {"ventas.escala": "temporal"}),
                   ("por euforia", {"ventas.escala": "por_euforia"})]:
        for re_, rc in [("tercios", {"recompra.modo": "tercios"}), ("escalonada", {"recompra.modo": "escalonada"}),
                        ("giro", {"recompra.modo": "giro"})]:
            out[f"{ve} + {re_}"] = con(cfg, {**vc, **rc})
    return out


def fuera_de_muestra(pool: Pool, rapido: bool) -> str:
    r = evaluar(candidatas(base_cfg()), pool, sims=False)
    L = ["## Fuera de muestra: elegir con el pasado, medir en lo que no se vio", ""]
    for entren, prueba in [(["2016–2020"], ["2020–2024", "2024–2026"]), (["2016–2020", "2020–2024"], ["2024–2026"])]:
        score = {n: sum(x["hist"][p] for p in entren) for n, x in r.items()}
        orden = sorted(score, key=score.get, reverse=True)
        L.append(f"**Elegida con {' + '.join(entren)}** → medida en {' + '.join(prueba)}:")
        L += ["", "| Puesto al elegir | Regla | Entrenamiento | Prueba | Puesto en la prueba |", "|---|---|---|---|---|"]
        sp = {n: sum(r[n]["hist"][p] for p in prueba) for n in r}
        orden_p = sorted(sp, key=sp.get, reverse=True)
        for i, n in enumerate(orden):
            if i < 5 or n in ("3% fijo + tercios", "creciente tope 6% + escalonada"):
                L.append(f"| {i + 1} | {n} | {score[n]:+.1%} | {sp[n]:+.1%} | {orden_p.index(n) + 1} de {len(orden_p)} |")
        L.append("")
    return "\n".join(L), r


# ------------------------------------------------------------------ 3. bootstrap con historia real
def _retornos() -> pd.DataFrame:
    d = _csv()
    R = d["precio"] / d["mvrv"]
    return pd.DataFrame({"rp": np.log(d["precio"]).diff(), "rr": np.log(R).diff(), "mvrv": d["mvrv"].shift(1)}).dropna()


def camino_bootstrap(modo: str, semilla: int, deriva_anual: float = 0.25, escala: float = 1.0,
                     bloque: int = 60) -> pd.DataFrame:
    """Precio y MVRV diarios desde INICIO armados con bloques reales de (retorno del precio, retorno del precio realizado).

    modo "ciclo": cada bloque sale del mismo momento del ciclo (días desde el halving) de un ciclo pasado elegido al azar.
    modo "sin_ciclo": cada bloque sale de cualquier momento de la historia (el ciclo de 4 años desaparece).
    Los desvíos de los retornos se multiplican por `escala` (ciclos más chicos con < 1) y el camino se lleva a terminar
    con una suba promedio de `deriva_anual` (sin tocar el MVRV).
    """
    rng = np.random.default_rng(semilla)
    ret = _retornos()
    cfg = base_cfg()
    hv = [pd.Timestamp(x) for x in cfg["halvings"]]
    mu_p, mu_r = ret["rp"].mean(), ret["rr"].mean()
    mu = np.log1p(deriva_anual) / 365
    dias = pd.date_range(INICIO, FIN, freq="D")
    hist = historia()
    P, R = float(hist["precio"].iloc[-1]), float(hist["precio"].iloc[-1] / hist["mvrv"].iloc[-1])
    P0 = P
    fase = lambda d: (d - max(h for h in hv if h <= d)).days
    # para cada fase posible, los días de la historia real que estaban en esa fase
    por_fase: dict[int, list[int]] = {}
    for i, d in enumerate(ret.index):
        por_fase.setdefault(fase(d), []).append(i)
    mv_hist = np.log(ret["mvrv"].to_numpy())
    todos = np.arange(len(ret) - bloque)
    pp, mm, i = [], [], 0
    while i < len(dias):
        if modo == "ciclo":
            f = fase(dias[i])
            opciones = np.array([j for k in range(f - 45, f + 46) for j in por_fase.get(k, []) if j + bloque < len(ret)])
            if len(opciones) == 0:
                opciones = todos
        else:
            opciones = todos
        # entre los candidatos, los que arrancaban con un MVRV parecido al actual: así el MVRV se comporta como el real
        # (vuelve hacia su rango) sin usar un modelo propio del precio realizado
        dist = np.abs(mv_hist[opciones] - np.log(P / R))
        cerca = opciones[np.argsort(dist)[:max(5, len(opciones) // 10)]]
        j = int(rng.choice(cerca))
        tramo = ret.iloc[j:j + bloque]
        for rp, rr in zip(tramo["rp"], tramo["rr"]):
            if i >= len(dias):
                break
            P *= np.exp(mu + escala * (rp - mu_p))
            R *= np.exp(mu + escala * (rr - mu_r))
            pp.append(P); mm.append(P / R); i += 1
    # la selección por MVRV y por fase sesga la deriva: se corrige con una tendencia lineal en escala log aplicada al
    # precio y al precio realizado por igual (el MVRV no cambia) para terminar en la deriva pedida
    pp = np.array(pp)
    t = np.arange(len(pp)) / (len(pp) - 1)
    objetivo = np.log(P0) + np.log1p(deriva_anual) * len(pp) / 365
    pp = pp * np.exp(-(np.log(pp[-1]) - objetivo) * t)
    return pd.DataFrame({"precio": pp, "mvrv": mm}, index=dias)


def _boot(args):
    nombre, modo, semilla, deriva, escala, cfgs = args
    hist = historia()
    df = pd.concat([hist, camino_bootstrap(modo, semilla, deriva, escala)])
    return nombre, {n: simular(df, c, INICIO, FIN)["vs"] for n, c in cfgs.items()}


BOOT = {
    "Con ciclo (amplitud real)": ("ciclo", 0.25, 1.0),
    "Con ciclo (ciclos a la mitad)": ("ciclo", 0.25, 0.5),
    "Sin ciclo, deriva 25%/año": ("sin_ciclo", 0.25, 1.0),
    "Sin ciclo, deriva 10%/año": ("sin_ciclo", 0.10, 1.0),
    "Sin ciclo, volatilidad a la mitad": ("sin_ciclo", 0.25, 0.5),
}


def bootstrap(pool: Pool, rapido: bool) -> str:
    cfg = base_cfg()
    cfgs = {"elegida": cfg, "original (3% fijo + tercios)": con(cfg, {"ventas.escala": "fija", "recompra.modo": "tercios"})}
    n = 20 if rapido else 60
    tareas = [(k, m, s, d, e, cfgs) for k, (m, d, e) in BOOT.items() for s in range(n)]
    res: dict[str, dict[str, list]] = {}
    for k, r in pool.map(_boot, tareas, chunksize=2):
        for c, v in r.items():
            res.setdefault(k, {}).setdefault(c, []).append(v)
    L = ["## Historia real remezclada (bootstrap por bloques de 60 días)", "",
         "Caminos armados con pedazos reales de precio y precio realizado (sin modelo propio de MVRV). "
         f"{n} caminos por fila, dic-2026 a dic-2034.", "",
         "| Mundo | Regla | Media vs DCA | Mediana | p10 | Peor | Pierde |", "|---|---|---|---|---|---|---|"]
    for k, porc in res.items():
        for c, v in porc.items():
            a = np.array(v)
            L.append(f"| {k} | {c} | {a.mean():+.1%} | {np.median(a):+.1%} | {np.percentile(a, 10):+.1%} | {a.min():+.1%} | "
                     f"{int((a < 0).sum())}/{len(a)} |")
    return "\n".join(L), res


# ------------------------------------------------------------------ 4. ejecución imperfecta
def simular_real(df: pd.DataFrame, cfg: dict, desde, hasta, salteo: float = 0.0, demora: int = 0,
                 atraso_datos: int = 0, semilla: int = 0) -> float:
    """Como motor.simular, pero con confirmación como en la app: cada operación queda pendiente y vos la hacés
    (o no) unos días después, al precio de ese día. Las decisiones se toman con datos `atraso_datos` días viejos."""
    rng = np.random.default_rng(semilla)
    c = _cfg(cfg)
    c["confirmacion"]["activa"] = True
    e = _estado0()
    precios = df["precio"]
    dca, agenda = 0.0, {}
    def ejecutar(d, p_hoy):
        # operaciones que hacés hoy (si siguen pendientes; las ventas vencen a los 6 días)
        for pid in [k for k, t in agenda.items() if t <= d]:
            agenda.pop(pid)
            pe = e.get("pendientes", {}).get(pid)
            if pe:
                if pe["tipo"] == "venta":
                    usd, btc = pe["btc"] * p_hoy, pe["btc"]
                else:
                    usd, btc = pe["usd"], pe["usd"] / p_hoy
                pendientes.confirmar(pid, e, c["aporte_mensual_usd"], usd, btc, "sim", d.date())

    for d in pd.date_range(desde, hasta, freq="D"):
        p_hoy = float(precios[precios.index < d].iloc[-1])
        ejecutar(d, p_hoy)
        if d.day == 5:
            dca += c["aporte_mensual_usd"] / p_hoy
        if d.weekday() != 0 and d.day != 5:
            continue
        sub = df[df.index < d - pd.Timedelta(days=atraso_datos)]
        M.revisar(d.date(), sub, p_hoy, e, c)
        for pid, pe in list(e.get("pendientes", {}).items()):
            if pid in agenda or pe.get("_visto"):
                continue
            pe["_visto"] = True
            if pe["tipo"] != "compra" and rng.random() < salteo:     # la compra mensual se hace siempre (como en el DCA)
                pendientes.descartar(pid, e)
                continue
            agenda[pid] = d + pd.Timedelta(days=demora)
        ejecutar(d, p_hoy)
    p = float(precios[precios.index <= hasta].iloc[-1])
    return (e["btc"] + e["usdc"] / p) / dca - 1


EJECUCION = {
    "Perfecta (todo el mismo día)": dict(),
    "Confirmás 2 días después": dict(demora=2),
    "Confirmás 5 días después": dict(demora=5),
    "Salteás 20% de ventas/recompras": dict(salteo=0.2),
    "Salteás 50% de ventas/recompras": dict(salteo=0.5),
    "Datos con 3 días de atraso": dict(atraso_datos=3),
    "Todo junto: 3 días tarde, 20% salteadas, datos 2 días viejos": dict(demora=3, salteo=0.2, atraso_datos=2),
}


def _ejec(args):
    nombre, origen, ref, kw, semilla, cfg = args
    if origen == "hist":
        df, a, b = _csv(), pd.Timestamp(ref[0]), pd.Timestamp(ref[1])
    else:
        d_, pts = ref
        from .motor import camino
        h = historia()
        df, a, b = pd.concat([h, camino(pts, h, 0.03, semilla)]), INICIO, FIN
    return nombre, origen, simular_real(df, cfg, a, b, semilla=semilla, **kw)


def ejecucion(pool: Pool, rapido: bool) -> str:
    cfg = base_cfg()
    reps = 3 if rapido else 6
    esc = ["tendencia", "techo_tardio", "ciclo_largo", "bear_largo", "doble_techo", "crash_ventana"]
    tareas = []
    for k, kw in EJECUCION.items():
        tareas += [(k, "hist", TODO, kw, s, cfg) for s in range(reps if kw.get("salteo") else 1)]
        tareas += [(k, "esc", ESCENARIOS[x], kw, s, cfg) for x in esc for s in range(2)]
    res: dict[str, dict[str, list]] = {}
    for k, o, v in pool.map(_ejec, tareas, chunksize=2):
        res.setdefault(k, {}).setdefault(o, []).append(v)
    base = res["Perfecta (todo el mismo día)"]
    L = ["## Ejecución imperfecta (con confirmación como en la app)", "",
         "| Situación | Historia 2016–26 | Escenarios (media de 12 caminos) |", "|---|---|---|"]
    for k, r in res.items():
        h, s = np.mean(r["hist"]), np.mean(r["esc"])
        L.append(f"| {k} | {h:+.1%} ({h - np.mean(base['hist']):+.1%}) | {s:+.1%} ({s - np.mean(base['esc']):+.1%}) |")
    return "\n".join(L), res


# ------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("partes", nargs="*", default=["sensibilidad", "fuera", "bootstrap", "ejecucion"])
    ap.add_argument("--rapido", action="store_true")
    ap.add_argument("--procesos", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    fun = {"sensibilidad": sensibilidad, "fuera": fuera_de_muestra, "bootstrap": bootstrap, "ejecucion": ejecucion}
    md, crudo = [f"# Robustez de la estrategia ({dt.date.today():%d/%m/%Y})", ""], {}
    with Pool(a.procesos) as pool:
        for p in a.partes:
            t = time.time()
            txt, r = fun[p](pool, a.rapido)
            md += [txt, f"\n_{p}: {time.time() - t:.0f} s_", ""]
            crudo[p] = r
            print(txt, flush=True)
    (RAIZ / "estres" / "robustez.md").write_text("\n".join(md), "utf-8")
    (RAIZ / "estres" / "robustez.json").write_text(json.dumps(crudo, default=float, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
