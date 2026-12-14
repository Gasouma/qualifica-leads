import hashlib
import hmac
import json

import httpx

from app import whatsapp as wa


def assinar(corpo: bytes, segredo="segredo-teste") -> dict:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest(),
            "Content-Type": "application/json"}


def payload(msg_id="wamid.1", texto="Meu nome é Carla e a empresa é Padaria Sol"):
    return {"entry": [{"changes": [{"value": {"messages": [
        {"id": msg_id, "from": "5511999998888", "type": "text", "text": {"body": texto}}]}}]}]}


def test_verificacao_e_assinatura(cliente):
    ok = cliente.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "token-teste", "hub.challenge": "777"})
    assert ok.status_code == 200 and ok.text == "777"
    corpo = json.dumps(payload()).encode()
    assert cliente.post("/webhook/whatsapp", content=corpo).status_code == 403
    assert cliente.post("/webhook/whatsapp", content=corpo, headers=assinar(corpo, "outro")).status_code == 403


def test_mensagem_vira_lead_com_canal_whatsapp_e_resposta_uma_vez(cliente, monkeypatch):
    chamadas = []
    monkeypatch.setattr(wa, "_transport", httpx.MockTransport(lambda r: chamadas.append(r) or httpx.Response(200, json={})))
    corpo = json.dumps(payload()).encode()
    for _ in range(2):  # reenvio da Meta: o mesmo id é ignorado
        assert cliente.post("/webhook/whatsapp", content=corpo, headers=assinar(corpo)).status_code == 200
    assert len(chamadas) == 1
    enviado = json.loads(chamadas[0].content)
    assert enviado["to"] == "5511999998888" and "Anotado" in enviado["text"]["body"]
    l = cliente.get("/api/crm/leads").json()["leads"][0]
    assert l["canal"] == "whatsapp" and l["empresa"] == "Padaria Sol"
