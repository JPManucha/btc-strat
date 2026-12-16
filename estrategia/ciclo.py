"""Reloj del ciclo: ¿el ciclo actual viene en fecha respecto de los anteriores?

Se mira cuándo cayeron el techo y el piso de cada ciclo contra las fechas históricas (techos 525–546 días después del
halving; pisos 513–542 días antes del siguiente). Solo se sabe con certeza después de que pasan (60 días sin superarse).
Se probó también comparar la forma del precio con ciclos anteriores corriéndola en el tiempo, pero con dos ciclos de
historia el desfase estimado saltaba de un extremo al otro (2021 "180 días adelantado" en pleno techo en fecha):
no es confiable y no se usa.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .reglas import halvings

TECHO_HIST = (525, 546)     # días después del halving en que cayeron los techos de 2017, 2021 y 2025
PISO_HIST = (513, 542)      # días antes del halving siguiente en que cayeron los pisos de 2015, 2018 y 2022


def piso_previo(df: pd.DataFrame, fecha: pd.Timestamp, cfg: dict) -> tuple[int, bool] | None:
    """Días antes del último halving en que cayó el piso previo (mínimo entre 700 días después del halving anterior
    y el halving), y si cayó en la fecha histórica (±45 días). None si no hay datos."""
    p = df["precio"][df.index < fecha]
    hv = [x for x in halvings(cfg) if x <= p.index[-1]]
    if len(hv) < 2:
        return None
    h, ant = hv[-1], hv[-2]
    tramo = p[(p.index >= ant + pd.Timedelta(days=700)) & (p.index < h)]
    if len(tramo) < 60:
        return None
    d = (h - tramo.idxmin()).days
    return d, PISO_HIST[0] - 45 <= d <= PISO_HIST[1] + 45


def hitos(df: pd.DataFrame, fecha: pd.Timestamp, cfg: dict) -> list[tuple[str, str, bool | None]]:
    """[(hito, detalle, en_fecha)] del ciclo actual: techo y piso contra las fechas históricas."""
    p = df["precio"][df.index < fecha]
    hv = halvings(cfg)
    h = max(x for x in hv if x <= p.index[-1])
    prox = min((x for x in hv if x > h), default=None)
    fase = (p.index[-1] - h).days
    out = []
    tramo = p[(p.index >= h + pd.Timedelta(days=300)) & (p.index <= h + pd.Timedelta(days=800))]
    if len(tramo) and fase > 300:
        d = (tramo.idxmax() - h).days
        cerrado = (p.index[-1] - tramo.idxmax()).days > 60
        if cerrado:
            out.append(("Techo", f"día {d} después del halving (históricos: {TECHO_HIST[0]}–{TECHO_HIST[1]})",
                        TECHO_HIST[0] - 45 <= d <= TECHO_HIST[1] + 45))
        else:
            out.append(("Techo", f"máximo provisorio el día {d}: todavía puede subir", None))
    if prox is not None and fase > 700:
        tramo = p[p.index >= h + pd.Timedelta(days=700)]
        dmin = (prox - tramo.idxmin()).days
        cerrado = (p.index[-1] - tramo.idxmin()).days > 60
        rango = f"(históricos: {PISO_HIST[0]}–{PISO_HIST[1]} días antes del halving)"
        if cerrado:
            out.append(("Piso", f"{dmin} días antes del halving {rango}", PISO_HIST[0] - 45 <= dmin <= PISO_HIST[1] + 45))
        else:
            out.append(("Piso", f"mínimo provisorio a {dmin} días del halving {rango}: todavía puede bajar", None))
    return out


def en_fecha(df: pd.DataFrame, fecha: pd.Timestamp, cfg: dict) -> bool:
    """¿Conviene que el calendario pese? Con calendario.solo_en_fecha, solo si el piso previo cayó en fecha."""
    g = (cfg["ventas"].get("calendario") or {})
    if not g.get("solo_en_fecha"):
        return True
    r = piso_previo(df, fecha, cfg)
    return bool(r and r[1])
