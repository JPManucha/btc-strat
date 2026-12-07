"""Health check de los proveedores de datos y de los canales de aviso.

Cada corrida registra si cada fuente respondió. Si una falla de forma sostenida (más horas que su tolerancia),
se manda UNA alerta; cuando vuelve, se avisa que se recuperó. Un canal caído (Telegram o mail) se avisa por el otro.
"""
from __future__ import annotations

import datetime as dt

# proveedor: (nombre para mostrar, horas de falla tolerada antes de avisar, qué deja de funcionar)
PROVEEDORES = {
    "coinmetrics": ("Coin Metrics (precio y MVRV)", 3,
                    "sin estos datos la app no puede revisar la estrategia: no hay avisos de compra, venta ni recompra"),
    "datos_frescos": ("Datos de Coin Metrics al día", 72,
                      "las reglas se están evaluando con datos viejos"),
    "coingecko": ("CoinGecko (precio en vivo)", 12,
                  "los montos se calculan con el precio de ayer en vez del actual"),
    "bgeometrics": ("BGeometrics (Reserve Risk)", 72,
                    "el confirmador de compras no se actualiza (no afecta las reglas)"),
    "telegram": ("Telegram", 3, "no te llegan avisos ni se leen tus comandos por Telegram"),
    "email": ("Mail (SMTP)", 3, "no te llegan avisos por mail"),
    "imap": ("Mail (lectura de confirmaciones)", 12, "no se registran las confirmaciones que mandás por mail"),
}


def registrar(estado: dict, clave: str, ok: bool, detalle: str = "", ahora: dt.datetime | None = None) -> None:
    ahora = ahora or dt.datetime.now(dt.timezone.utc)
    s = estado.setdefault("salud", {}).setdefault(clave, {})
    s["ultimo_chequeo"] = ahora.isoformat(timespec="minutes")
    if ok:
        s["ultimo_ok"] = s["ultimo_chequeo"]
        s.pop("falla_desde", None)
        s["detalle"] = ""
    else:
        s.setdefault("falla_desde", s["ultimo_chequeo"])
        s["detalle"] = (detalle or "error")[:200]


def evaluar(estado: dict, ahora: dt.datetime | None = None) -> list[tuple[str, str, bool]]:
    """Devuelve alertas nuevas: (titulo, texto, es_recuperacion). Cada problema se avisa una sola vez."""
    ahora = ahora or dt.datetime.now(dt.timezone.utc)
    alertas = []
    for clave, s in estado.get("salud", {}).items():
        nombre, horas, efecto = PROVEEDORES.get(clave, (clave, 6, ""))
        if "falla_desde" in s:
            h = (ahora - dt.datetime.fromisoformat(s["falla_desde"])).total_seconds() / 3600
            if h >= horas and not s.get("alertado"):
                s["alertado"] = True
                alertas.append((f"⚠️ Health check: {nombre} no responde",
                                f"{nombre} falla desde hace {h:.0f} h (tolerancia {horas} h).\n"
                                f"Qué deja de funcionar: {efecto}.\n"
                                f"Último dato bueno: {s.get('ultimo_ok', 'nunca')} (UTC).\nError: {s.get('detalle', '')}", False))
        elif s.pop("alertado", False):
            alertas.append((f"✅ Health check: {nombre} volvió a funcionar",
                            f"{nombre} responde de nuevo desde {s.get('ultimo_ok')} (UTC).", True))
    return alertas


def resumen(estado: dict) -> list[tuple[str, bool, str]]:
    """Para el panel: (nombre, ok, detalle)."""
    out = []
    for clave, (nombre, _, _) in PROVEEDORES.items():
        s = estado.get("salud", {}).get(clave)
        if s:
            out.append((nombre, "falla_desde" not in s,
                        f"último OK {s.get('ultimo_ok', 'nunca')[:16].replace('T', ' ')} UTC" if "falla_desde" not in s
                        else f"falla desde {s['falla_desde'][:16].replace('T', ' ')} UTC"))
    return out
