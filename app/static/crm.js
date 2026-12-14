"use strict";
const filtros = () => ({ busca: el("f-busca").value.trim(), faixa: el("f-faixa").value, status: el("f-status").value });
const query = () => {
  const p = new URLSearchParams();
  Object.entries(filtros()).forEach(([k, v]) => v && p.set(k, v));
  return p;
};
let abertos = new Set();

function linha(l) {
  const tr = criar("tr", "linha " + l.faixa);
  tr.tabIndex = 0;
  const nota = criar("td"); nota.appendChild(criar("span", "nota " + l.faixa, String(l.nota)));
  const faixa = criar("td"); faixa.appendChild(selo(l.faixa));
  const lead = criar("td"); lead.append(criar("strong", null, l.empresa || "-"), criar("div", "meta", l.nome || ""));
  const etapa = criar("td"); etapa.appendChild(criar("span", "etapa " + l.status, ROTULO_STATUS[l.status] || l.status));
  tr.append(nota, faixa, lead, criar("td", null, l.segmento || "-"), criar("td", null, l.cidade || "-"),
            criar("td", "num", brl(l.conta_luz)), criar("td", null, l.prazo_meses == null ? "-" : l.prazo_meses === 0 ? "imediato" : l.prazo_meses + " m"),
            criar("td", null, ROTULO_PAPEL[l.papel_decisao] || "-"), criar("td", null, l.contato || "-"), etapa,
            criar("td", null, quando(l.atualizado_em)));
  const det = criar("tr", "detalhe"); det.hidden = !abertos.has(l.id);
  const td = criar("td"); td.colSpan = 11;
  const ul = criar("ul", "motivos");
  ((l.motivos && l.motivos.itens) || []).forEach((i) => {
    const li = criar("li");
    li.append(criar("b", null, `${i.criterio} ${i.pontos}/${i.maximo}`), document.createTextNode(" - " + i.motivo));
    ul.appendChild(li);
  });
  ((l.motivos && l.motivos.observacoes) || []).forEach((o) => ul.appendChild(criar("li", "obs", o)));
  const extra = [l.canal ? "Canal de entrada: " + l.canal : "", l.contato_agendado ? `Contato combinado: ${l.contato_agendado} (${(l.canal_contato || "").replace("_", " ")})` : ""].filter(Boolean).join(" · ");
  td.append(criar("div", "det-tit", `Nota ${l.nota}/100 - por que?`), ul, criar("div", "meta", extra));
  det.appendChild(td);
  const alternar = () => { det.hidden = !det.hidden; det.hidden ? abertos.delete(l.id) : abertos.add(l.id); };
  tr.addEventListener("click", alternar);
  tr.addEventListener("keydown", (e) => { if (e.key === "Enter") alternar(); });
  return [tr, det];
}

async function carregar() {
  try {
    const p = query(); p.set("limite", "500");
    const r = await fetch("/api/crm/leads?" + p, { cache: "no-store" });
    if (!r.ok) return;
    const { leads, funil } = await r.json();
    desenharFunil(el("funil"), funil);
    el("corpo").replaceChildren(...leads.flatMap(linha));
    el("vazio").hidden = leads.length > 0;
    el("resumo").textContent = `${leads.length} lead(s) na lista · ${funil.quentes} quentes, ${funil.mornos} mornos, ${funil.frios} frios no total`;
    const q = query().toString();
    el("baixar-xlsx").href = "/api/crm/exportar?formato=xlsx" + (q ? "&" + q : "");
    el("baixar-csv").href = "/api/crm/exportar?formato=csv" + (q ? "&" + q : "");
  } catch (e) { /* mantém a tela */ }
}

["f-busca", "f-faixa", "f-status"].forEach((id) => el(id).addEventListener("input", carregar));
el("filtros").addEventListener("submit", (e) => e.preventDefault());
carregar();
setInterval(carregar, 10000);
