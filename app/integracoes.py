"""Integrações opcionais, ligadas só por variáveis de ambiente (sem as variáveis, nada acontece):

- Telegram (aviso de lead quente):  TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID
- Google Sheets (via Apps Script):  GOOGLE_SHEETS_WEBHOOK_URL  (script em docs/integracoes.md)
- Airtable (plano gratuito):        AIRTABLE_TOKEN, AIRTABLE_BASE_ID e AIRTABLE_TABELA

Erros são só registrados no log: uma integração fora do ar nunca derruba o atendimento.
"""
from __future__ import annotations

import logging
import os
import threading
from urllib.parse import quote

import httpx

log = logging.getLogger("integracoes")
_transport: httpx.BaseTransport | None = None  # permite injetar um transporte falso nos testes


def montar_aviso(lead: dict) -> str:
    conta = f"R$ {lead['conta_luz']:,.0f}/mês".replace(",", ".") if lead.get("conta_luz") else "conta não informada"
    prazo = f"{lead['prazo_meses']} mes(es)" if lead.get("prazo_meses") is not None else "prazo não informado"
    linhas = [f"Lead QUENTE ({lead['nota']}/100): {lead.get('nome') or '?'} - {lead.get('empresa') or '?'}",
              f"{lead.get('segmento') or '?'} em {lead.get('cidade') or '?'} | {conta} | prazo: {prazo}",
              f"Contato: {lead.get('contato') or 'não informado'}"]
    if lead.get("contato_agendado"):
        linhas.append(f"Contato combinado: {lead['contato_agendado']} ({lead.get('canal_contato') or '-'})")
    return "\n".join(linhas)


def enviar_telegram(texto: str) -> bool:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    try:
        with httpx.Client(transport=_transport, timeout=15) as c:
            c.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": chat, "text": texto}).raise_for_status()
        return True
    except httpx.HTTPError as e:
        # Não registra a exceção completa: a URL contém o token.
        log.error("Falha ao enviar Telegram (%s)", type(e).__name__)
        return False


def _campos_planilha(lead: dict) -> dict:
    return {"ID": lead["id"], "Criado em": lead["criado_em"], "Nome": lead.get("nome") or "", "Empresa": lead.get("empresa") or "",
            "Segmento": lead.get("segmento") or "", "Cidade": lead.get("cidade") or "",
            "Conta de luz": lead.get("conta_luz") or 0, "Prazo (meses)": lead.get("prazo_meses") if lead.get("prazo_meses") is not None else "",
            "Quem decide": lead.get("papel_decisao") or "", "Imóvel": lead.get("imovel") or "",
            "Contato": lead.get("contato") or "", "Nota": lead["nota"], "Faixa": lead["faixa"], "Status": lead["status"],
            "Contato combinado": lead.get("contato_agendado") or ""}


def enviar_google_sheets(lead: dict) -> bool:
    url = os.getenv("GOOGLE_SHEETS_WEBHOOK_URL")
    if not url:
        return False
    try:
        with httpx.Client(transport=_transport, timeout=20, follow_redirects=True) as c:
            c.post(url, json=_campos_planilha(lead)).raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.error("Falha ao enviar para o Google Sheets (%s)", type(e).__name__)
        return False


def enviar_airtable(lead: dict) -> bool:
    token, base, tabela = os.getenv("AIRTABLE_TOKEN"), os.getenv("AIRTABLE_BASE_ID"), os.getenv("AIRTABLE_TABELA")
    if not (token and base and tabela):
        return False
    corpo = {"performUpsert": {"fieldsToMergeOn": ["ID"]}, "typecast": True,
             "records": [{"fields": _campos_planilha(lead)}]}
    try:
        with httpx.Client(transport=_transport, timeout=20) as c:
            c.patch(f"https://api.airtable.com/v0/{base}/{quote(tabela, safe='')}", json=corpo,
                    headers={"Authorization": f"Bearer {token}"}).raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.error("Falha ao enviar para o Airtable (%s)", type(e).__name__)
        return False


def sincronizar(lead: dict, quente_novo: bool = False) -> None:
    """Envia o lead às planilhas configuradas e, se ele acabou de virar quente, avisa no Telegram."""
    enviar_google_sheets(lead)
    enviar_airtable(lead)
    if quente_novo:
        enviar_telegram(montar_aviso(lead))


def disparar(lead: dict, quente_novo: bool = False) -> None:
    """Executa `sincronizar` em segundo plano, sem atrasar a resposta do chat (só se houver integração ligada)."""
    ligado = any(os.getenv(v) for v in ("GOOGLE_SHEETS_WEBHOOK_URL", "AIRTABLE_TOKEN", "TELEGRAM_BOT_TOKEN"))
    if not ligado:
        return
    if os.getenv("INTEGRACOES_SINCRONAS") == "1":  # usado nos testes
        sincronizar(lead, quente_novo)
    else:
        threading.Thread(target=sincronizar, args=(lead, quente_novo), daemon=True).start()
