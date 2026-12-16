"""Envío de notificaciones: Telegram (celular) y mail (SMTP).

Variables de entorno (secretos de GitHub):
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, EMAIL_TO
"""
from __future__ import annotations

import datetime as dt
import email as email_lib
import imaplib
import os
import re
import smtplib
import ssl
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.header import decode_header, make_header
from email.mime.text import MIMEText
from email.utils import parseaddr

import requests

TG = "https://api.telegram.org/bot{token}/{metodo}"


def telegram_activo() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


def email_activo() -> bool:
    return all(os.getenv(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"))


def enviar_telegram(html_msg: str, botones: list | None = None) -> None:
    token, chat = os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    trozos = [html_msg[i:i + 3900] for i in range(0, len(html_msg), 3900)] or [""]  # límite: 4096
    for n, t in enumerate(trozos):
        cuerpo = {"chat_id": chat, "text": t, "parse_mode": "HTML", "disable_web_page_preview": True}
        if botones and n == len(trozos) - 1:
            cuerpo["reply_markup"] = {"inline_keyboard": botones}
        r = requests.post(TG.format(token=token, metodo="sendMessage"), json=cuerpo, timeout=30)
        r.raise_for_status()


def leer_comandos(offset: int) -> tuple[list[str], int]:
    """Mensajes y botones nuevos de tu chat. Los botones se traducen a /hecho ID, /no ID o /revisado CLAVE."""
    token, chat = os.environ["TELEGRAM_BOT_TOKEN"], str(os.environ["TELEGRAM_CHAT_ID"])
    r = requests.get(TG.format(token=token, metodo="getUpdates"), params={"offset": offset + 1, "timeout": 0}, timeout=30)
    r.raise_for_status()
    textos, ultimo = [], offset
    for u in r.json().get("result", []):
        ultimo = max(ultimo, u["update_id"])
        m = u.get("message") or {}
        if str(m.get("chat", {}).get("id")) == chat and m.get("text"):
            textos.append(m["text"].strip())
        cb = u.get("callback_query") or {}
        if str(cb.get("message", {}).get("chat", {}).get("id")) == chat and ":" in cb.get("data", ""):
            verbo, pid = cb["data"].split(":", 1)
            textos.append(f"/{ {'ok': 'hecho', 'rev': 'revisado', 'tope': 'tope', 'cal': 'calendario'}.get(verbo, 'no')} {pid}")
    return textos, ultimo


def leer_confirmaciones_mail(vistos: list[str], dias: int = 14) -> list[tuple[str, str]]:
    """Mails con asunto '[BTC] HECHO <id>', '[BTC] NO <id>' o '[BTC] REVISADO <clave>' enviados desde tu dirección.

    Busca en la bandeja de entrada y en Enviados (si te escribís a vos mismo, Gmail lo guarda ahí).
    Devuelve [(message-id, asunto + cuerpo)] de los que todavía no se procesaron.
    """
    usuario = os.environ["SMTP_USER"]
    host = os.getenv("IMAP_HOST") or os.environ["SMTP_HOST"].replace("smtp", "imap", 1)
    permitidos = {usuario.lower(), os.environ["EMAIL_TO"].lower()}
    salida, vistos = [], set(vistos)
    with imaplib.IMAP4_SSL(host) as im:
        im.login(usuario, os.environ["SMTP_PASS"])
        carpetas = ["INBOX"]
        _, lista = im.list()
        for linea in lista or []:
            linea = linea.decode(errors="ignore")
            if "\\Sent" in linea:
                carpetas.append(re.findall(r'"([^"]+)"\s*$', linea)[-1] if '"' in linea else linea.split()[-1])
        desde = (dt.date.today() - dt.timedelta(days=dias)).strftime("%d-%b-%Y")
        for carpeta in carpetas:
            if im.select(f'"{carpeta}"', readonly=True)[0] != "OK":
                continue
            _, ids = im.search(None, "SINCE", desde, "SUBJECT", '"[BTC]"')
            for num in (ids[0].split() if ids and ids[0] else []):
                _, datos = im.fetch(num, "(RFC822)")
                msg = email_lib.message_from_bytes(datos[0][1])
                mid = msg.get("Message-ID", f"{carpeta}-{num.decode()}")
                if mid in vistos or parseaddr(msg.get("From", ""))[1].lower() not in permitidos:
                    continue
                asunto = str(make_header(decode_header(msg.get("Subject", ""))))
                if not re.search(r"\[BTC\]\s*(HECHO|NO|REVISADO|TOPE|CALENDARIO)\b", asunto, re.I):
                    continue
                cuerpo = ""
                for parte in msg.walk():
                    if parte.get_content_type() == "text/plain":
                        cuerpo = parte.get_payload(decode=True).decode(parte.get_content_charset() or "utf-8", "ignore")
                        break
                vistos.add(mid)
                salida.append((mid, asunto + "\n" + cuerpo.split("\n>")[0]))
    return salida


def responder(texto: str, cfg: dict) -> None:
    """Respuesta corta a un comando o confirmación: por Telegram si está, si no por mail."""
    if cfg["notificaciones"].get("telegram") and telegram_activo():
        enviar_telegram(texto)
    elif email_activo():
        limpio = re.sub(r"<[^>]+>", "", texto)
        enviar_email("BTC: " + limpio[:60], texto.replace("\n", "<br>"), limpio)


def enviar_documento(ruta: str, texto: str = "") -> None:
    """Manda un archivo por Telegram (el panel)."""
    token, chat = os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    with open(ruta, "rb") as f:
        r = requests.post(TG.format(token=token, metodo="sendDocument"),
                          data={"chat_id": chat, "caption": texto[:1000]},
                          files={"document": (os.path.basename(ruta), f, "text/html")}, timeout=60)
    r.raise_for_status()


def enviar_email(asunto: str, html_msg: str, texto: str, email_html: str | None = None,
                 adjunto: str | None = None) -> None:
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(texto, "plain", "utf-8"))
    if email_html is None:
        cuerpo = html_msg.replace("\n", "<br>")
        email_html = f"<div style='font-family:Arial,sans-serif;font-size:15px;line-height:1.5'>{cuerpo}</div>"
    alt.attach(MIMEText(email_html, "html", "utf-8"))
    if adjunto:
        msg = MIMEMultipart("mixed")
        msg.attach(alt)
        with open(adjunto, "rb") as f:
            parte = MIMEApplication(f.read(), _subtype="html")
        parte.add_header("Content-Disposition", "attachment", filename=os.path.basename(adjunto))
        msg.attach(parte)
    else:
        msg = alt
    msg["Subject"], msg["From"], msg["To"] = asunto, os.environ["SMTP_USER"], os.environ["EMAIL_TO"]
    host, port = os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context()) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        s.send_message(msg)


CANALES: dict[str, tuple[bool, str]] = {}   # resultado del último envío por canal (para el health check)


def enviar(asunto: str, html_msg: str, texto: str, cfg: dict, email_html: str | None = None,
           botones: list | None = None, adjunto: str | None = None) -> list[str]:
    """Envía por los canales configurados. Si un canal falla, sigue con el otro. Devuelve los canales que funcionaron."""
    usados = []
    if cfg["notificaciones"].get("telegram") and telegram_activo():
        try:
            enviar_telegram(html_msg, botones)
            if adjunto:
                enviar_documento(adjunto, "Panel: resumen, gráficos y simulador. Abrilo en el navegador.")
            usados.append("telegram")
            CANALES["telegram"] = (True, "")
        except Exception as ex:  # noqa: BLE001
            CANALES["telegram"] = (False, str(ex))
    if cfg["notificaciones"].get("email") and email_activo():
        try:
            enviar_email(asunto, html_msg, texto, email_html, adjunto)
            usados.append("email")
            CANALES["email"] = (True, "")
        except Exception as ex:  # noqa: BLE001
            CANALES["email"] = (False, str(ex))
    return usados
