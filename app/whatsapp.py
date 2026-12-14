"""Integração com a WhatsApp Cloud API (Meta): assinatura, extração de mensagens e envio."""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import threading
import time

import httpx

log = logging.getLogger("whatsapp")
_transport: httpx.BaseTransport | None = None  # permite injetar um transporte falso nos testes


def assinatura_valida(corpo: bytes, cabecalho: str | None) -> bool:
    """Confere X-Hub-Signature-256 (HMAC-SHA256 do corpo com o App Secret)."""
    segredo = os.getenv("WHATSAPP_APP_SECRET")
    if not segredo or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecalho[len("sha256="):])


def extrair_mensagens(payload: dict) -> list[dict]:
    """Devolve [{id, telefone, tipo, texto}] de um payload de webhook."""
    out = []
    for entrada in payload.get("entry", []):
        for mudanca in entrada.get("changes", []):
            for m in mudanca.get("value", {}).get("messages", []) or []:
                out.append({"id": m.get("id", ""), "telefone": m.get("from", ""), "tipo": m.get("type", ""),
                            "texto": (m.get("text") or {}).get("body", "")})
    return out


class MensagensVistas:
    """Idempotência: a Meta reenvia webhooks; ignoramos ids já processados (TTL de 1 hora)."""

    def __init__(self, ttl_s: int = 3600):
        self.ttl, self._d, self._lock = ttl_s, {}, threading.Lock()

    def nova(self, msg_id: str) -> bool:
        agora = time.monotonic()
        with self._lock:
            if len(self._d) > 5000:
                self._d = {k: v for k, v in self._d.items() if agora - v < self.ttl}
            if msg_id in self._d and agora - self._d[msg_id] < self.ttl:
                return False
            self._d[msg_id] = agora
            return True


def enviar_texto(telefone: str, texto: str) -> bool:
    token, phone_id = os.getenv("WHATSAPP_TOKEN"), os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    if not token or not phone_id:
        log.error("WHATSAPP_TOKEN/WHATSAPP_PHONE_NUMBER_ID não configurados; resposta não enviada.")
        return False
    versao = (os.getenv("WHATSAPP_GRAPH_VERSION") or "23.0").lstrip("v")
    url = f"https://graph.facebook.com/v{versao}/{phone_id}/messages"
    corpo = {"messaging_product": "whatsapp", "to": telefone, "type": "text", "text": {"body": texto[:4000]}}
    try:
        with httpx.Client(transport=_transport, timeout=15) as c:
            r = c.post(url, json=corpo, headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.error("Falha ao enviar para o WhatsApp: %s", e)
        return False
