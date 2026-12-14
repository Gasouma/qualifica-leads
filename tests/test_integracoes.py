import json

import httpx

from app import integracoes as ig

LEAD = {"id": 7, "criado_em": "2026-12-14T10:00:00+00:00", "nome": "Ana", "empresa": "Metal SA", "segmento": "indústria",
        "cidade": "Contagem", "conta_luz": 20000.0, "prazo_meses": 1, "papel_decisao": "decide_sozinho", "imovel": "proprio",
        "contato": "ana@exemplo.com", "nota": 100, "faixa": "quente", "status": "qualificado", "contato_agendado": None,
        "canal_contato": None}


def mock(monkeypatch, status=200):
    chamadas = []
    monkeypatch.setattr(ig, "_transport", httpx.MockTransport(lambda r: chamadas.append(r) or httpx.Response(status, json={})))
    return chamadas


def test_sem_variaveis_nada_acontece(monkeypatch):
    chamadas = mock(monkeypatch)
    assert not (ig.enviar_telegram("x") or ig.enviar_google_sheets(LEAD) or ig.enviar_airtable(LEAD))
    ig.disparar(LEAD, True)
    assert chamadas == []


def test_google_sheets_envia_json_com_id(monkeypatch):
    monkeypatch.setenv("GOOGLE_SHEETS_WEBHOOK_URL", "https://script.google.com/macros/s/ABC/exec")
    chamadas = mock(monkeypatch)
    assert ig.enviar_google_sheets(LEAD)
    corpo = json.loads(chamadas[0].content)
    assert corpo["ID"] == 7 and corpo["Faixa"] == "quente" and corpo["Nota"] == 100


def test_airtable_faz_upsert_pelo_id(monkeypatch):
    for k, v in (("AIRTABLE_TOKEN", "pat123"), ("AIRTABLE_BASE_ID", "appX"), ("AIRTABLE_TABELA", "Leads Solar")):
        monkeypatch.setenv(k, v)
    chamadas = mock(monkeypatch)
    assert ig.enviar_airtable(LEAD)
    r = chamadas[0]
    assert r.method == "PATCH" and r.url.raw_path == b"/v0/appX/Leads%20Solar" and r.headers["authorization"] == "Bearer pat123"
    assert json.loads(r.content)["performUpsert"]["fieldsToMergeOn"] == ["ID"]


def test_falha_de_integracao_nao_levanta_erro(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    mock(monkeypatch, status=500)
    assert ig.enviar_telegram("oi") is False


def test_aviso_telegram_tem_o_essencial():
    t = ig.montar_aviso({**LEAD, "contato_agendado": "amanhã", "canal_contato": "whatsapp"})
    assert "QUENTE" in t and "100/100" in t and "R$ 20.000/mês" in t and "ana@exemplo.com" in t and "amanhã" in t
