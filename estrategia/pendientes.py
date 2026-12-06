"""Acciones pendientes de confirmar: se marcan como hechas desde el mail o Telegram.

Mientras una acción no se confirme, la app vuelve a avisar cada `recordar_cada_dias`
hasta que vence (la próxima revisión la reemplaza por una recomendación nueva).
"""
from __future__ import annotations

import datetime as dt
import re

from .reglas import Accion, aplicar

OPERABLES = ("compra", "guardar", "venta", "recompra", "adelanto", "pago")
VIGENCIA_DIAS = {"venta": 6, "adelanto": 3, "compra": 25, "guardar": 25, "recompra": 25, "pago": 25}
LETRA = {"compra": "C", "guardar": "G", "venta": "V", "recompra": "R", "adelanto": "A", "pago": "P"}
PATRON_ID = re.compile(r"\b([CGVRAP]\d{6})\b", re.I)


def crear(acciones: list[Accion], hoy: dt.date, estado: dict) -> list[str]:
    """Pasa las acciones operables a pendientes y les asigna un id. Devuelve avisos de reemplazos."""
    pend = estado.setdefault("pendientes", {})
    avisos = []
    for a in acciones:
        if a.tipo not in OPERABLES:
            continue
        for pid, p in list(pend.items()):  # una recomendación nueva reemplaza a la vieja del mismo tipo
            if p["tipo"] == a.tipo:
                avisos.append(f"{p['titulo']} del {_f(p['creada'])} quedó sin confirmar y se reemplaza por la nueva.")
                del pend[pid]
        a.id = f"{LETRA[a.tipo]}{hoy:%y%m%d}"
        pend[a.id] = {
            "tipo": a.tipo, "titulo": a.titulo, "usd": a.usd, "btc": a.btc, "motivo": a.motivo,
            "creada": hoy.isoformat(), "vence": (hoy + dt.timedelta(days=VIGENCIA_DIAS[a.tipo])).isoformat(),
            "ultimo_aviso": hoy.isoformat(), "avisos": 1,
        }
    return avisos


def como_accion(pid: str, p: dict, precio: float) -> Accion:
    """Reconstruye la acción con montos al precio de hoy (la venta conserva los BTC; el resto, los USD)."""
    usd, btc = p["usd"], p["btc"]
    if precio:
        if p["tipo"] == "venta":
            usd = btc * precio
        else:
            btc = usd / precio
    return Accion(p["tipo"], p["titulo"], usd, btc, p["motivo"], id=pid)


def para_recordar(hoy: dt.date, estado: dict, cada_dias: int) -> tuple[list[str], list[str]]:
    """Devuelve (ids a recordar hoy, avisos de vencidas). Las vencidas se borran."""
    pend = estado.get("pendientes", {})
    recordar, vencidas = [], []
    for pid, p in list(pend.items()):
        if hoy > dt.date.fromisoformat(p["vence"]):
            vencidas.append(f"{p['titulo']} del {_f(p['creada'])} venció sin confirmar. "
                            "Si la hiciste, registrala con /ajustar.")
            del pend[pid]
        elif (hoy - dt.date.fromisoformat(p["ultimo_aviso"])).days >= cada_dias:
            p["ultimo_aviso"], p["avisos"] = hoy.isoformat(), p["avisos"] + 1
            recordar.append(pid)
    return recordar, vencidas


def confirmar(pid: str, estado: dict, aporte: float, usd: float | None = None, btc: float | None = None,
              origen: str = "telegram", hoy: dt.date | None = None) -> str:
    """Marca como hecha una pendiente (con los montos reales si se informan) y la aplica al estado."""
    pid = pid.upper()
    p = estado.get("pendientes", {}).pop(pid, None)
    if p is None:
        return f"No encontré la acción {pid} pendiente (¿ya la marcaste o venció?)."
    if usd is not None and btc is None:
        btc = p["btc"] * usd / p["usd"] if p["usd"] else 0.0
    if btc is not None and usd is None:
        usd = p["usd"] * btc / p["btc"] if p["btc"] else 0.0
    a = Accion(p["tipo"], p["titulo"], usd if usd is not None else p["usd"], btc if btc is not None else p["btc"], id=pid)
    aplicar([a], estado, aporte, hoy or dt.date.today(), origen)
    return (f"✅ Registrado: {p['titulo']} — USD {a.usd:,.0f} ≈ {a.btc:.6f} BTC. "
            f"Ahora tenés {estado['btc']:.6f} BTC y USD {estado['usdc']:,.0f} en USDC.")


def descartar(pid: str, estado: dict) -> str:
    p = estado.get("pendientes", {}).pop(pid.upper(), None)
    if p is None:
        return f"No encontré la acción {pid.upper()} pendiente."
    return f"Anotado: no hiciste «{p['titulo']}». No te la vuelvo a recordar."


def interpretar(texto: str) -> tuple[str, str, float | None, float | None] | None:
    """Lee 'HECHO V250310 usd=1500 btc=0.0186' o 'NO V250310' (de un asunto o cuerpo de mail)."""
    m = PATRON_ID.search(texto)
    if not m:
        return None
    verbo = "no" if re.search(r"\bNO\b", texto[:m.start()], re.I) else "hecho"
    usd = re.search(r"usd\s*[=:]\s*([\d.,]+)", texto, re.I)
    btc = re.search(r"btc\s*[=:]\s*([\d.,]+)", texto, re.I)
    return verbo, m.group(1).upper(), _num(usd.group(1)) if usd else None, _num(btc.group(1), miles=False) if btc else None


def _num(s: str, miles: bool = True) -> float:
    # acepta 1.500,50 / 1500.5 / 0,0186
    s = s.strip().rstrip(".,")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif miles and s.count(".") == 1 and len(s.split(".")[1]) == 3 and float(s) >= 1:
        s = s.replace(".", "")  # 1.500 → 1500
    return float(s)


def _f(iso: str) -> str:
    return dt.date.fromisoformat(iso).strftime("%d/%m")
