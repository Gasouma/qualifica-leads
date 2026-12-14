import pytest

from app.pontuacao import classificar_segmento, faixa_da_nota, pontuar

IDEAL = {"conta_luz": 20000, "papel_decisao": "decide_sozinho", "segmento": "indústria têxtil", "imovel": "proprio",
         "prazo_meses": 1, "contato": "a@b.com"}


def pontos(r):
    return {i.criterio: i.pontos for i in r.itens}


def test_vazio_e_frio_com_zero():
    r = pontuar({})
    assert r.nota == 0 and r.faixa == "frio"
    assert all(i.pontos == 0 for i in r.itens)


def test_lead_ideal_da_100_e_quente():
    r = pontuar(IDEAL)
    assert r.nota == 100 and r.faixa == "quente"
    assert pontos(r) == {"Orçamento": 30, "Autoridade": 25, "Necessidade": 25, "Prazo": 20}


@pytest.mark.parametrize("conta,esperado", [(0, 0), (-50, 0), (999.99, 0), (1000, 10), (2999.99, 10),
                                            (3000, 20), (7999.99, 20), (8000, 30), (1e6, 30)])
def test_faixas_de_conta_de_luz(conta, esperado):
    assert pontos(pontuar({"conta_luz": conta}))["Orçamento"] == esperado


@pytest.mark.parametrize("meses,esperado", [(0, 20), (1, 20), (2, 16), (3, 16), (4, 10), (6, 10), (7, 5), (12, 5), (13, 0), (24, 0), (-1, 0)])
def test_faixas_de_prazo(meses, esperado):
    assert pontos(pontuar({"prazo_meses": meses}))["Prazo"] == esperado


def test_prazo_nao_informado_vale_zero_mas_prazo_zero_vale_20():
    assert pontos(pontuar({}))["Prazo"] == 0
    assert pontos(pontuar({"prazo_meses": 0}))["Prazo"] == 20


@pytest.mark.parametrize("papel,esperado", [("decide_sozinho", 25), ("decide_com_outros", 18), ("influencia", 10),
                                            ("sem_influencia", 2), ("outro", 0), (None, 0)])
def test_autoridade(papel, esperado):
    assert pontos(pontuar({"papel_decisao": papel}))["Autoridade"] == esperado


def test_necessidade_segmento_e_imovel():
    assert pontos(pontuar({"segmento": "supermercado", "imovel": "proprio"}))["Necessidade"] == 25
    assert pontos(pontuar({"segmento": "escritório de advocacia", "imovel": "alugado"}))["Necessidade"] == 11
    assert pontos(pontuar({"segmento": "  "}))["Necessidade"] == 0
    assert pontos(pontuar({"imovel": "proprio"}))["Necessidade"] == 10


def test_faixas_nos_limites():
    assert [faixa_da_nota(n) for n in (0, 39, 40, 69, 70, 100)] == ["frio", "frio", "morno", "morno", "quente", "quente"]


def test_sem_contato_limita_em_69():
    sem = {k: v for k, v in IDEAL.items() if k != "contato"}
    r = pontuar(sem)
    assert r.nota == 69 and r.faixa == "morno" and r.observacoes
    assert pontuar({**sem, "contato": "abc"}).nota == 69          # contato inválido também não vale
    assert pontuar({**sem, "contato": "(11) 99999-8888"}).nota == 100


def test_nota_sem_contato_abaixo_do_teto_nao_muda():
    assert pontuar({"conta_luz": 5000}).nota == 20 and not pontuar({"conta_luz": 5000}).observacoes


def test_todo_item_tem_motivo_e_soma_bate():
    r = pontuar({"conta_luz": 5000, "papel_decisao": "influencia", "segmento": "hotel", "prazo_meses": 5})
    assert all(i.motivo for i in r.itens)
    assert r.nota == sum(i.pontos for i in r.itens)
    assert "Orçamento 20/30" in r.resumo_motivos()


def test_entradas_estranhas_nao_quebram():
    r = pontuar({"conta_luz": "muito", "prazo_meses": "logo", "papel_decisao": 5, "segmento": 123})
    assert r.nota == 8 + 0  # segmento "123" conta como fora da lista prioritária


def test_deterministico():
    assert pontuar(IDEAL).como_dict() == pontuar(dict(IDEAL)).como_dict()


def test_classificar_segmento():
    assert classificar_segmento("Indústria de plásticos") == "industria"
    assert classificar_segmento("Frigorífico") in ("varejo_alimentar", "industria")
    assert classificar_segmento("consultoria") is None
