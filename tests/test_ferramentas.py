import pytest

from app.agente import Agente
from app.crm import ErroCRM, normalizar
from app.llm import FakeLLM


@pytest.fixture
def ag(crm):
    return Agente(FakeLLM(), crm)


def test_registrar_dados_cria_lead_e_informa_o_que_falta(ag, crm):
    res, ev = ag.executar("registrar_dados", {"nome": "Ana Lima", "empresa": "Fábrica X"}, "s1")
    assert res["registrado"] and res["coletado"] == {"nome": "Ana Lima", "empresa": "Fábrica X"}
    assert "conta_luz" in res["faltam"] and "nome" not in res["faltam"]
    assert ev["tool"] == "registrar_dados" and ev["faixa"] == "frio"
    assert crm.contar() == 1


def test_registrar_dados_acumula_na_mesma_sessao(ag, crm):
    ag.executar("registrar_dados", {"nome": "Ana"}, "s1")
    ag.executar("registrar_dados", {"conta_luz_mensal": 12000}, "s1")
    ag.executar("registrar_dados", {"nome": "Ana"}, "s2")
    assert crm.contar() == 2
    assert crm.por_sessao("s1")["conta_luz"] == 12000 and crm.por_sessao("s1")["nome"] == "Ana"


def test_registrar_dados_invalidos_nao_gravam_mas_validos_sim(ag, crm):
    res, _ = ag.executar("registrar_dados", {"nome": "Ana", "papel_decisao": "chefe", "prazo_meses": "logo"}, "s1")
    assert res["registrado"] and len(res["nao_registrado"]) == 2
    assert crm.por_sessao("s1")["nome"] == "Ana" and crm.por_sessao("s1")["papel_decisao"] is None


def test_registrar_sem_nenhum_dado_valido_da_erro(ag, crm):
    res, ev = ag.executar("registrar_dados", {"prazo_meses": 9999}, "s1")
    assert "erro" in res and ev is None and crm.contar() == 0


@pytest.mark.parametrize("valor", ["123.456.789-09", "12345678909", "12.345.678/0001-95"])
def test_cpf_e_cnpj_sao_recusados(valor):
    with pytest.raises(ErroCRM, match="CPF"):
        normalizar({"contato": valor})


@pytest.mark.parametrize("valor,esperado", [("(27) 99994-1688", "(27) 99994-1688"), ("27999941688", "(27) 99994-1688"),
                                            ("1133334444", "(11) 3333-4444"), ("Fulano@Exemplo.com", "fulano@exemplo.com")])
def test_contato_valido_e_normalizado(valor, esperado):
    assert normalizar({"contato": valor})["contato"] == esperado


@pytest.mark.parametrize("valor,esperado", [(8500, 8500), ("R$ 12.000,50", 12000.5), ("12 mil", 12000), ("8.500", 8500), ("3500,00", 3500)])
def test_conta_de_luz_aceita_formatos(valor, esperado):
    assert normalizar({"conta_luz": valor})["conta_luz"] == esperado


@pytest.mark.parametrize("valor", [0, -5, "muito", True, 10**9])
def test_conta_de_luz_invalida(valor):
    with pytest.raises(ErroCRM):
        normalizar({"conta_luz": valor})


def test_calcular_pontuacao_vem_das_regras_e_avisa_so_uma_vez(ag, crm):
    ag.executar("registrar_dados", {"nome": "Ana", "empresa": "Metal SA", "segmento": "indústria", "cidade": "Contagem",
                                    "conta_luz_mensal": 20000, "prazo_meses": 1, "papel_decisao": "decide_sozinho",
                                    "imovel": "proprio", "contato": "ana@exemplo.com"}, "s1")
    res, ev = ag.executar("calcular_pontuacao", {}, "s1")
    assert res["nota"] == 100 and res["faixa"] == "quente" and ev["quente_novo"] is True
    assert {i["criterio"] for i in res["itens"]} == {"Orçamento", "Autoridade", "Necessidade", "Prazo"}
    _, ev2 = ag.executar("calcular_pontuacao", {}, "s1")
    assert ev2["quente_novo"] is False


def test_calcular_sem_lead_da_erro(ag):
    res, ev = ag.executar("calcular_pontuacao", {}, "vazio")
    assert "erro" in res and ev is None


def test_agendar_contato(ag, crm):
    res, _ = ag.executar("agendar_contato", {"quando": "amanhã", "canal": "whatsapp"}, "s1")
    assert "erro" in res  # sem lead
    ag.executar("registrar_dados", {"nome": "Ana"}, "s1")
    res, _ = ag.executar("agendar_contato", {"quando": "amanhã", "canal": "whatsapp"}, "s1")
    assert "erro" in res  # sem contato
    ag.executar("registrar_dados", {"contato": "ana@exemplo.com"}, "s1")
    res, ev = ag.executar("agendar_contato", {"quando": "amanhã de manhã", "canal": "whatsapp"}, "s1")
    assert res["agendado"] and ev["status"] == "agendado"
    assert crm.por_sessao("s1")["contato_agendado"] == "amanhã de manhã"
    res, _ = ag.executar("agendar_contato", {"quando": "x", "canal": "pombo"}, "s1")
    assert "erro" in res


def test_ferramenta_desconhecida(ag):
    assert "erro" in ag.executar("apagar_tudo", {}, "s1")[0]


def test_nota_nao_pode_ser_definida_pelo_llm(ag, crm):
    ag.executar("registrar_dados", {"nome": "Ana", "nota": 100, "faixa": "quente"}, "s1")
    assert crm.por_sessao("s1")["nota"] == 0 and crm.por_sessao("s1")["faixa"] == "frio"
