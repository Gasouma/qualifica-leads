import io
from datetime import timedelta

from openpyxl import load_workbook

from app import crm as crm_mod
from app.crm import CRM, mascarar_contato, semear

DADOS = {"nome": "Ana", "empresa": "Metal SA", "segmento": "indústria", "cidade": "Contagem", "conta_luz": 20000,
         "prazo_meses": 1, "papel_decisao": "decide_sozinho", "imovel": "proprio", "contato": "ana@exemplo.com"}


def test_status_muda_quando_dados_completos(crm):
    l = crm.registrar("a", {"nome": "Ana"})
    assert l["status"] == "novo"
    l = crm.registrar("a", {k: v for k, v in DADOS.items() if k != "nome"})
    assert l["status"] == "qualificado" and l["nota"] == 100 and l["faixa"] == "quente"
    assert crm.agendar_contato("a", "amanhã", "telefone")["status"] == "agendado"
    assert crm.registrar("a", {"cidade": "Betim"})["status"] == "agendado"  # não regride


def test_funil_e_filtros(crm):
    crm.registrar("a", DADOS)
    crm.registrar("b", {"nome": "Beto", "empresa": "Loja", "conta_luz": 500})
    f = crm.funil()
    assert f["conversas"] == 2 and f["qualificados"] == 1 and f["quentes"] == 1 and f["frios"] == 1
    assert [l["nome"] for l in crm.listar(faixa="quente")] == ["Ana"]
    assert [l["nome"] for l in crm.listar(busca="loja")] == ["Beto"]
    assert len(crm.listar(status="novo")) == 1
    assert crm.listar(faixa="invalida") and len(crm.listar()) == 2


def test_apagar_por_sessao(crm):
    crm.registrar("a", DADOS)
    assert crm.apagar_por_sessao("a") is True and crm.contar() == 0
    assert crm.apagar_por_sessao("a") is False


def test_purga_apaga_visitantes_antigos_e_preserva_exemplos(crm):
    semear(crm)
    crm.registrar("a", DADOS)
    antigo = (crm_mod.agora() - timedelta(hours=30)).isoformat(timespec="seconds")
    crm._db.execute("UPDATE leads SET criado_em=? WHERE sessao='a'", (antigo,))
    crm._db.commit()
    assert crm.purgar_expirados(24) == 1
    assert crm.por_sessao("a") is None and crm.contar() == 15


def test_seed_cria_15_leads_variados_e_so_uma_vez(crm):
    assert semear(crm) == 15 and semear(crm) == 0
    f = crm.funil()
    assert f["quentes"] >= 3 and f["mornos"] >= 3 and f["frios"] >= 3 and f["agendados"] >= 2
    assert all(l["exemplo"] for l in crm.listar())
    assert all((l["contato"] or "exemplo.com.br").endswith("exemplo.com.br") or "90000" in l["contato"] for l in crm.listar())


def test_mascara():
    assert mascarar_contato("ana@exemplo.com") == "a**@exemplo.com"
    assert mascarar_contato("(27) 99994-1688") == "(**) *****-1688"
    assert mascarar_contato(None) == ""


def test_exporta_xlsx_com_funil_e_mascara(crm):
    semear(crm)
    wb = load_workbook(io.BytesIO(crm.exportar_xlsx(crm.listar())))
    ws = wb["Leads"]
    assert ws.max_row == 16 and ws["A1"].value == "ID" and ws["C1"].value == "Nome"
    cab = [c.value for c in ws[1]]
    assert "Motivo da nota" in cab
    linha = {cab[i]: c.value for i, c in enumerate(ws[2])}
    assert "Orçamento" in linha["Motivo da nota"] and "*" in str(linha["Contato"])
    assert wb["Funil"]["A2"].value == "Conversas" and wb["Funil"]["B2"].value == 15


def test_exporta_sem_mascara_e_csv(crm):
    crm.registrar("a", DADOS)
    wb = load_workbook(io.BytesIO(crm.exportar_xlsx(crm.listar(), mascarar=False)))
    assert "ana@exemplo.com" in [c.value for c in wb["Leads"][2]]
    csv = crm.exportar_csv(crm.listar(), mascarar=False).decode("utf-8-sig")
    linhas = csv.strip().splitlines()
    assert linhas[0].startswith("ID;Criado em;Nome") and "ana@exemplo.com" in linhas[1] and "quente" in linhas[1]
