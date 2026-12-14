import io
import json

import httpx
from openpyxl import load_workbook

from app import integracoes


def conversar(cliente, msg):
    r = cliente.post("/api/chat", json={"mensagem": msg})
    assert r.status_code == 200, r.text
    return r.json()


def leads(cliente, **params):
    return cliente.get("/api/crm/leads", params=params).json()


def test_health_e_paginas(cliente):
    assert cliente.get("/health").json()["status"] == "ok"
    r = cliente.get("/")
    assert r.status_code == 200 and "Solar Prisma" in r.text and "fictícia" in r.text and "wa.me/5527999941688" in r.text
    r = cliente.get("/crm")
    assert r.status_code == 200 and "CRM" in r.text and "wa.me/5527999941688" in r.text


def test_conversa_completa_ate_lead_quente_e_agendamento(cliente):
    r = conversar(cliente, "Oi")
    assert "Prisma" in r["resposta"] and not r["eventos"]
    r = conversar(cliente, "Meu nome é Helena Duarte e a empresa é Metalúrgica Vale Aço")
    assert r["eventos"][0]["tool"] == "registrar_dados" and "Anotado, Helena" in r["resposta"]
    r = conversar(cliente, "Somos do segmento de indústria metalúrgica e ficamos em Contagem")
    assert "conta de luz" in r["resposta"]
    r = conversar(cliente, "A conta de luz é de R$ 24.500 por mês")
    r = conversar(cliente, "Queremos fechar em 1 mês, eu decido sozinha e o galpão é próprio")
    assert "contato" in r["resposta"].lower()
    r = conversar(cliente, "Meu e-mail é helena@exemplo.com.br")
    # últimas ferramentas: registrar_dados e calcular_pontuacao (nota pelas regras)
    assert [e["tool"] for e in r["eventos"]] == ["registrar_dados", "calcular_pontuacao"]
    calc = r["eventos"][-1]
    assert calc["nota"] == 100 and calc["faixa"] == "quente" and calc["quente_novo"] is True
    assert "nota" not in r["resposta"].lower() and "quente" not in r["resposta"].lower()
    r = conversar(cliente, "Pode ser amanhã de manhã por WhatsApp")
    assert r["eventos"][0]["tool"] == "agendar_contato" and "Combinado" in r["resposta"]
    assert r["eventos"][0]["quente_novo"] is False  # aviso só uma vez

    painel = leads(cliente)
    assert len(painel["leads"]) == 1
    l = painel["leads"][0]
    assert l["empresa"] == "Metalúrgica Vale Aço" and l["cidade"] == "Contagem" and l["conta_luz"] == 24500
    assert l["status"] == "agendado" and l["faixa"] == "quente" and "sessao" not in l
    assert l["contato"] != "helena@exemplo.com.br" and "*" in l["contato"]  # mascarado no demo
    assert painel["funil"]["quentes"] == 1 and painel["funil"]["agendados"] == 1


def test_resposta_curta_preenche_o_campo_perguntado(cliente):
    conversar(cliente, "Meu nome é Pedro")
    r = conversar(cliente, "Mercadinho Estrela")  # resposta à pergunta da empresa
    assert r["eventos"][0]["tool"] == "registrar_dados"
    assert leads(cliente)["leads"][0]["empresa"] == "Mercadinho Estrela"


def test_cpf_nao_e_aceito(cliente):
    conversar(cliente, "Meu nome é Pedro")
    r = conversar(cliente, "meu cpf é 123.456.789-09")
    assert "CPF" in r["resposta"] and "123.456.789-09" not in json.dumps(leads(cliente))


def test_apagar_meus_dados(cliente):
    conversar(cliente, "Meu nome é Pedro e a empresa é Loja Sol")
    assert len(leads(cliente)["leads"]) == 1
    r = cliente.post("/api/apagar")
    assert r.json()["apagado"] is True
    assert leads(cliente)["leads"] == []
    r = conversar(cliente, "oi")  # histórico zerado: recomeça a conversa
    assert "Prisma" in r["resposta"]
    assert cliente.post("/api/apagar").json()["apagado"] is False


def test_pedido_de_apagar_na_conversa_aponta_para_o_botao(cliente):
    assert "Apagar meus dados" in conversar(cliente, "quero apagar meus dados")["resposta"]


def test_conversas_diferentes_ficam_separadas(cliente):
    from fastapi.testclient import TestClient
    from app.main import criar_app
    outro = TestClient(criar_app())
    conversar(cliente, "Meu nome é Ana")
    outro.post("/api/chat", json={"mensagem": "Meu nome é Bia"})
    nomes = sorted(l["nome"] for l in leads(cliente)["leads"])
    assert nomes == ["Ana", "Bia"]


def test_validacao_do_chat(cliente):
    assert cliente.post("/api/chat", json={"mensagem": "  "}).status_code == 400
    assert cliente.post("/api/chat", content=b"\xff\xfe").status_code == 400
    assert cliente.post("/api/chat", json={"mensagem": "x" * 501}).status_code == 413


def test_rate_limit(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_MAX", "2")
    from fastapi.testclient import TestClient
    from app.main import criar_app
    c = TestClient(criar_app())
    codigos = [c.post("/api/chat", json={"mensagem": "oi"}).status_code for _ in range(3)]
    assert codigos == [200, 200, 429]


def test_exportacao_excel_e_csv_pela_api(cliente, monkeypatch):
    conversar(cliente, "Meu nome é Ana e a empresa é Loja Sol")
    r = cliente.get("/api/crm/exportar?formato=xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"] and "attachment" in r.headers["content-disposition"]
    ws = load_workbook(io.BytesIO(r.content))["Leads"]
    assert ws.max_row == 2 and ws["C2"].value == "Ana"
    r = cliente.get("/api/crm/exportar?formato=csv&busca=sol")
    assert r.status_code == 200 and "Loja Sol" in r.content.decode("utf-8-sig")
    assert cliente.get("/api/crm/exportar?formato=pdf").status_code == 400


def test_seed_aparece_no_painel(monkeypatch):
    monkeypatch.setenv("SEED", "1")
    from fastapi.testclient import TestClient
    from app.main import criar_app
    c = TestClient(criar_app())
    d = c.get("/api/crm/leads", params={"limite": 100}).json()
    assert len(d["leads"]) == 15 and d["funil"]["conversas"] == 15
    assert len(c.get("/api/crm/leads", params={"faixa": "quente"}).json()["leads"]) == d["funil"]["quentes"]


def test_telegram_so_para_lead_quente_e_so_uma_vez(cliente, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setenv("INTEGRACOES_SINCRONAS", "1")
    chamadas = []
    monkeypatch.setattr(integracoes, "_transport", httpx.MockTransport(lambda req: chamadas.append(req) or httpx.Response(200, json={"ok": True})))
    for msg in ["Meu nome é Helena Duarte e a empresa é Metal Vale", "Somos de indústria metalúrgica e ficamos em Contagem",
                "A conta de luz é R$ 24.500", "Queremos fechar em 1 mês, eu decido sozinha e o imóvel é próprio",
                "Meu e-mail é helena@exemplo.com.br", "amanhã de manhã por whatsapp"]:
        conversar(cliente, msg)
    assert len(chamadas) == 1
    assert chamadas[0].url.path == "/bottok/sendMessage"
    corpo = json.loads(chamadas[0].content)
    assert corpo["chat_id"] == "42" and "QUENTE" in corpo["text"] and "Metal Vale" in corpo["text"]
