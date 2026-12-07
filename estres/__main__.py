"""Simulaciones de estrés de la estrategia.

Uso:
  python -m estres                      # corre todo, compara con estres/base.json y escribe estres/ultimo.md
  python -m estres --base OTRA.json     # compara con otra base (en CI: la base de main)
  python -m estres --actualizar-base    # guarda los resultados como nueva base
  python -m estres --rapido             # menos caminos (para probar localmente)

Sale con código 1 si la estrategia empeora más de lo tolerado respecto de la base.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import yaml

from .escenarios import ESCENARIOS, montecarlo
from .motor import RAIZ, correr_escenario, correr_historia

PERIODOS = {
    "2016–2020": ("2016-07-09", "2020-05-01"),
    "2020–2024": ("2020-05-11", "2024-04-01"),
    "2024–2026": ("2024-04-20", "2026-05-22"),
    "2016–2026": ("2016-01-01", "2026-05-22"),
}
# Tolerancias: cuánto puede empeorar respecto de la base antes de frenar el merge (en puntos de ventaja vs DCA)
TOL = {"media": 0.01, "p10": 0.02, "peor": 0.05, "mediana_escenario": 0.05, "historia": 0.01}


def correr(rapido: bool, procesos: int) -> dict:
    cfg = yaml.safe_load((RAIZ / "config.yml").read_text("utf-8"))
    semillas = range(3) if rapido else range(10)
    tareas = []
    for nombre, (desc, pts) in ESCENARIOS.items():
        tareas.append((nombre, desc, pts, 0.0, 0, cfg))                       # camino limpio
        tareas += [(nombre, desc, pts, 0.03, s, cfg) for s in semillas]       # con volatilidad diaria realista
    for nombre, (desc, pts) in montecarlo(20 if rapido else 80).items():
        tareas.append((nombre, desc, pts, 0.03, 0, cfg))
    hist = [(n, a, b, cfg) for n, (a, b) in PERIODOS.items()]
    t0 = time.time()
    with Pool(procesos) as pool:
        res = pool.map(correr_escenario, tareas, chunksize=2)
        hres = pool.map(correr_historia, hist)
    return {"caminos": res, "historia": hres, "segundos": round(time.time() - t0)}


def resumir(r: dict) -> dict:
    cam = r["caminos"]
    esc = [x for x in cam if not x["escenario"].startswith("mc_")]
    mc = [x for x in cam if x["escenario"].startswith("mc_")]
    vs = np.array([x["vs"] for x in cam])
    por = {}
    for nombre in ESCENARIOS:
        v = [x for x in esc if x["escenario"] == nombre]
        a = np.array([x["vs"] for x in v]); b = np.array([x["vs_2032"] for x in v if x["vs_2032"] is not None])
        por[nombre] = {"mediana": round(float(np.median(a)), 4), "peor": round(float(a.min()), 4), "mejor": round(float(a.max()), 4),
                       "mediana_2032": round(float(np.median(b)), 4) if len(b) else None,
                       "pierde": int((a < 0).sum()), "caminos": len(a),
                       "red_mas_cara": int(sum(x["red_mas_cara"] for x in v)),
                       "usdc_final": int(np.median([x["usdc_final"] for x in v]))}
    m = np.array([x["vs"] for x in mc])
    return {
        "global": {"media": round(float(vs.mean()), 4), "p10": round(float(np.quantile(vs, .1)), 4),
                   "peor": round(float(vs.min()), 4), "pierde": int((vs < 0).sum()), "caminos": len(vs),
                   "red_mas_cara": int(sum(x["red_mas_cara"] for x in cam))},
        "montecarlo": {"media": round(float(m.mean()), 4), "p10": round(float(np.quantile(m, .1)), 4),
                       "peor": round(float(m.min()), 4), "pierde": int((m < 0).sum()), "caminos": len(m)} if len(m) else {},
        "escenarios": por,
        "historia": {x["periodo"]: {"btc_eq": x["btc_eq"], "vs": x["vs"]} for x in r["historia"]},
        "segundos": r["segundos"],
    }


def comparar(act: dict, base: dict | None) -> list[str]:
    if not base:
        return []
    fallas = []
    for k in ("media", "p10", "peor"):
        if act["global"][k] < base["global"][k] - TOL[k]:
            fallas.append(f"{k} global: {base['global'][k]:+.1%} → {act['global'][k]:+.1%}")
    for n, v in act["escenarios"].items():
        b = base["escenarios"].get(n)
        if b and v["mediana"] < b["mediana"] - TOL["mediana_escenario"]:
            fallas.append(f"{n}: mediana {b['mediana']:+.1%} → {v['mediana']:+.1%}")
    for n, v in act["historia"].items():
        b = base["historia"].get(n)
        if b and v["btc_eq"] < b["btc_eq"] * (1 - TOL["historia"]):
            fallas.append(f"historia {n}: {b['btc_eq']:.4f} → {v['btc_eq']:.4f} BTC")
    return fallas


def informe(act: dict, base: dict | None, fallas: list[str]) -> str:
    d = lambda a, k: "" if not base else f" ({a - k:+.1%})"
    g, bg = act["global"], (base or {}).get("global", {})
    L = ["# Simulaciones de estrés", "",
         f"{g['caminos']} caminos simulados de dic-2026 a dic-2034 con la app real, aportando lo de `config.yml` "
         f"desde 0 BTC. Ventaja = BTC equivalentes (BTC + USDC al precio final) contra el DCA puro.", "",
         "| | Ventaja media | Percentil 10 | Peor camino | Caminos que pierden | Red más cara que la venta |",
         "|---|---|---|---|---|---|",
         f"| Todos | {g['media']:+.1%}{d(g['media'], bg.get('media', 0))} | {g['p10']:+.1%}{d(g['p10'], bg.get('p10', 0))} | "
         f"{g['peor']:+.1%}{d(g['peor'], bg.get('peor', 0))} | {g['pierde']}/{g['caminos']} | {g['red_mas_cara']} |"]
    if act.get("montecarlo"):
        m = act["montecarlo"]
        L.append(f"| Monte Carlo ({m['caminos']} ciclos al azar) | {m['media']:+.1%} | {m['p10']:+.1%} | {m['peor']:+.1%} | {m['pierde']}/{m['caminos']} | |")
    L += ["", "## Por escenario", "", "| Escenario | Mediana 2034 | Peor | Mejor | Mediana 2032 | Pierden | Red más cara | USDC sin usar |",
          "|---|---|---|---|---|---|---|---|"]
    for n, v in act["escenarios"].items():
        b = (base or {}).get("escenarios", {}).get(n)
        L.append(f"| {n} — {ESCENARIOS[n][0]} | {v['mediana']:+.1%}{d(v['mediana'], b['mediana']) if b else ''} | {v['peor']:+.1%} | "
                 f"{v['mejor']:+.1%} | {'' if v['mediana_2032'] is None else format(v['mediana_2032'], '+.1%')} | "
                 f"{v['pierde']}/{v['caminos']} | {v['red_mas_cara']} | USD {v['usdc_final']:,} |")
    L += ["", "## Historia real", "", "| Período | BTC equivalentes | Ventaja vs DCA |", "|---|---|---|"]
    for n, v in act["historia"].items():
        b = (base or {}).get("historia", {}).get(n)
        extra = f" (base {b['btc_eq']:.4f})" if b else ""
        L.append(f"| {n} | {v['btc_eq']:.4f}{extra} | {v['vs']:+.1%} |")
    L += ["", "## Resultado", ""]
    L += ([f"❌ Empeora más de lo tolerado respecto de la base:"] + [f"- {x}" for x in fallas]) if fallas else \
         (["✅ Sin empeoramientos respecto de la base."] if base else ["(sin base para comparar)"])
    L += ["", f"Tiempo: {act['segundos']} s."]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(RAIZ / "estres" / "base.json"))
    ap.add_argument("--actualizar-base", action="store_true")
    ap.add_argument("--rapido", action="store_true")
    ap.add_argument("--procesos", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    act = resumir(correr(a.rapido, a.procesos))
    base = json.loads(Path(a.base).read_text()) if Path(a.base).exists() else None
    fallas = [] if a.actualizar_base or a.rapido else comparar(act, base)
    md = informe(act, None if a.actualizar_base else base, fallas)
    (RAIZ / "estres" / "ultimo.md").write_text(md, "utf-8")
    (RAIZ / "estres" / "ultimo.json").write_text(json.dumps(act, indent=1, ensure_ascii=False), "utf-8")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md + "\n")
    if a.actualizar_base:
        (RAIZ / "estres" / "base.json").write_text(json.dumps(act, indent=1, ensure_ascii=False), "utf-8")
    print(md)
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
