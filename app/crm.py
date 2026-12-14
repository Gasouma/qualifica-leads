"""CRM simples em SQLite: leads, funil, exportação (Excel/CSV), retenção (LGPD) e dados de exemplo."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import pontuacao as pt

UTC = timezone.utc
CAMPOS_DADOS = ("nome", "empresa", "segmento", "cidade", "conta_luz", "prazo_meses", "papel_decisao", "imovel", "contato")
# Dados mínimos para considerar o lead "qualificado" (todos os campos acima)
ROTULOS = {"nome": "nome", "empresa": "empresa", "segmento": "segmento", "cidade": "cidade",
           "conta_luz": "conta de luz média mensal", "prazo_meses": "prazo para fechar",
           "papel_decisao": "quem decide a compra", "imovel": "imóvel próprio ou alugado", "contato": "e-mail ou telefone"}
STATUS = ("novo", "qualificado", "agendado")


class ErroCRM(Exception):
    """Dado inválido enviado para o CRM (mensagem pensada para o LLM/usuário)."""


def agora() -> datetime:
    return datetime.now(UTC)


def hash_sessao(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()[:24]


# ---------------------------------------------------------------- validação
def _texto(v, nome: str, maximo: int = 80) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(v)).strip()
    if not s:
        raise ErroCRM(f"'{nome}' vazio.")
    return s[:maximo]


def _parse_conta(v) -> float:
    if isinstance(v, bool):
        raise ErroCRM("conta_luz deve ser um número em reais.")
    if isinstance(v, (int, float)):
        n = float(v)
    else:
        s = str(v).lower().replace("r$", "").strip()
        mil = bool(re.search(r"\bmil\b|\bk\b", s))
        s = re.sub(r"\s*(mil|k)\b", "", s)
        s = s.replace(".", "").replace(",", ".") if "," in s else (s.replace(".", "") if re.fullmatch(r"\d{1,3}(\.\d{3})+", s) else s)
        try:
            n = float(s) * (1000 if mil else 1)
        except ValueError:
            raise ErroCRM("conta_luz deve ser um número em reais (ex.: 8500).") from None
    if not 0 < n <= 10_000_000:
        raise ErroCRM("conta_luz fora do intervalo plausível (informe o valor mensal em reais).")
    return round(n, 2)


def _parse_contato(v) -> str:
    c = _texto(v, "contato", 120)
    digitos = re.sub(r"\D", "", c)
    if "@" in c:
        if not pt.contato_valido(c):
            raise ErroCRM("e-mail inválido.")
        return c.lower()
    # CPF (formatado ou 11 dígitos que não parecem celular com DDD) e CNPJ não são aceitos
    if re.fullmatch(r"\d{3}\.\d{3}\.\d{3}-\d{2}", c) or len(digitos) == 14 or \
            (len(digitos) == 11 and not re.fullmatch(r"[1-9]{2}9\d{8}", digitos)):
        raise ErroCRM("Não coletamos CPF/CNPJ. Peça apenas um e-mail ou telefone com DDD.")
    if len(digitos) not in (10, 11):
        raise ErroCRM("telefone inválido: informe com DDD (10 ou 11 dígitos) ou um e-mail.")
    return f"({digitos[:2]}) {digitos[2:-4]}-{digitos[-4:]}"


def normalizar(args: dict, erros: list[str] | None = None) -> dict:
    """Valida e normaliza os campos informados (só os presentes).

    Sem `erros`, o primeiro campo inválido levanta ErroCRM. Com a lista, os campos inválidos são
    descartados e a mensagem de cada um vai para ela (os válidos continuam sendo gravados)."""
    out: dict = {}
    for k, v in (args or {}).items():
        if v is None or (isinstance(v, str) and not v.strip()) or k not in CAMPOS_DADOS:
            continue
        try:
            out.update(_normalizar_campo(k, v))
        except ErroCRM as e:
            if erros is None:
                raise
            erros.append(f"{k}: {e}")
    return out


def _normalizar_campo(k: str, v) -> dict:
    out: dict = {}
    if k in ("nome", "empresa", "segmento", "cidade"):
        out[k] = _texto(v, k)
    elif k == "conta_luz":
        out[k] = _parse_conta(v)
    elif k == "prazo_meses":
        try:
            n = int(float(v))
        except (TypeError, ValueError):
            raise ErroCRM("prazo_meses deve ser um número inteiro de meses (0 = imediato).") from None
        if not 0 <= n <= 120:
            raise ErroCRM("prazo_meses fora do intervalo (0 a 120).")
        out[k] = n
    elif k == "papel_decisao":
        if v not in pt.PAPEIS:
            raise ErroCRM(f"papel_decisao deve ser um de: {', '.join(pt.PAPEIS)}.")
        out[k] = v
    elif k == "imovel":
        if v not in pt.IMOVEIS:
            raise ErroCRM(f"imovel deve ser um de: {', '.join(pt.IMOVEIS)}.")
        out[k] = v
    elif k == "contato":
        out[k] = _parse_contato(v)
    return out


def mascarar_contato(c: str | None) -> str:
    """No demo público o contato aparece mascarado (privacidade)."""
    if not c:
        return ""
    if "@" in c:
        u, d = c.split("@", 1)
        return f"{u[:1]}{'*' * max(2, len(u) - 1)}@{d}"
    return re.sub(r"\d(?=.*\d{4}$)", "*", c) if re.search(r"\d{4}$", c) else "****"


# ---------------------------------------------------------------- CRM
SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sessao TEXT UNIQUE,
  canal TEXT NOT NULL DEFAULT 'web',
  criado_em TEXT NOT NULL,
  atualizado_em TEXT NOT NULL,
  nome TEXT, empresa TEXT, segmento TEXT, cidade TEXT,
  conta_luz REAL, prazo_meses INTEGER, papel_decisao TEXT, imovel TEXT, contato TEXT,
  nota INTEGER NOT NULL DEFAULT 0,
  faixa TEXT NOT NULL DEFAULT 'frio',
  motivos TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'novo',
  contato_agendado TEXT,
  canal_contato TEXT,
  notificado INTEGER NOT NULL DEFAULT 0,
  exemplo INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_leads_criado ON leads(criado_em);
"""


