"""Pontuação BANT simplificada, 100% por regras (sem LLM): a nota é sempre reproduzível e explicável.

Critérios (soma máxima = 100):
  Orçamento   0-30  conta de luz média mensal (quanto maior, mais viável a usina)
  Autoridade  0-25  quem decide a compra
  Necessidade 0-25  segmento com alto consumo (0-15) + imóvel próprio para instalar (0-10)
  Prazo       0-20  em quantos meses pretende fechar

Faixas: quente >= 70, morno 40-69, frio < 40.
Trava: sem contato válido o lead não passa de 69 (não dá para a equipe retornar).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

FAIXA_QUENTE = 70
FAIXA_MORNO = 40
TETO_SEM_CONTATO = 69

# Valores aceitos (o LLM e o CRM usam exatamente estes)
PAPEIS = ("decide_sozinho", "decide_com_outros", "influencia", "sem_influencia")
IMOVEIS = ("proprio", "alugado")

PAPEL_PONTOS = {"decide_sozinho": 25, "decide_com_outros": 18, "influencia": 10, "sem_influencia": 2}
PAPEL_TEXTO = {
    "decide_sozinho": "decide a compra sozinho(a)",
    "decide_com_outros": "participa da decisão junto com sócios/diretoria",
    "influencia": "influencia, mas outra pessoa decide",
    "sem_influencia": "sem poder de decisão nem influência",
}

# Faixas de conta de luz: (limite inferior em R$/mês, pontos, descrição)
FAIXAS_CONTA = [
    (8000, 30, "conta alta (a partir de R$ 8.000/mês)"),
    (3000, 20, "conta média (R$ 3.000 a R$ 7.999/mês)"),
    (1000, 10, "conta baixa (R$ 1.000 a R$ 2.999/mês)"),
    (0.01, 0, "conta abaixo de R$ 1.000/mês: usina dificilmente se paga"),
]

# Faixas de prazo: (até X meses, pontos, descrição)
FAIXAS_PRAZO = [
    (1, 20, "quer fechar em até 1 mês"),
    (3, 16, "quer fechar em até 3 meses"),
    (6, 10, "quer fechar em até 6 meses"),
    (12, 5, "quer fechar em até 12 meses"),
]

# Segmentos de alto consumo diurno (combinam com solar)
SEGMENTOS_PRIORITARIOS = {
    "industria": ("industri", "fabrica", "metalurg", "plastic", "textil", "alimenticia", "usina de"),
    "agronegocio": ("agro", "fazenda", "granja", "irrigac", "pecuaria", "cooperativa agricola"),
    "varejo_alimentar": ("supermercado", "atacado", "atacarejo", "mercado", "padaria", "frigorifico"),
    "logistica": ("logistic", "armazem", "galpao", "transporte", "centro de distribuicao"),
    "saude": ("hospital", "clinica", "laboratorio"),
    "hotelaria": ("hotel", "pousada", "resort"),
    "educacao": ("escola", "colegio", "universidade", "faculdade"),
}


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(s).lower()) if unicodedata.category(c) != "Mn")


def classificar_segmento(texto: str | None) -> str | None:
    """Devolve a categoria prioritária do segmento ou None se não for prioritário."""
    t = sem_acento(texto or "")
    for cat, palavras in SEGMENTOS_PRIORITARIOS.items():
        if any(p in t for p in palavras):
            return cat
    return None


@dataclass
class Item:
    criterio: str
    pontos: int
    maximo: int
    motivo: str

    def como_dict(self) -> dict:
        return {"criterio": self.criterio, "pontos": self.pontos, "maximo": self.maximo, "motivo": self.motivo}


@dataclass
class Resultado:
    nota: int
    faixa: str
    itens: list[Item] = field(default_factory=list)
    observacoes: list[str] = field(default_factory=list)

    def como_dict(self) -> dict:
        return {"nota": self.nota, "faixa": self.faixa, "itens": [i.como_dict() for i in self.itens],
                "observacoes": self.observacoes}

    def resumo_motivos(self) -> str:
        return " | ".join(f"{i.criterio} {i.pontos}/{i.maximo}: {i.motivo}" for i in self.itens)


def faixa_da_nota(nota: int) -> str:
    return "quente" if nota >= FAIXA_QUENTE else "morno" if nota >= FAIXA_MORNO else "frio"


def _numero(v) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return None


def contato_valido(contato: str | None) -> bool:
    c = (contato or "").strip()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", c):
        return True
    return bool(re.fullmatch(r"\d{10,11}", re.sub(r"\D", "", c))) and len(re.sub(r"\D", "", c)) in (10, 11)


def _orcamento(conta) -> Item:
    v = _numero(conta)
    if v is None or v <= 0:
        return Item("Orçamento", 0, 30, "conta de luz não informada")
    for minimo, pts, desc in FAIXAS_CONTA:
        if v >= minimo:
            return Item("Orçamento", pts, 30, f"{desc} (R$ {v:,.0f})".replace(",", "."))
    return Item("Orçamento", 0, 30, "conta de luz inválida")  # pragma: no cover


def _autoridade(papel) -> Item:
    if not isinstance(papel, str) or papel not in PAPEL_PONTOS:
        return Item("Autoridade", 0, 25, "não sabemos quem decide")
    return Item("Autoridade", PAPEL_PONTOS[papel], 25, PAPEL_TEXTO[papel])


def _necessidade(segmento, imovel) -> Item:
    pts, partes = 0, []
    segmento = str(segmento) if segmento is not None else ""
    if not segmento.strip():
        partes.append("segmento não informado")
    elif (cat := classificar_segmento(segmento)):
        pts += 15
        partes.append(f"segmento de alto consumo ({cat.replace('_', ' ')})")
    else:
        pts += 8
        partes.append("segmento fora da lista prioritária")
    if imovel == "proprio":
        pts += 10
        partes.append("imóvel próprio para instalar")
    elif imovel == "alugado":
        pts += 3
        partes.append("imóvel alugado (depende do proprietário)")
    else:
        partes.append("imóvel não informado")
    return Item("Necessidade", pts, 25, "; ".join(partes))


def _prazo(meses) -> Item:
    v = _numero(meses)
    if v is None or v < 0:
        return Item("Prazo", 0, 20, "prazo não informado")
    for ate, pts, desc in FAIXAS_PRAZO:
        if v <= ate:
            return Item("Prazo", pts, 20, desc)
    return Item("Prazo", 0, 20, "prazo acima de 12 meses (só pesquisando)")


def pontuar(dados: dict) -> Resultado:
    """Calcula a nota 0-100 a partir dos dados do lead. Função pura: mesmos dados, mesma nota."""
    itens = [
        _orcamento(dados.get("conta_luz")),
        _autoridade(dados.get("papel_decisao")),
        _necessidade(dados.get("segmento"), dados.get("imovel")),
        _prazo(dados.get("prazo_meses")),
    ]
    nota = max(0, min(100, sum(i.pontos for i in itens)))
    obs: list[str] = []
    if not contato_valido(dados.get("contato")) and nota > TETO_SEM_CONTATO:
        nota = TETO_SEM_CONTATO
        obs.append(f"Sem contato válido: nota limitada a {TETO_SEM_CONTATO} (não há como retornar ao lead).")
    return Resultado(nota=nota, faixa=faixa_da_nota(nota), itens=itens, observacoes=obs)
