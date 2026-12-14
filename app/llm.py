"""Camada de LLM plugável: gemini | ollama | fake (escolha por LLM_PROVIDER).

Formato interno de mensagens (independente de provedor):
  {"role": "user", "content": str}
  {"role": "assistant", "content": str, "tool_calls": [{"id","name","args"}], "raw": <opcional>}
  {"role": "tool", "tool_call_id": str, "name": str, "content": str(json)}
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field

import httpx

from app import pontuacao as pt


class LLMError(Exception):
    """Falha ao falar com o modelo (rede, cota, chave inválida...)."""


@dataclass
class RespostaLLM:
    texto: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    raw: object = None


class LLM:
    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> RespostaLLM:  # pragma: no cover
        raise NotImplementedError


# ---------------------------------------------------------------- Gemini
class GeminiLLM(LLM):
    def __init__(self):
        from google import genai  # import tardio: só exige o pacote quando usado

        chave = os.getenv("GEMINI_API_KEY")
        if not chave:
            raise LLMError("Defina a variável de ambiente GEMINI_API_KEY.")
        self.client = genai.Client(api_key=chave)
        # Modelo Flash com camada gratuita (conferido na documentação em dez/2026); troque por env.
        self.modelo = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"

    def _conteudos(self, messages: list[dict]):
        from google.genai import types

        out: list = []
        ultimo_foi_tool = False
        for m in messages:
            eh_tool = m["role"] == "tool"
            if m["role"] == "user":
                out.append(types.Content(role="user", parts=[types.Part(text=m["content"])]))
            elif m["role"] == "assistant":
                if m.get("raw") is not None:  # preserva assinaturas de raciocínio do Gemini
                    out.append(m["raw"])
                else:
                    partes = [types.Part(text=m["content"])] if m.get("content") else []
                    partes += [types.Part.from_function_call(name=t["name"], args=t["args"]) for t in m.get("tool_calls", [])]
                    out.append(types.Content(role="model", parts=partes))
            else:  # tool: agrupa respostas consecutivas num único Content
                parte = types.Part.from_function_response(name=m["name"], response={"resultado": json.loads(m["content"])})
                if ultimo_foi_tool:
                    out[-1].parts.append(parte)
                else:
                    out.append(types.Content(role="user", parts=[parte]))
            ultimo_foi_tool = eh_tool
        return out

    def chat(self, system, messages, tools):
        from google.genai import errors, types

        decl = [types.FunctionDeclaration(name=t["name"], description=t["description"],
                                          parameters_json_schema=t["parameters"]) for t in tools]
        cfg = types.GenerateContentConfig(
            system_instruction=system, tools=[types.Tool(function_declarations=decl)], temperature=0.3,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        # Raciocínio mínimo: atendimento precisa de resposta rápida (o padrão "pensa" demais e leva 30-80 s).
        nivel = os.getenv("GEMINI_THINKING") or "low"
        if nivel != "padrao":
            try:
                cfg.thinking_config = types.ThinkingConfig(thinking_level=nivel)
            except Exception:  # SDK antigo ou modelo sem thinking_level
                cfg.thinking_config = types.ThinkingConfig(thinking_budget=0)
        ultimo = None
        for tentativa in range(3):
            try:
                resp = self.client.models.generate_content(model=self.modelo, contents=self._conteudos(messages), config=cfg)
                break
            except errors.APIError as e:
                ultimo = e
                if getattr(e, "code", 0) in (429, 500, 503) and tentativa < 2:
                    time.sleep(2 * (tentativa + 1))
                    continue
                raise LLMError(f"Erro do Gemini ({getattr(e, 'code', '?')}): {getattr(e, 'message', e)}") from e
            except Exception as e:  # rede etc.
                raise LLMError(f"Falha ao chamar o Gemini: {e}") from e
        else:  # pragma: no cover
            raise LLMError(str(ultimo))
        if not resp.candidates or not resp.candidates[0].content:
            return RespostaLLM(texto="Desculpe, não consegui responder agora. Pode reformular?")
        conteudo = resp.candidates[0].content
        texto, calls = "", []
        for p in conteudo.parts or []:
            if p.function_call:
                calls.append({"id": uuid.uuid4().hex[:8], "name": p.function_call.name, "args": dict(p.function_call.args or {})})
            elif p.text and not getattr(p, "thought", False):
                texto += p.text
        return RespostaLLM(texto=texto.strip(), tool_calls=calls, raw=conteudo)


# ---------------------------------------------------------------- Ollama
class OllamaLLM(LLM):
    def __init__(self):
        self.url = (os.getenv("OLLAMA_URL") or "http://localhost:11434").rstrip("/")
        self.modelo = os.getenv("OLLAMA_MODEL") or "qwen3:8b"

    def chat(self, system, messages, tools):
        msgs = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "assistant":
                item = {"role": "assistant", "content": m.get("content", "")}
                if m.get("tool_calls"):
                    item["tool_calls"] = [{"function": {"name": t["name"], "arguments": t["args"]}} for t in m["tool_calls"]]
                msgs.append(item)
            elif m["role"] == "tool":
                msgs.append({"role": "tool", "tool_name": m["name"], "content": m["content"]})
            else:
                msgs.append({"role": "user", "content": m["content"]})
        corpo = {"model": self.modelo, "messages": msgs, "stream": False, "think": False,
                 "options": {"temperature": 0.3},
                 "tools": [{"type": "function", "function": t} for t in tools]}
        try:
            r = httpx.post(f"{self.url}/api/chat", json=corpo, timeout=180)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Não consegui falar com o Ollama em {self.url} (ele está rodando e o modelo "
                           f"'{self.modelo}' foi baixado?): {e}") from e
        msg = r.json().get("message", {})
        texto = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
        calls = []
        for t in msg.get("tool_calls") or []:
            args = t["function"].get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args or "{}")
            calls.append({"id": uuid.uuid4().hex[:8], "name": t["function"]["name"], "args": args})
        return RespostaLLM(texto=texto, tool_calls=calls)


# ---------------------------------------------------------------- Fake (testes e demonstração offline)
PERGUNTAS = {
    "nome": "Como posso te chamar?",
    "empresa": "Qual o nome da sua empresa?",
    "segmento": "Em qual segmento ela atua?",
    "cidade": "Em que cidade fica o imóvel onde seria a usina?",
    "conta_luz": "Quanto é, em média, a conta de luz por mês?",
    "prazo_meses": "Em quanto tempo você gostaria de fechar o projeto?",
    "papel_decisao": "Quem decide a compra: você sozinho ou mais alguém participa?",
    "imovel": "O local da instalação é próprio ou alugado?",
    "contato": "Qual o melhor e-mail ou telefone com DDD para contato?",
}
_NUMEROS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
            "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12}
_PARADA_NOME = {"e", "da", "do", "de", "dono", "dona", "minha", "meu", "sou", "trabalho", "na", "no", "tenho", "empresa",
                "diretor", "diretora", "gerente", "socio", "socia", "sócio", "sócia", "a", "o", "aqui", "da", "proprietario",
                "proprietária", "proprietário", "responsavel", "responsável"}
_SEGMENTOS = ["industria", "indústria", "fabrica", "fábrica", "supermercado", "atacado", "hospital", "clinica", "clínica",
              "laboratorio", "laboratório", "hotel", "pousada", "escola", "colegio", "colégio", "faculdade", "fazenda",
              "agronegocio", "agronegócio", "granja", "frigorifico", "frigorífico", "logistica", "logística", "transporte",
              "galpao", "galpão", "padaria", "escritorio", "escritório", "loja", "restaurante", "consultoria", "agencia", "agência"]
_PARADA = {pt.sem_acento(x) for x in _PARADA_NOME}
_RE_CAPS = r"[A-ZÀ-Ý][\wÀ-ÿ]+"


def _sa(s: str) -> str:
    return pt.sem_acento(s)


class FakeLLM(LLM):
    """Roteiro determinístico baseado em regras: sem rede, ideal para testes e demonstração offline.

    Extrai dados da fala com expressões regulares, chama as ferramentas e pergunta o que falta."""

    def chat(self, system, messages, tools):
        ultimo = messages[-1]
        if ultimo["role"] == "tool":
            return self._apos_ferramenta(ultimo, messages)
        return self._responder_usuario(messages)

    # ---- helpers de histórico
    @staticmethod
    def _chamou(messages, nome: str) -> bool:
        return any(c["name"] == nome for m in messages for c in m.get("tool_calls", []))

    @staticmethod
    def _ultimo_registro(messages) -> dict:
        for m in reversed(messages):
            if m["role"] == "tool" and m["name"] == "registrar_dados":
                return json.loads(m["content"])
        return {}

    @staticmethod
    def _chamar(_ferramenta, **args) -> RespostaLLM:
        return RespostaLLM(tool_calls=[{"id": uuid.uuid4().hex[:8], "name": _ferramenta, "args": args}])

    def _perguntar(self, faltam: list[str], prefixo: str = "") -> str:
        return (prefixo + " " + " ".join(PERGUNTAS[f] for f in faltam[:2])).strip()

    # ---- depois de uma ferramenta
    def _apos_ferramenta(self, m: dict, messages: list[dict]) -> RespostaLLM:
        d = json.loads(m["content"])
        if "erro" in d:
            return RespostaLLM(texto=f"Não consegui anotar isso: {d['erro']} Pode me passar de novo?")
        if m["name"] == "registrar_dados":
            faltam = d.get("faltam", [])
            nome = (d.get("coletado") or {}).get("nome")
            prefixo = f"Anotado{', ' + nome.split()[0] if nome else ''}!"
            if d.get("nao_registrado"):
                prefixo = "Não consegui anotar " + "; ".join(d["nao_registrado"]) + "."
            if faltam:
                return RespostaLLM(texto=self._perguntar(faltam, prefixo))
            if not self._chamou(messages, "calcular_pontuacao"):
                return self._chamar("calcular_pontuacao")
            return RespostaLLM(texto=prefixo + " Qual o melhor dia, período e canal (WhatsApp, telefone, e-mail ou reunião online) para o consultor falar com você?")
        if m["name"] == "calcular_pontuacao":
            nome = (self._ultimo_registro(messages).get("coletado") or {}).get("nome", "")
            if d.get("faltam"):
                return RespostaLLM(texto="Obrigado! Já consigo encaminhar com o que tenho. Qual o melhor dia, período e canal para o consultor falar com você?")
            return RespostaLLM(texto=f"Obrigado{', ' + nome.split()[0] if nome else ''}! Já tenho o necessário para o estudo. "
                                     "Qual o melhor dia, período e canal (WhatsApp, telefone, e-mail ou reunião online) para o consultor falar com você?")
        if m["name"] == "agendar_contato":
            return RespostaLLM(texto=f"Combinado! Um consultor vai falar com você {d['quando']} por {d['canal'].replace('_', ' ')}. "
                                     "Posso ajudar em mais alguma coisa?")
        return RespostaLLM(texto="Pronto.")

    # ---- fala do usuário
    def _responder_usuario(self, messages: list[dict]) -> RespostaLLM:
        texto = messages[-1]["content"]
        t = _sa(texto)
        calculou = self._chamou(messages, "calcular_pontuacao")
        agendou = self._chamou(messages, "agendar_contato")

        if re.search(r"apagar|excluir|deletar|remover", t) and re.search(r"dados", t):
            return RespostaLLM(texto='Claro. Para apagar seus dados é só clicar no botão "Apagar meus dados" no topo da conversa.')
        if calculou and not agendou:
            quando, canal = self._quando(t), self._canal(t)
            if quando and canal:
                return self._chamar("agendar_contato", quando=quando, canal=canal)
            if quando or canal:
                return RespostaLLM(texto="Perfeito. " + ("Por qual canal prefere (WhatsApp, telefone, e-mail ou reunião online)?" if quando
                                                           else "E qual o melhor dia e período?"))
        faltam = self._ultimo_registro(messages).get("faltam", list(PERGUNTAS))
        dados = self._extrair(texto, t, faltam)
        if dados:
            return self._chamar("registrar_dados", **dados)
        if re.search(r"quanto custa|preco|valor|economia|economizar|retorno|payback", t):
            return RespostaLLM(texto="Depende do consumo e do local: nosso consultor faz um estudo gratuito e envia uma proposta sob medida. "
                                     + self._perguntar(faltam))
        if re.fullmatch(r"\W*(oi|ola|bom dia|boa tarde|boa noite)\W*", t) or not self._ultimo_registro(messages):
            return RespostaLLM(texto="Olá! Sou a Prisma, assistente virtual da Solar Prisma (empresa fictícia de energia solar para empresas). "
                                     "Vou entender o seu caso para um consultor preparar um estudo. Como posso te chamar e qual o ramo da sua empresa?")
        return RespostaLLM(texto=self._perguntar(faltam, "Entendi."))

    # ---- extração por regras
    @staticmethod
    def _quando(t: str) -> str | None:
        dia = re.search(r"\b(hoje|amanha|segunda|terca|quarta|quinta|sexta|sabado|semana que vem)\b", t)
        per = re.search(r"\b(manha|tarde|noite)\b|\b(\d{1,2})\s*(?:h|horas)\b", t)
        if not dia and not per:
            return None
        return " ".join(x for x in (dia.group(0) if dia else "", ("de " if per and per.group(1) and dia else "") + per.group(0) if per else "") if x).strip()

    @staticmethod
    def _canal(t: str) -> str | None:
        if "whats" in t or "zap" in t:
            return "whatsapp"
        if re.search(r"telefone|ligacao|ligar|ligue", t):
            return "telefone"
        if re.search(r"e-?mail", t):
            return "email"
        if re.search(r"reuniao|video|meet|online", t):
            return "reuniao_online"
        return None

    def _extrair(self, texto: str, t: str, faltam: list[str]) -> dict:
        d: dict = {}
        # contato (antes de tudo, para tirar telefone do caminho dos números)
        email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", texto)
        cpf = re.search(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", texto)
        tel = re.search(r"\(?\b\d{2}\)?[\s-]?9?\d{4}[-\s]?\d{4}\b", texto)
        sem_tel = texto
        if email:
            d["contato"] = email.group(0)
        elif cpf:
            d["contato"] = cpf.group(0)
        elif tel:
            d["contato"] = tel.group(0)
        if tel:
            sem_tel = texto.replace(tel.group(0), " ")
        sem_tel = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", " ", sem_tel)
        s = _sa(sem_tel)

        m = re.search(r"(?i:meu nome e|meu nome é|me chamo|sou (?:o|a)|aqui e (?:o|a)|nome:)\s+([A-Za-zÀ-ÿ]+(?: [A-Za-zÀ-ÿ]+){0,3})", sem_tel)
        if m:
            tokens = []
            for w in m.group(1).split():
                if _sa(w) in _PARADA:
                    break
                tokens.append(w)
            if tokens:
                d["nome"] = " ".join(w.capitalize() for w in tokens)
        m = re.search(r"(?i:minha empresa|a empresa|empresa|trabalho (?:na|no))(?: se chama| chamada| e| é)?\s*:?\s*([^,.;\n]+)", sem_tel)
        if m:
            v = re.split(r"\s+(?:fica|ficamos|somos|atua|atuamos|do ramo|no ramo|e eu|que |com |tem |temos|em )", m.group(1))[0].strip()
            if v and len(v) <= 60:
                d["empresa"] = v
        m = re.search(r"(?i:segmento|ramo)(?: de atuacao| de atuação| de| e| é)?\s*:?\s*([^,.;\n]+)", sem_tel)
        if m:
            d["segmento"] = re.split(r"\s+(?:e |fica|em )", m.group(1))[0].strip()
        elif "segmento" in faltam:
            for k in _SEGMENTOS:
                achou = re.search(rf"\b{_sa(k)}\b(?:\s+(?!e\b|em\b|fica|que\b|de\b)[a-z]+){{0,1}}", s)
                if achou and len(sem_tel) == len(s):  # mesmo tamanho: reaproveita o texto com acentos
                    d["segmento"] = sem_tel[achou.start():achou.end()].lower()
                    break
        m = re.search(rf"(?i:cidade(?: de| e| é)?|fica em|ficamos em|sediad[ao] em|localizad[ao] em|somos de|estamos em|instalad[ao] em)\s*:?\s*({_RE_CAPS}(?:\s+(?:de|da|do|dos|das)?\s*{_RE_CAPS})*)", sem_tel)
        if m:
            d["cidade"] = m.group(1)
        m = re.search(r"(?:r\$\s*([\d.,]+)\s*(mil)?)|(?:\b([\d.,]*\d)\s*(mil|k)\b)", s) or \
            re.search(r"(?:conta|luz|fatura|energia|gasto|gastamos|pagamos|pago)\D{0,40}?([\d.,]*\d)\s*(mil)?", s)
        if m:
            nums = [g for g in m.groups() if g and g != "mil" and g != "k"]
            mil = "mil" in m.groups() or "k" in m.groups()
            if nums:
                d["conta_luz_mensal"] = f"{nums[0]}{' mil' if mil else ''}"
        d.update(self._prazo(s))
        if re.search(r"decido com|decidimos|junto com|com (?:meu|minha|o|a) (?:socio|socia|diretoria|conselho|esposa|marido|irmao)|com a diretoria|em conjunto", s):
            d["papel_decisao"] = "decide_com_outros"
        elif re.search(r"nao decido|sem poder de decisao|nao tenho poder", s):
            d["papel_decisao"] = "sem_influencia"
        elif re.search(r"so indico|apenas indico|recomendo|influencio|preciso levar|quem decide e", s):
            d["papel_decisao"] = "influencia"
        elif re.search(r"eu decido|decido sozinho|quem decide sou eu|sou (?:o |a )?(?:dono|dona|proprietario|proprietaria|diretor|diretora)|decido eu", s):
            d["papel_decisao"] = "decide_sozinho"
        if re.search(r"alugad", s):
            d["imovel"] = "alugado"
        elif re.search(r"proprio|propria", s):
            d["imovel"] = "proprio"
        # resposta curta a uma pergunta de texto (ex.: "Contagem" quando perguntamos a cidade)
        if not d and faltam and faltam[0] in ("nome", "empresa", "segmento", "cidade") and len(texto.split()) <= 5 \
                and not re.search(r"\d|\?", texto) and not re.search(r"quanto|como|quando|onde|por que|oi|ola", s):
            d[faltam[0]] = texto.strip(" .!")
        return d

    @staticmethod
    def _prazo(s: str) -> dict:
        m = re.search(r"\b(?:em|ate|daqui a|nos proximos|dentro de)\s+(\d+|" + "|".join(_NUMEROS) + r")\s*(mes|meses|semana|semanas|ano|anos)\b", s)
        if m:
            n = int(m.group(1)) if m.group(1).isdigit() else _NUMEROS[m.group(1)]
            un = m.group(2)
            meses = n if un.startswith("mes") else 1 if un.startswith("semana") else n * 12
            return {"prazo_meses": meses}
        if re.search(r"so pesquisando|sem pressa|ainda pesquisando|so estou olhando", s):
            return {"prazo_meses": 24}
        if re.search(r"imediat|o mais rapido|urgente|este mes|esse mes|o quanto antes", s):
            return {"prazo_meses": 0}
        if re.search(r"ano que vem|proximo ano", s):
            return {"prazo_meses": 12}
        return {}


def obter_llm() -> LLM:
    prov = (os.getenv("LLM_PROVIDER") or "fake").lower()
    if prov == "gemini":
        return GeminiLLM()
    if prov == "ollama":
        return OllamaLLM()
    if prov == "fake":
        return FakeLLM()
    raise LLMError(f"LLM_PROVIDER inválido: '{prov}'. Use gemini, ollama ou fake.")
