"use strict";
const SUGESTOES = [
  "Quero uma usina solar para a minha indústria",
  "Quanto custa e quanto eu economizo?",
  "Sou dono de um supermercado e a conta de luz está cara",
];
const vistos = new Set();
let primeiraCarga = true;
let conversaIniciada = false;
const hora = () => new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

function addMsg(texto, quem) {
  const d = criar("div", "msg " + quem);
  texto.split("\n").forEach((linha, i) => { if (i) d.appendChild(document.createElement("br")); d.appendChild(document.createTextNode(linha)); });
  d.appendChild(criar("span", "hora", hora()));
  el("mensagens").appendChild(d);
  el("mensagens").scrollTop = el("mensagens").scrollHeight;
  return d;
}
function addDigitando() {
  const d = criar("div", "msg bot digitando");
  d.innerHTML = "<i></i><i></i><i></i>";
  el("mensagens").appendChild(d);
  el("mensagens").scrollTop = el("mensagens").scrollHeight;
  return d;
}

// ---------- CRM ao vivo
function cartao(l, novo) {
  const li = criar("li", "lead" + (novo ? " novo" : ""));
  li.dataset.faixa = l.faixa;
  const nota = criar("div", "nota " + l.faixa, String(l.nota));
  const info = criar("div", "info");
  const topo = criar("div", "linha1");
  topo.append(criar("strong", null, l.empresa || l.nome || "Novo lead"), selo(l.faixa));
  const meta = [l.nome && l.empresa ? l.nome : null, l.segmento, l.cidade].filter(Boolean).join(" · ");
  info.append(topo, criar("div", "meta", meta || "coletando dados..."));
  const base = criar("div", "meta2");
  base.append(criar("span", null, l.conta_luz ? brl(l.conta_luz) + "/mês" : "conta ?"),
              criar("span", "etapa " + l.status, ROTULO_STATUS[l.status] || l.status),
              criar("span", null, quando(l.atualizado_em)));
  info.appendChild(base);
  li.append(nota, info);
  return li;
}

async function carregarCRM() {
  try {
    const r = await fetch("/api/crm/leads?limite=12", { cache: "no-store" });
    if (!r.ok) return;
    const { leads, funil } = await r.json();
    desenharFunil(el("funil"), funil);
    const ul = el("lista");
    ul.replaceChildren(...leads.map((l) => {
      const chave = l.id + ":" + l.nota + ":" + l.status;
      const novo = !primeiraCarga && !vistos.has(chave);
      vistos.add(chave);
      return cartao(l, novo);
    }));
    primeiraCarga = false;
  } catch (e) { /* sem rede: mantém o que está na tela */ }
}

function mostrarAlerta(ev) {
  const a = el("alerta");
  a.textContent = `Lead quente identificado (nota ${ev.nota}). Em produção, a equipe comercial recebe o aviso agora, por Telegram.`;
  a.hidden = false;
  clearTimeout(mostrarAlerta.t);
  if (!mostrarAlerta.fixo) mostrarAlerta.t = setTimeout(() => { a.hidden = true; }, 12000);
}

// ---------- Chat
async function enviar(texto) {
  texto = texto.trim();
  if (!texto) return;
  el("sugestoes").style.display = "none";
  conversaIniciada = true;
  addMsg(texto, "eu");
  el("campo").value = ""; el("enviar").disabled = true;
  const dig = addDigitando();
  try {
    const r = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mensagem: texto }),
    });
    const j = await r.json().catch(() => ({}));
    dig.remove();
    if (!r.ok) { addMsg(j.erro || "Algo deu errado. Tente novamente.", "bot erro"); return; }
    addMsg(j.resposta, "bot");
    (j.eventos || []).filter((e) => e.quente_novo).forEach(mostrarAlerta);
    await carregarCRM();
  } catch (e) {
    dig.remove(); addMsg("Sem conexão com o servidor. Tente novamente.", "bot erro");
  } finally {
    el("enviar").disabled = false; el("campo").focus();
  }
}

async function apagar() {
  if (!confirm("Apagar seu lead e o histórico desta conversa?")) return;
  try {
    const r = await fetch("/api/apagar", { method: "POST" });
    const j = await r.json();
    el("mensagens").replaceChildren();
    el("alerta").hidden = true;
    addMsg(j.mensagem || "Dados apagados.", "bot");
    saudar();
    el("sugestoes").style.display = "";
    await carregarCRM();
  } catch (e) { addMsg("Não consegui apagar agora. Tente de novo.", "bot erro"); }
}

function saudar() {
  addMsg("Olá! Sou a Prisma, assistente virtual da Solar Prisma (empresa fictícia de energia solar para empresas). Vou entender o seu caso para um consultor preparar um estudo gratuito. Como posso te chamar e qual o ramo da sua empresa?", "bot");
}

el("form").addEventListener("submit", (e) => { e.preventDefault(); enviar(el("campo").value); });
el("btn-apagar").addEventListener("click", apagar);
SUGESTOES.forEach((s) => {
  const b = criar("button", null, s); b.type = "button";
  b.onclick = () => enviar(s); el("sugestoes").appendChild(b);
});
const ROTEIRO = [
  "Meu nome é Renato Alves e a empresa é Têxtil Fio Azul",
  "Somos uma indústria têxtil e ficamos em Blumenau",
  "A conta de luz fica em torno de R$ 18 mil por mês",
  "Queremos fechar em 2 meses, eu decido sozinho e o galpão é próprio",
  "Meu e-mail é renato@exemplo.com.br",
  "Pode ser amanhã de manhã por WhatsApp",
];
async function reproduzirExemplo() {
  const b = el("btn-exemplo"); if (b) b.disabled = true;
  for (const m of ROTEIRO) { await enviar(m); await new Promise((ok) => setTimeout(ok, 500)); }
}
{
  const b = criar("button", "exemplo", "Ver uma conversa de exemplo"); b.id = "btn-exemplo"; b.type = "button";
  b.onclick = reproduzirExemplo; el("sugestoes").appendChild(b);
}
saudar();
carregarCRM();
if (new URLSearchParams(location.search).get("demo") === "1") { mostrarAlerta.fixo = true; reproduzirExemplo(); }
setInterval(carregarCRM, 4000);