class CRM:
    def __init__(self, caminho: str | Path | None = None):
        caminho = caminho or os.getenv("CRM_DB") or Path(__file__).resolve().parent.parent / "data" / "crm.db"
        if str(caminho) != ":memory:":
            Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(caminho), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)

    # ---- conversão
    @staticmethod
    def _lead(r: sqlite3.Row | None) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        d["motivos"] = json.loads(d["motivos"] or "[]")
        d["notificado"] = bool(d["notificado"])
        d["exemplo"] = bool(d["exemplo"])
        return d

    def faltam(self, lead: dict | None) -> list[str]:
        lead = lead or {}
        return [c for c in CAMPOS_DADOS if lead.get(c) in (None, "")]

    # ---- escrita
    def registrar(self, sessao: str, dados: dict, canal: str = "web", erros: list[str] | None = None) -> dict:
        """Cria o lead da sessão (se preciso), grava os campos, recalcula a nota e o status."""
        novos = normalizar(dados, erros)
        with self._lock:
            r = self._db.execute("SELECT * FROM leads WHERE sessao=?", (sessao,)).fetchone()
            t = agora().isoformat(timespec="seconds")
            if r is None:
                if not novos:
                    raise ErroCRM("Nenhum dado válido para registrar. " + " ".join(erros or []))
                self._db.execute("INSERT INTO leads(sessao, canal, criado_em, atualizado_em) VALUES(?,?,?,?)",
                                 (sessao, canal, t, t))
            if novos:
                sets = ", ".join(f"{k}=?" for k in novos)
                self._db.execute(f"UPDATE leads SET {sets}, atualizado_em=? WHERE sessao=?", (*novos.values(), t, sessao))
            self._db.commit()
            return self.recalcular(sessao)

    def recalcular(self, sessao: str) -> dict:
        with self._lock:
            lead = self._lead(self._db.execute("SELECT * FROM leads WHERE sessao=?", (sessao,)).fetchone())
            if lead is None:
                raise ErroCRM("Lead não encontrado: registre os dados do cliente primeiro.")
            res = pt.pontuar(lead)
            status = lead["status"]
            if status != "agendado":
                status = "qualificado" if not self.faltam(lead) else "novo"
            self._db.execute("UPDATE leads SET nota=?, faixa=?, motivos=?, status=?, atualizado_em=? WHERE id=?",
                             (res.nota, res.faixa, json.dumps(res.como_dict(), ensure_ascii=False), status,
                              agora().isoformat(timespec="seconds"), lead["id"]))
            self._db.commit()
            return self.obter(lead["id"])

    def agendar_contato(self, sessao: str, quando: str, canal_contato: str) -> dict:
        lead = self.por_sessao(sessao)
        if lead is None or not lead.get("nome") or not lead.get("contato"):
            raise ErroCRM("Antes de agendar, registre o nome e o contato (e-mail ou telefone) do cliente.")
        quando = _texto(quando, "quando", 80)
        with self._lock:
            self._db.execute("UPDATE leads SET status='agendado', contato_agendado=?, canal_contato=?, atualizado_em=? "
                             "WHERE id=?", (quando, canal_contato, agora().isoformat(timespec="seconds"), lead["id"]))
            self._db.commit()
        return self.obter(lead["id"])

    def marcar_notificado(self, lead_id: int) -> bool:
        """Marca como notificado; devolve True só na primeira vez (evita avisos repetidos)."""
        with self._lock:
            cur = self._db.execute("UPDATE leads SET notificado=1 WHERE id=? AND notificado=0", (lead_id,))
            self._db.commit()
            return cur.rowcount == 1

    def apagar_por_sessao(self, sessao: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM leads WHERE sessao=?", (sessao,))
            self._db.commit()
            return cur.rowcount > 0

    def purgar_expirados(self, horas: float) -> int:
        """Apaga leads criados por visitantes há mais de `horas` (os de exemplo ficam)."""
        limite = (agora() - timedelta(hours=horas)).isoformat(timespec="seconds")
        with self._lock:
            cur = self._db.execute("DELETE FROM leads WHERE exemplo=0 AND criado_em<?", (limite,))
            self._db.commit()
            return cur.rowcount

    # ---- leitura
    def obter(self, lead_id: int) -> dict | None:
        with self._lock:
            return self._lead(self._db.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone())

    def por_sessao(self, sessao: str) -> dict | None:
        with self._lock:
            return self._lead(self._db.execute("SELECT * FROM leads WHERE sessao=?", (sessao,)).fetchone())

    def listar(self, faixa: str | None = None, status: str | None = None, busca: str | None = None,
               limite: int = 200) -> list[dict]:
        where, par = [], []
        if faixa in ("quente", "morno", "frio"):
            where.append("faixa=?"); par.append(faixa)
        if status in STATUS:
            where.append("status=?"); par.append(status)
        if busca and busca.strip():
            like = f"%{busca.strip()}%"
            where.append("(nome LIKE ? OR empresa LIKE ? OR cidade LIKE ? OR segmento LIKE ?)")
            par += [like] * 4
        sql = "SELECT * FROM leads" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY atualizado_em DESC, id DESC LIMIT ?"
        with self._lock:
            return [self._lead(r) for r in self._db.execute(sql, (*par, max(1, min(limite, 1000)))).fetchall()]

    def funil(self) -> dict:
        with self._lock:
            r = self._db.execute(
                "SELECT COUNT(*) total,"
                " SUM(status IN ('qualificado','agendado')) qualificados,"
                " SUM(faixa='quente') quentes, SUM(faixa='morno') mornos, SUM(faixa='frio') frios,"
                " SUM(status='agendado') agendados FROM leads").fetchone()
        v = {k: int(r[k] or 0) for k in r.keys()}
        return {"conversas": v["total"], "qualificados": v["qualificados"], "quentes": v["quentes"],
                "mornos": v["mornos"], "frios": v["frios"], "agendados": v["agendados"]}

    def contar(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM leads").fetchone()[0]

    # ---- exportação
    COLUNAS = [("id", "ID"), ("criado_em", "Criado em"), ("nome", "Nome"), ("empresa", "Empresa"), ("segmento", "Segmento"),
               ("cidade", "Cidade"), ("conta_luz", "Conta de luz (R$/mês)"), ("prazo_meses", "Prazo (meses)"),
               ("papel_decisao", "Quem decide"), ("imovel", "Imóvel"), ("contato", "Contato"), ("nota", "Nota (0-100)"),
               ("faixa", "Faixa"), ("status", "Status"), ("contato_agendado", "Contato combinado"),
               ("canal_contato", "Canal do contato"), ("motivos_texto", "Motivo da nota")]

    def linhas_exportacao(self, leads: list[dict], mascarar: bool = True) -> list[dict]:
        linhas = []
        for l in leads:
            d = dict(l)
            if mascarar:
                d["contato"] = mascarar_contato(d.get("contato"))
            itens = (d.get("motivos") or {}).get("itens", []) if isinstance(d.get("motivos"), dict) else []
            d["motivos_texto"] = " | ".join(f"{i['criterio']} {i['pontos']}/{i['maximo']}: {i['motivo']}" for i in itens)
            linhas.append(d)
        return linhas

    def exportar_csv(self, leads: list[dict], mascarar: bool = True) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")  # ponto e vírgula: abre certo no Excel em pt-BR
        w.writerow([c[1] for c in self.COLUNAS])
        for d in self.linhas_exportacao(leads, mascarar):
            w.writerow([d.get(c[0], "") if d.get(c[0]) is not None else "" for c in self.COLUNAS])
        return ("﻿" + buf.getvalue()).encode("utf-8")

    def exportar_xlsx(self, leads: list[dict], mascarar: bool = True) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = "Leads"
        ws.append([c[1] for c in self.COLUNAS])
        for cel in ws[1]:
            cel.font = Font(bold=True, color="FFFFFF")
            cel.fill = PatternFill("solid", fgColor="1F2933")
            cel.alignment = Alignment(vertical="center", wrap_text=True)
        cores = {"quente": "FDE2E0", "morno": "FEF3C7", "frio": "E0F2FE"}
        for d in self.linhas_exportacao(leads, mascarar):
            ws.append([d.get(c[0]) for c in self.COLUNAS])
            cel = ws.cell(row=ws.max_row, column=[c[0] for c in self.COLUNAS].index("faixa") + 1)
            cel.fill = PatternFill("solid", fgColor=cores.get(d["faixa"], "FFFFFF"))
        larguras = [6, 19, 22, 26, 22, 18, 14, 10, 18, 10, 26, 10, 9, 13, 20, 14, 70]
        for i, w in enumerate(larguras, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        # aba com o funil
        f = self.funil()
        ws2 = wb.create_sheet("Funil")
        ws2.append(["Etapa", "Leads"])
        for k, r in (("Conversas", "conversas"), ("Qualificados", "qualificados"), ("Quentes", "quentes"),
                     ("Mornos", "mornos"), ("Frios", "frios"), ("Contato agendado", "agendados")):
            ws2.append([k, f[r]])
        ws2["A1"].font = ws2["B1"].font = Font(bold=True)
        ws2.column_dimensions["A"].width = 22
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()


# ---------------------------------------------------------------- dados de exemplo (todos inventados)
EXEMPLOS = [
    # nome, empresa, segmento, cidade, conta, prazo, papel, imovel, contato, canal, dias_atras, agendado
    ("Helena Duarte", "Metalúrgica Vale Aço Ltda", "indústria metalúrgica", "Contagem", 24500, 1, "decide_sozinho", "proprio", "helena@exemplo.com.br", "web", 0, "amanhã de manhã"),
    ("Rogério Tavares", "Frigorífico Boi Branco", "frigorífico", "Anápolis", 38000, 2, "decide_com_outros", "proprio", "(62) 90000-0142", "whatsapp", 0, None),
    ("Camila Prado", "Supermercados Bom Preço", "supermercado", "Londrina", 15200, 3, "decide_com_outros", "proprio", "camila@exemplo.com.br", "web", 1, "quinta à tarde"),
    ("Dênis Moraes", "Granja Três Irmãos", "agronegócio (avicultura)", "Rio Verde", 9800, 4, "decide_sozinho", "proprio", "(64) 90000-0177", "whatsapp", 1, None),
    ("Patrícia Lemos", "Hotel Pôr do Sol", "hotelaria", "Porto Seguro", 12400, 14, "influencia", "proprio", "patricia@exemplo.com.br", "web", 2, None),
    ("Eduardo Faria", "Colégio Horizonte", "escola", "Uberlândia", 6900, 9, "decide_com_outros", "proprio", "(34) 90000-0118", "web", 2, None),
    ("Tânia Borges", "Clínica Vida Plena", "clínica médica", "Campinas", 4300, 8, "decide_sozinho", "alugado", "tania@exemplo.com.br", "whatsapp", 3, None),
    ("Marcos Vidal", "Vidal Contabilidade", "escritório contábil", "Curitiba", 1800, 18, "influencia", "alugado", "marcos@exemplo.com.br", "web", 4, None),
    ("Luciana Reis", "Reis & Filhos Transportes", "logística e transporte", "Ribeirão Preto", 7600, 9, "influencia", "proprio", "(16) 90000-0163", "web", 4, None),
    ("Fábio Neri", "Padaria Pão Quente", "padaria", "Sorocaba", 2400, 14, "decide_sozinho", "alugado", "fabio@exemplo.com.br", "whatsapp", 5, None),
    ("Aline Cardoso", "Estúdio Cardoso Design", "design gráfico", "Florianópolis", 900, 24, "decide_sozinho", "alugado", "aline@exemplo.com.br", "web", 6, None),
    ("Wagner Lopes", "Têxtil Fio de Ouro", "indústria têxtil", "Blumenau", 21000, 18, "sem_influencia", "proprio", "(47) 90000-0155", "web", 7, None),
    ("Simone Arruda", "Laboratório Bio Análise", "laboratório", "Goiânia", 8700, 2, "decide_sozinho", "proprio", None, "web", 8, None),
    ("Rafael Quintão", "Armazéns Quintão", "galpão logístico", "Betim", 17300, 1, "decide_sozinho", "proprio", "rafael@exemplo.com.br", "whatsapp", 9, "sexta às 10h"),
    ("Beatriz Camargo", "Boutique Camargo", "varejo de moda", "Vitória", 1200, 10, "influencia", "alugado", "beatriz@exemplo.com.br", "web", 11, None),
]


def semear(crm: CRM) -> int:
    """Insere os leads de exemplo (todos fictícios) se o CRM estiver vazio. Devolve quantos foram criados."""
    if crm.contar() > 0:
        return 0
    n = 0
    for (nome, emp, seg, cid, conta, prazo, papel, imovel, contato, canal, dias, agendado) in EXEMPLOS:
        dados = {"nome": nome, "empresa": emp, "segmento": seg, "cidade": cid, "conta_luz": conta,
                 "prazo_meses": prazo, "papel_decisao": papel, "imovel": imovel, "contato": contato}
        dados = {k: v for k, v in dados.items() if v is not None}
        sessao = f"exemplo-{n}"
        crm.registrar(sessao, dados, canal)
        if agendado:
            crm.agendar_contato(sessao, agendado, "whatsapp" if canal == "whatsapp" else "telefone")
        lead = crm.por_sessao(sessao)
        t = (agora() - timedelta(days=dias, hours=n % 5, minutes=7 * n)).isoformat(timespec="seconds")
        with crm._lock:
            crm._db.execute("UPDATE leads SET exemplo=1, notificado=?, criado_em=?, atualizado_em=? WHERE id=?",
                            (1 if lead["faixa"] == "quente" else 0, t, t, lead["id"]))
            crm._db.commit()
        n += 1
    return n
