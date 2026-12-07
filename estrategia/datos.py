"""Descarga de datos diarios de BTC: precio y MVRV.

Fuente principal: API comunitaria (gratuita) de Coin Metrics, la misma que se usó en las pruebas.
Precio del momento: CoinGecko (si falla, se usa el último precio de Coin Metrics).
"""
from __future__ import annotations

import datetime as dt

import pandas as pd
import requests

CM_URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
CG_URL = "https://api.coingecko.com/api/v3/simple/price"
TIMEOUT = 30


def descargar_serie(desde: dt.date) -> pd.DataFrame:
    """Devuelve un DataFrame diario con columnas 'precio' y 'mvrv', indexado por fecha."""
    filas, token = [], None
    while True:
        params = {
            "assets": "btc",
            "metrics": "PriceUSD,CapMVRVCur",
            "frequency": "1d",
            "start_time": desde.isoformat(),
            "page_size": 10000,
        }
        if token:
            params["next_page_token"] = token
        r = requests.get(CM_URL, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        js = r.json()
        filas += js.get("data", [])
        token = js.get("next_page_token")
        if not token:
            break
    if not filas:
        raise RuntimeError("Coin Metrics no devolvió datos")
    df = pd.DataFrame(filas)
    df["fecha"] = pd.to_datetime(df["time"]).dt.tz_localize(None).dt.normalize()
    df = df.set_index("fecha")[["PriceUSD", "CapMVRVCur"]].astype(float)
    df.columns = ["precio", "mvrv"]
    return df.dropna().sort_index()


def leer_csv(ruta: str) -> pd.DataFrame:
    """Lee un CSV con el formato de github.com/coinmetrics/data (para pruebas sin internet)."""
    df = pd.read_csv(ruta, usecols=["time", "PriceUSD", "CapMVRVCur"], parse_dates=["time"])
    df = df.dropna().set_index("time").sort_index()
    return df[["PriceUSD", "CapMVRVCur"]].rename(columns={"PriceUSD": "precio", "CapMVRVCur": "mvrv"})


BG_URL = "https://bitcoin-data.com/v1/reserve-risk/last"


def reserve_risk() -> tuple[float, str]:
    """Último Reserve Risk publicado por BGeometrics (plan gratis: pocas consultas por día, se pide una vez al día)."""
    r = requests.get(BG_URL, timeout=TIMEOUT)
    r.raise_for_status()
    js = r.json()
    if isinstance(js, list):
        js = js[-1]
    return float(js["reserveRisk"]), str(js.get("d", ""))


def precio_actual() -> float | None:
    try:
        r = requests.get(CG_URL, params={"ids": "bitcoin", "vs_currencies": "usd"}, timeout=TIMEOUT)
        r.raise_for_status()
        return float(r.json()["bitcoin"]["usd"])
    except Exception:  # noqa: BLE001 - el precio en vivo es opcional
        return None
