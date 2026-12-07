"""Escenarios de estrés: caminos de precio diseñados para romper las reglas.

Cada escenario son puntos (mes desde dic-2026, precio en USD); entre puntos se interpola en escala log.
Referencias: halving abr-2028 = mes 16, ventana de venta = meses 26–40, red de seguridad = mes 49,
halving abr-2032 = mes 64, ventana del ciclo siguiente = meses 74–88.
"""
from __future__ import annotations

import numpy as np

P0 = 46650

ESCENARIOS = {
    # --- ciclos "normales" con distinta forma
    "tendencia":       ("Ciclos que se siguen achicando (caso base)",
                        [(0, P0), (10, 60e3), (16, 85e3), (26, 130e3), (33, 165e3), (40, 110e3), (46, 68e3), (52, 72e3),
                         (64, 110e3), (76, 180e3), (82, 195e3), (94, 90e3), (96, 92e3)]),
    "techo_temprano":  ("Techo antes de la ventana (mes 6 post-halving) y bear dentro de la ventana",
                        [(0, P0), (10, 80e3), (22, 150e3), (28, 110e3), (34, 60e3), (40, 70e3), (52, 90e3), (64, 110e3),
                         (82, 190e3), (94, 90e3), (96, 92e3)]),
    "techo_tardio":    ("Techo después de la ventana (mes 29): vende en la suba, el pico llega después",
                        [(0, P0), (16, 85e3), (26, 100e3), (33, 115e3), (40, 140e3), (45, 210e3), (50, 170e3), (58, 85e3),
                         (64, 95e3), (82, 190e3), (94, 95e3), (96, 98e3)]),
    "techo_en_borde":  ("Techo justo al final de la ventana (mes 24)",
                        [(0, P0), (16, 85e3), (30, 120e3), (40, 190e3), (44, 150e3), (52, 75e3), (64, 95e3), (82, 180e3),
                         (94, 90e3), (96, 92e3)]),
    "doble_techo":     ("Doble techo: el segundo, más alto, fuera de la ventana",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 160e3), (38, 100e3), (44, 175e3), (50, 120e3), (56, 70e3),
                         (64, 85e3), (82, 180e3), (94, 90e3), (96, 92e3)]),
    "blowoff":         ("Blow-off rápido a 200k y crash a 55k",
                        [(0, P0), (16, 85e3), (26, 110e3), (30, 200e3), (31, 190e3), (36, 60e3), (46, 55e3), (64, 90e3),
                         (82, 170e3), (94, 85e3), (96, 88e3)]),
    "hiperciclo":      ("Euforia extrema (400k) y caída de 85%",
                        [(0, P0), (16, 90e3), (28, 200e3), (34, 400e3), (38, 300e3), (48, 60e3), (56, 70e3), (64, 110e3),
                         (82, 250e3), (94, 110e3), (96, 115e3)]),
    # --- bears atípicos
    "bear_corto":      ("Bear de solo −35%: el MVRV no llega al umbral de recompra",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 165e3), (40, 125e3), (46, 110e3), (52, 118e3), (64, 150e3),
                         (82, 230e3), (94, 150e3), (96, 155e3)]),
    "v_rapido":        ("Bear de 6 meses y recuperación en V",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 165e3), (37, 80e3), (40, 75e3), (46, 140e3), (64, 170e3),
                         (82, 260e3), (94, 140e3), (96, 145e3)]),
    "piso_tardio":     ("Piso muy tardío (mes 44 post-halving): la red de seguridad compra antes del piso",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 165e3), (40, 120e3), (50, 95e3), (60, 55e3), (64, 62e3),
                         (82, 170e3), (94, 85e3), (96, 88e3)]),
    "bear_largo":      ("Bear de 3 años que atraviesa el halving",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 160e3), (45, 90e3), (60, 55e3), (72, 45e3), (80, 60e3),
                         (90, 110e3), (96, 130e3)]),
    "crash_ventana":   ("Crash de −45% en plena ventana y nuevo máximo después",
                        [(0, P0), (16, 85e3), (28, 150e3), (31, 82e3), (35, 120e3), (42, 190e3), (50, 100e3), (58, 70e3),
                         (64, 85e3), (82, 175e3), (94, 90e3), (96, 92e3)]),
    # --- rupturas del patrón de 4 años
    "supercycle":      ("Superciclo: después del techo no hay bear",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 165e3), (40, 140e3), (46, 170e3), (58, 250e3), (70, 320e3),
                         (82, 400e3), (96, 450e3)]),
    "lateral_alto":    ("Lateral alto: años entre 125k y 150k sin bear",
                        [(0, P0), (16, 85e3), (26, 130e3), (33, 150e3), (38, 125e3), (44, 145e3), (50, 125e3), (56, 140e3),
                         (64, 130e3), (76, 150e3), (88, 140e3), (96, 150e3)]),
    "ciclo_largo":     ("Ciclo de 5 años: todo pasa un año más tarde que lo esperado",
                        [(0, P0), (16, 70e3), (30, 100e3), (40, 130e3), (46, 170e3), (52, 150e3), (62, 70e3), (70, 65e3),
                         (82, 120e3), (94, 200e3), (96, 190e3)]),
    "cripto_invierno": ("Invierno cripto: caída a 30k y ciclos muy débiles",
                        [(0, P0), (6, 30e3), (16, 40e3), (26, 55e3), (33, 70e3), (40, 45e3), (52, 30e3), (64, 40e3),
                         (82, 70e3), (96, 50e3)]),
}


def montecarlo(n: int, semilla: int = 2026) -> dict[str, tuple[str, list]]:
    """Ciclos aleatorios: suba, momento del techo, caída y duración del bear sorteados en rangos amplios."""
    rng = np.random.default_rng(semilla)
    out = {}
    for i in range(n):
        pts, p, t = [(0, P0)], P0, 0
        for h in (16, 64):                      # dos ciclos (halvings 2028 y 2032)
            pre = rng.uniform(1.1, 2.2)         # suba hasta el halving
            if h > t + 2:
                pts.append((h, p * pre)); p *= pre; t = h
            tm = h + rng.uniform(2, 34)         # techo entre los meses 2 y 34 post-halving
            mult = np.exp(rng.normal(np.log(2.2), 0.55))
            pts.append((tm, p * mult)); p *= mult; t = tm
            dd = rng.uniform(0.25, 0.85)        # caída del bear
            tb = tm + rng.uniform(5, 24)
            pts.append((tb, p * (1 - dd))); p *= 1 - dd; t = tb
            if h == 16:
                rec = rng.uniform(0.9, 1.6)
                nxt = min(62, t + rng.uniform(6, 20))
                if nxt > t + 1:
                    pts.append((nxt, p * rec)); p *= rec; t = nxt
        pts = [x for x in pts if x[0] < 96]
        pts.append((96, pts[-1][1] * rng.uniform(0.8, 1.3)))
        out[f"mc_{i:02d}"] = ("Monte Carlo", sorted(pts))
    return out
