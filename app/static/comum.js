"use strict";
const el = (id) => document.getElementById(id);
const ROTULO_FAIXA = { quente: "Quente", morno: "Morno", frio: "Frio" };
const ROTULO_STATUS = { novo: "Novo", qualificado: "Qualificado", agendado: "Contato agendado" };
const ROTULO_PAPEL = {
  decide_sozinho: "Decide sozinho", decide_com_outros: "Decide com outros", influencia: "Influencia", sem_influencia: "Sem influência",
};
const brl = (v) => (v == null ? "-" : "R$ " + Math.round(v).toLocaleString("pt-BR"));

function criar(tag, classe, texto) {
  const e = document.createElement(tag);
  if (classe) e.className = classe;
  if (texto != null) e.textContent = texto;
  return e;
}

function selo(faixa) {
  return criar("span", "selo-faixa " + faixa, ROTULO_FAIXA[faixa] || faixa);
}

function quando(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return "";
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return "agora";
  if (mins < 60) return `há ${mins} min`;
  if (mins < 1440) return `há ${Math.round(mins / 60)} h`;
  return `há ${Math.round(mins / 1440)} d`;
}

function desenharFunil(alvo, f) {
  const etapas = [
    ["Conversas", f.conversas, "base"], ["Qualificados", f.qualificados, "qual"],
    ["Quentes", f.quentes, "quente"], ["Contato agendado", f.agendados, "agend"],
  ];
  const max = Math.max(1, f.conversas);
  alvo.replaceChildren(...etapas.map(([nome, n, cls]) => {
    const linha = criar("div", "funil-linha");
    const barra = criar("div", "funil-barra " + cls);
    barra.style.width = Math.max(6, Math.round((n / max) * 100)) + "%";
    barra.appendChild(criar("span", null, String(n)));
    linha.append(criar("span", "funil-nome", nome), barra);
    return linha;
  }));
}

// Link do rodapé: WhatsApp com mensagem pré-preenchida
(() => {
  const a = el("cta-contato");
  if (a) a.href = "https://wa.me/5527999941688?text=" + encodeURIComponent("Olá, Gabriel! Vi a demo de qualificação de leads e quero uma para o meu negócio.");
})();
