"""API FastAPI: chat web de demonstração, CRM ao vivo, exportação, webhook do WhatsApp e health."""
from __future__ import annotations

import json
import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import crm as crm_mod
from app import whatsapp as wa
from app.agente import Agente
from app.llm import obter_llm
from app.sessoes import LimiteTaxa, Sessoes

STATIC = Path(__file__).resolve().parent / "static"
MAX_MSG = 500
log = logging.getLogger("qualifica")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    return xff.split(",")[0].strip() if xff else (request.client.host if request.client else "?")


def _publico(lead: dict, mascarar: bool) -> dict:
    """Versão do lead para a tela: sem o hash de sessão e, no demo, com o contato mascarado."""
    d = {k: v for k, v in lead.items() if k != "sessao"}
    if mascarar:
        d["contato"] = crm_mod.mascarar_contato(d.get("contato"))
    return d


def criar_app() -> FastAPI:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    app = FastAPI(title="Qualificação de leads - Solar Prisma (fictícia)", docs_url=None, redoc_url=None)
    crm = crm_mod.CRM()
    if os.getenv("SEED", "1") != "0":
        crm_mod.semear(crm)
    agente = Agente(obter_llm(), crm)
    sessoes = Sessoes(ttl_s=int(os.getenv("SESSAO_TTL_S", "1800")))
    limite_web = LimiteTaxa(int(os.getenv("RATE_LIMIT_MAX") or 20), int(os.getenv("RATE_LIMIT_JANELA_S") or 600))
    limite_wa = LimiteTaxa(60, 600)
    vistas = wa.MensagensVistas()
    retencao_h = float(os.getenv("RETENCAO_HORAS") or 24)
    # Demo público: contato mascarado. Em produção, defina CRM_MASCARAR_CONTATO=0 (e proteja o /crm).
    mascarar = os.getenv("CRM_MASCARAR_CONTATO", "1") != "0"

    @app.get("/health")
    def health():
        return {"status": "ok", "llm": os.getenv("LLM_PROVIDER", "fake")}

    # ---------------- CRM
    @app.get("/api/crm/leads")
    def api_leads(faixa: str | None = None, status: str | None = None, busca: str | None = None, limite: int = 100):
        crm.purgar_expirados(retencao_h)
        return {"leads": [_publico(l, mascarar) for l in crm.listar(faixa, status, busca, limite)], "funil": crm.funil()}

    @app.get("/api/crm/exportar")
    def api_exportar(formato: str = "xlsx", faixa: str | None = None, status: str | None = None, busca: str | None = None):
        leads = crm.listar(faixa, status, busca, 1000)
        if formato == "csv":
            return Response(crm.exportar_csv(leads, mascarar), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="leads-solar-prisma.csv"'})
        if formato != "xlsx":
            raise HTTPException(400, "Formato inválido: use xlsx ou csv.")
        return Response(crm.exportar_xlsx(leads, mascarar), media_type=XLSX,
                        headers={"Content-Disposition": 'attachment; filename="leads-solar-prisma.xlsx"'})

    # ---------------- chat web
    def _sessao_web(request: Request, response: Response) -> tuple[str, str]:
        sid = request.cookies.get("sid") or secrets.token_urlsafe(16)
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        # Em iframe o cookie precisa de SameSite=None; Secure
        response.set_cookie("sid", sid, max_age=86400, httponly=True, samesite="none" if https else "lax", secure=https)
        return sid, "web:" + sid

    @app.post("/api/chat")
    async def api_chat(request: Request, response: Response):
        try:
            dados = await request.json()
            texto = str(dados.get("mensagem", "")).strip()
        except (ValueError, AttributeError):  # inclui JSON e UTF-8 inválidos
            return JSONResponse({"erro": "Requisição inválida."}, status_code=400)
        if not texto:
            return JSONResponse({"erro": "Digite uma mensagem."}, status_code=400)
        if len(texto) > MAX_MSG:
            return JSONResponse({"erro": f"Mensagem muito longa (máximo {MAX_MSG} caracteres)."}, status_code=413)
        if not limite_web.permitir(_ip(request)):
            return JSONResponse({"erro": "Muitas mensagens em pouco tempo. Aguarde alguns minutos e tente de novo."},
                                status_code=429)
        sid, chave = _sessao_web(request, response)
        hist = sessoes.obter(chave)
        resposta, eventos = await run_in_threadpool(
            lambda: agente.responder(hist, texto, crm_mod.hash_sessao(chave), canal="web"))
        return {"resposta": resposta, "eventos": eventos}

    @app.post("/api/apagar")
    async def api_apagar(request: Request, response: Response):
        """LGPD: apaga o lead e o histórico da conversa desta sessão."""
        sid, chave = _sessao_web(request, response)
        apagou = crm.apagar_por_sessao(crm_mod.hash_sessao(chave))
        sessoes.apagar(chave)
        return {"apagado": apagou, "mensagem": "Seus dados e o histórico desta conversa foram apagados."}

    # ---------------- WhatsApp
    @app.get("/webhook/whatsapp")
    def webhook_verificar(request: Request):
        q = request.query_params
        token = os.getenv("WHATSAPP_VERIFY_TOKEN")
        if token and q.get("hub.mode") == "subscribe" and secrets.compare_digest(q.get("hub.verify_token", ""), token):
            return PlainTextResponse(q.get("hub.challenge", ""))
        raise HTTPException(403, "Verificação recusada.")

    def processar_whatsapp(telefone: str, texto: str) -> None:
        if not limite_wa.permitir(telefone):
            return
        chave = "wa:" + telefone
        try:
            resposta, _ = agente.responder(sessoes.obter(chave), texto[:1000], crm_mod.hash_sessao(chave),
                                           canal="whatsapp", telefone=telefone)
        except Exception:  # nunca derrubar a tarefa em background
            log.exception("erro ao processar mensagem do WhatsApp")
            resposta = "Desculpe, tive um problema técnico. Tente novamente em instantes."
        wa.enviar_texto(telefone, resposta)

    @app.post("/webhook/whatsapp")
    async def webhook_receber(request: Request, tarefas: BackgroundTasks):
        corpo = await request.body()
        if not wa.assinatura_valida(corpo, request.headers.get("x-hub-signature-256")):
            raise HTTPException(403, "Assinatura inválida.")
        try:
            payload = json.loads(corpo)
        except json.JSONDecodeError:
            raise HTTPException(400, "JSON inválido.") from None
        for m in wa.extrair_mensagens(payload):
            if not m["id"] or not m["telefone"] or not vistas.nova(m["id"]):
                continue  # repetida (reenvio da Meta) ou malformada
            if m["tipo"] == "text" and m["texto"]:
                tarefas.add_task(processar_whatsapp, m["telefone"], m["texto"])
            else:
                tarefas.add_task(wa.enviar_texto, m["telefone"], "Por enquanto só consigo ler mensagens de texto. Como posso ajudar?")
        return {"status": "ok"}

    # ---------------- páginas
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/crm")
    def pagina_crm():
        return FileResponse(STATIC / "crm.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
