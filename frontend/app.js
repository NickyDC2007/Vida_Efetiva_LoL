"use strict";
/*
 * Front end: 4 modos de uso (Ouro geral, Contra o time inimigo, Comparar itens, Modo livre).
 * Lê o formulário, chama a API e mostra a recomendação, os gráficos, a melhor build com
 * itens reais e, num painel lateral, "Como a solução foi escolhida".
 * Sem framework: HTML + CSS + JavaScript puro, servido pelo próprio FastAPI.
 */

// =============================================================== utilidades
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const _fmts = {};
function fmt(v, casas = 0) {
  if (v == null || !Number.isFinite(v)) return "—";
  if (Math.abs(v) < 0.5 * 10 ** -casas) v = 0; // evita "-0"
  _fmts[casas] ||= new Intl.NumberFormat("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });
  return _fmts[casas].format(v);
}
const pct = (v, casas = 0) => fmt(100 * v, casas) + "%";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// ---- LaTeX (KaTeX). Sem internet, mostra o código LaTeX como texto. ----
const texNum = (v, casas = 0) => fmt(v, casas).replace(/,/g, "{,}");
function texSig(v, sig = 4) {
  if (!Number.isFinite(v)) return "?";
  if (v === 0) return "0";
  const e = Math.floor(Math.log10(Math.abs(v)));
  if (e < -3 || e >= 6) return `${texNum(v / 10 ** e, sig - 1)} \\times 10^{${e}}`;
  return texNum(v, Math.max(0, sig - 1 - e));
}
function renderTex(raiz) {
  $$("[data-tex]", raiz).forEach((el) => {
    if (window.katex) {
      window.katex.render(el.dataset.tex, el, { displayMode: !("inline" in el.dataset), throwOnError: false });
    } else {
      el.textContent = el.dataset.tex;
    }
  });
}
const T = (latex, inline = false) => `<span class="${inline ? "" : "formula"}" ${inline ? "data-inline" : ""} data-tex="${esc(latex)}"></span>`;

// ---- API ----
async function api(caminho, opcoes = {}) {
  const init = { ...opcoes };
  if (init.body && !(init.body instanceof FormData)) init.headers = { "Content-Type": "application/json" };
  let r;
  try {
    r = await fetch(caminho, init);
  } catch {
    throw new Error("Não consegui falar com o servidor. Ele está rodando?");
  }
  if (r.status === 204) return null;
  const corpo = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(corpo.erro || `Erro ${r.status} no servidor.`);
  return corpo;
}

// Vida efetiva mista (mesma fórmula do back end), usada só para o "antes da compra".
const vidaEfetiva = (H, A, MR, pf, pm, pv) => H / (pf / (1 + A / 100) + pm / (1 + MR / 100) + pv);

// ================================================================== estado
const estado = {
  modo: "ouro",
  campeao: "Malphite",
  inimigos: ["Darius", "LeeSin", "Ahri", "Jinx", "Thresh"],
  itens: new Set(["1028", "1029", "1033", "1011", "1031", "1057"]),
  porId: new Map(), porTexto: new Map(), listaItens: [], porItem: new Map(),
  patch: "16.23.1",
  ultimo: null, ultimaEntrada: null, seq: 0,
  alvoSeletor: null, classeFiltro: "",
};
const MODOS_OTIMIZACAO = ["ouro", "time", "livre"];

// ---- imagens do Data Dragon: snapshot local (/dd) com a CDN da Riot como reserva ----
const cdn = (tipo, id) => `https://ddragon.leagueoflegends.com/cdn/${estado.patch}/img/${tipo}/${id}.png`;
const tagImg = (tipo, id, classe = "", alt = "") =>
  `<img class="${classe}" src="/dd/${tipo}/${encodeURIComponent(id)}.png" data-cdn="${cdn(tipo, id)}" alt="${esc(alt)}" loading="lazy"${tipo === "item" ? ` data-item="${esc(id)}"` : ""}>`;
function trocarImg(el, tipo, id) {
  el.dataset.cdn = cdn(tipo, id);
  el.src = `/dd/${tipo}/${encodeURIComponent(id)}.png`;
}
document.addEventListener("error", (ev) => {
  const el = ev.target;
  if (el.tagName === "IMG" && el.dataset.cdn && el.src !== el.dataset.cdn) el.src = el.dataset.cdn;
}, true);

// ============================================================ formulário
function numero(sel) {
  const v = $(sel).value.trim();
  return v === "" ? null : Number(v.replace(",", "."));
}

function entradaBase() {
  if (estado.modo === "livre") return { H0: numero("#H0"), A0: numero("#A0"), MR: numero("#MR") ?? 0 };
  return {
    campeao: estado.campeao,
    nivel: +$("#nivel").value,
    vida_extra: numero("#vida-extra") ?? 0,
    armadura_extra: numero("#armadura-extra") ?? 0,
    rm_extra: numero("#rm-extra") ?? 0,
  };
}

function danoSliders() {
  const fis = +$("#p-fisico").value, ver = +$("#p-verdadeiro").value;
  return { p_f: fis / 100, p_m: (100 - fis - ver) / 100, p_v: ver / 100 };
}

function aplicarModo() {
  $$(".modo").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.modo === estado.modo)));
  $$("[data-modos]").forEach((el) => { el.hidden = !el.dataset.modos.split(" ").includes(estado.modo); });
  try { localStorage.setItem("modo", estado.modo); } catch { /* sem armazenamento: tudo bem */ }
}

function pintarBarra(barra, legenda, pf, pm, pv) {
  $$(`${barra} span`).forEach((s, i) => {
    const w = [pf, pm, pv][i] * 100;
    s.style.width = w + "%";
    s.style.display = w > 0.05 ? "" : "none";
  });
  $(legenda).innerHTML =
    `<span><i class="fisico"></i>Físico ${pct(pf)}</span><span><i class="magico"></i>Mágico ${pct(pm)}</span><span><i class="verdadeiro"></i>Verdadeiro ${pct(pv)}</span>`;
}

function atualizarDano() {
  const fis = +$("#p-fisico").value;
  const ver = $("#p-verdadeiro");
  ver.max = String(100 - fis);
  if (+ver.value > 100 - fis) ver.value = String(100 - fis);
  $("#saida-fisico").value = fis;
  $("#saida-verdadeiro").value = ver.value;
  const d = danoSliders();
  pintarBarra("#barra-dano", "#legenda-dano", d.p_f, d.p_m, d.p_v);
}

function mostrarErro(msg) {
  const el = $("#aviso");
  el.textContent = msg || "";
  el.classList.toggle("visivel", !!msg);
  // resultados antigos ficam esmaecidos enquanto a entrada estiver inválida
  $(".resultados").classList.toggle("desatualizado", !!msg);
}

const calcular = debounce(async () => {
  const id = ++estado.seq;
  try {
    if (estado.modo === "itens") {
      if (!estado.itens.size) {
        mostrarErro(null);
        $("#manchete-itens").textContent = "Escolha pelo menos um item na grade.";
        $("#ranking").innerHTML = "";
        $("#notas-itens").innerHTML = "";
        return;
      }
      const corpo = { ...entradaBase(), ...danoSliders(), itens: [...estado.itens] };
      const r = await api("/api/compare-items", { method: "POST", body: JSON.stringify(corpo) });
      if (id !== estado.seq) return;
      mostrarErro(null);
      renderBase(r.entrada);
      renderRanking(r);
      renderPassosItens(r);
      return;
    }
    let dano = danoSliders();
    if (estado.modo === "time") {
      if (!estado.inimigos.length) throw new Error("Escolha pelo menos um campeão inimigo.");
      const t = await api(`/api/team-damage?ids=${estado.inimigos.map(encodeURIComponent).join(",")}`);
      if (id !== estado.seq) return;
      pintarBarra("#barra-time", "#legenda-time", t.p_f, t.p_m, t.p_v);
      dano = { p_f: t.p_f, p_m: t.p_m, p_v: t.p_v };
    }
    const entrada = { ...entradaBase(), G: numero("#G"), ...dano };
    const [r, b] = await Promise.all([
      api("/api/optimize", { method: "POST", body: JSON.stringify(entrada) }),
      api("/api/best-build", { method: "POST", body: JSON.stringify(entrada) }),
    ]);
    if (id !== estado.seq) return; // chegou uma resposta mais nova
    estado.ultimo = r;
    estado.ultimaEntrada = entrada;
    mostrarErro(null);
    renderizar(r);
    renderBuild(b);
  } catch (err) {
    if (id === estado.seq) mostrarErro(err.message);
  }
}, 200);

// ================================================================ gráficos
function ticks(min, max, n = 5) {
  const bruto = (max - min) / n || 1;
  const mag = 10 ** Math.floor(Math.log10(bruto));
  const passo = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((p) => p >= bruto);
  const out = [];
  for (let v = Math.floor(min / passo) * passo; v <= Math.ceil(max / passo) * passo + passo * 1e-9; v += passo) {
    out.push(+v.toFixed(10));
  }
  return out;
}

/** Gráfico de linha em SVG com mira + dica ao passar o mouse (ou tocar). */
function grafico(el, cfg) {
  const W = Math.max(300, Math.round(el.clientWidth || 640));
  const H = cfg.altura || 280;
  const m = { t: 22, r: 20, b: 48, l: 64 };
  const iw = W - m.l - m.r;
  const ih = H - m.t - m.b;
  const { xs, ys } = cfg;
  const xDom = [xs[0], xs[xs.length - 1]];
  if (xDom[1] === xDom[0]) xDom[1] = xDom[0] + 1;
  let yt;
  if (cfg.yDom) {
    yt = ticks(cfg.yDom[0], cfg.yDom[1], 5);
  } else {
    const lo = Math.min(...ys), hi = Math.max(...ys);
    const pad = (hi - lo) * 0.1 || Math.abs(hi) * 0.05 || 1;
    yt = ticks(lo - pad, hi + pad * 2.2, 5);
  }
  const yDom = [yt[0], yt[yt.length - 1]];
  const xt = ticks(xDom[0], xDom[1], Math.max(3, Math.min(8, Math.floor(iw / 85))))
    .filter((v) => v >= xDom[0] - 1e-9 && v <= xDom[1] + 1e-9);
  const sx = (v) => m.l + ((v - xDom[0]) / (xDom[1] - xDom[0])) * iw;
  const sy = (v) => m.t + ih - ((v - yDom[0]) / (yDom[1] - yDom[0])) * ih;

  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(cfg.titulo)}">`;
  for (const f of cfg.faixas || []) {
    const x0 = sx(f.de), x1 = sx(f.ate);
    s += `<rect class="faixa" x="${x0}" y="${m.t}" width="${Math.max(0, x1 - x0)}" height="${ih}"/>`;
    if (x1 - x0 > 110) s += `<text class="rotulo fraco" x="${(x0 + x1) / 2}" y="${m.t + ih / 2}" text-anchor="middle">${esc(f.rotulo)}</text>`;
  }
  for (const v of yt) {
    s += `<line class="linha-grade" x1="${m.l}" x2="${W - m.r}" y1="${sy(v)}" y2="${sy(v)}"/>`;
    s += `<text class="tick" x="${m.l - 8}" y="${sy(v) + 4}" text-anchor="end">${esc(cfg.fmtY(v))}</text>`;
  }
  if (cfg.linhaZero && yDom[0] < 0 && yDom[1] > 0) {
    s += `<line class="linha-base" x1="${m.l}" x2="${W - m.r}" y1="${sy(0)}" y2="${sy(0)}"/>`;
  }
  s += `<line class="linha-base" x1="${m.l}" x2="${W - m.r}" y1="${m.t + ih}" y2="${m.t + ih}"/>`;
  for (const v of xt) {
    s += `<text class="tick" x="${sx(v)}" y="${m.t + ih + 18}" text-anchor="middle">${esc(cfg.fmtX(v))}</text>`;
  }
  s += `<text class="rotulo-eixo" x="${m.l + iw / 2}" y="${H - 8}" text-anchor="middle">${esc(cfg.rotuloX)}</text>`;
  s += `<text class="rotulo-eixo" transform="translate(14 ${m.t + ih / 2}) rotate(-90)" text-anchor="middle">${esc(cfg.rotuloY)}</text>`;
  const d = xs.map((x, i) => `${i ? "L" : "M"}${sx(x).toFixed(1)},${sy(ys[i]).toFixed(1)}`).join("");
  s += `<path class="curva" d="${d}"/>`;
  for (const mk of cfg.marcadores || []) {
    const cx = sx(mk.x), cy = sy(mk.y);
    s += mk.principal
      ? `<rect class="ponto-otimo" x="${cx - 6}" y="${cy - 6}" width="12" height="12" transform="rotate(45 ${cx} ${cy})"/>`
      : `<circle class="ponto" cx="${cx}" cy="${cy}" r="4.5"/>`;
    if (!mk.rotulo) continue;
    // centraliza no ponto, mas empurra para dentro da área do gráfico se não couber
    const larg = mk.rotulo.length * (mk.principal ? 6.9 : 6.2);
    const tx = Math.min(Math.max(cx - larg / 2, m.l + 4), W - m.r - larg);
    const ly = mk.abaixo || cy - 14 < m.t + 4 ? cy + 22 : cy - 14;
    s += `<text class="rotulo${mk.principal ? "" : " fraco"}" x="${tx}" y="${ly}" text-anchor="start">${esc(mk.rotulo)}</text>`;
  }
  s += `<line class="mira" x1="0" x2="0" y1="${m.t}" y2="${m.t + ih}" style="display:none"/>`;
  s += `<circle class="ponto mira-ponto" r="4.5" style="display:none"/>`;
  s += `<rect class="alvo" x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent"/>`;
  s += `</svg><div class="dica"></div>`;
  el.innerHTML = s;

  const svg = $("svg", el), alvo = $(".alvo", el), mira = $(".mira", el), mp = $(".mira-ponto", el), dica = $(".dica", el);
  const mover = (ev) => {
    const ret = svg.getBoundingClientRect();
    const k = W / ret.width;
    const xv = xDom[0] + (((ev.clientX - ret.left) * k - m.l) / iw) * (xDom[1] - xDom[0]);
    let i = 0;
    for (let j = 1; j < xs.length; j++) if (Math.abs(xs[j] - xv) < Math.abs(xs[i] - xv)) i = j;
    const cx = sx(xs[i]), cy = sy(ys[i]);
    mira.setAttribute("x1", cx); mira.setAttribute("x2", cx); mira.style.display = "";
    mp.setAttribute("cx", cx); mp.setAttribute("cy", cy); mp.style.display = "";
    dica.innerHTML = cfg.dica(i);
    dica.style.display = "block";
    const esq = cx / k, topo = cy / k, lw = dica.offsetWidth;
    dica.style.left = (esq + 14 + lw > ret.width ? esq - 14 - lw : esq + 14) + "px";
    dica.style.top = Math.max(0, topo - 46) + "px";
  };
  alvo.addEventListener("pointermove", mover);
  alvo.addEventListener("pointerdown", mover);
  alvo.addEventListener("pointerleave", () => {
    mira.style.display = mp.style.display = dica.style.display = "none";
  });
}

function tabela(colunas, linhas, classeLinha = () => "") {
  const cab = colunas.map((c) => `<th class="${c.n ? "n" : ""}">${c.t}</th>`).join("");
  const corpo = linhas.map((l, i) => `<tr class="${classeLinha(l, i)}">${colunas.map((c) => `<td class="${c.n ? "n" : ""}">${c.v(l, i)}</td>`).join("")}</tr>`).join("");
  return `<table><thead><tr>${cab}</tr></thead><tbody>${corpo}</tbody></table>`;
}

// ============================================================== renderização
function renderizar(r) {
  renderBase(r.entrada);
  renderRecomendacao(r);
  renderGraficoF(r);
  renderPassos(r);
  renderComparacao(r);
  renderSensibilidade(r);
  if (!estado.formulasDesenhadas) {
    renderFormulasGerais(r.formulas);
    estado.formulasDesenhadas = true;
  }
}

const ICONE = {
  vida: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.5s-7.5-4.6-7.5-10.4A4.1 4.1 0 0 1 12 7.6a4.1 4.1 0 0 1 7.5 2.5c0 5.8-7.5 10.4-7.5 10.4z"/></svg>',
  armadura: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.8l7.5 3v5.4c0 5.1-3.4 8.6-7.5 10.2-4.1-1.6-7.5-5.1-7.5-10.2V5.8z"/></svg>',
  rm: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.8l7.5 3v5.4c0 5.1-3.4 8.6-7.5 10.2-4.1-1.6-7.5-5.1-7.5-10.2V5.8z"/><path class="detalhe" d="M9 12.2a3 3 0 1 1 3 3"/></svg>',
};

function renderBase(e) {
  if (!e.campeao) return;
  const b = e.base;
  const celula = (classe, icone, rotulo, total, base, extra, casas) => `
    <div class="stat ${classe}">${icone}
      <span><small>${rotulo}</small><strong class="num">${fmt(total, casas)}</strong>
      <em>${extra ? `${fmt(base, casas)} + ${fmt(extra, casas)} de itens` : `base no nível ${e.nivel}`}</em></span>
    </div>`;
  const agora = vidaEfetiva(e.H0, e.A0, e.MR, e.p_f, e.p_m, e.p_v);
  $("#status-base").innerHTML =
    celula("s-vida", ICONE.vida, "Vida", e.H0, b.H0, e.vida_extra, 0) +
    celula("s-armadura", ICONE.armadura, "Armadura", e.A0, b.A0, e.armadura_extra, 1) +
    celula("s-rm", ICONE.rm, "Resist. mágica", e.MR, b.MR, e.rm_extra, 1) +
    `<p class="ficha-ehp">Hoje ${esc(e.campeao_nome)} aguenta <b class="num">${fmt(agora)}</b> de dano deste time antes de cair <span>(vida efetiva atual)</span>.</p>`;
  $("#nivel-selo").textContent = e.nivel;
}

function renderRecomendacao(r) {
  const e = r.entrada, res = r.resultado, G = e.G, eq = r.equivalencia;
  const x = res.x_otimo, ga = res.ouro_armadura;
  let manchete;
  if (G === 0) manchete = "Sem ouro para gastar: não há o que dividir.";
  else if (res.tipo === "interior") manchete = `Coloque <b>${fmt(x)}</b> de ouro em <b>Vida</b> e <b>${fmt(ga)}</b> em <b>Armadura</b>.`;
  else if (x <= 0) manchete = `Coloque <b>todo o ouro (${fmt(G)})</b> em <b>Armadura</b>.`;
  else manchete = `Coloque <b>todo o ouro (${fmt(G)})</b> em <b>Vida</b>.`;
  $("#manchete").innerHTML = manchete;

  const [b1, b2] = $$("#barra-ouro span");
  const fv = G > 0 ? x / G : 0;
  b1.style.width = 100 * fv + "%"; b1.style.display = fv > 0 ? "" : "none";
  b2.style.width = 100 * (1 - fv) + "%"; b2.style.display = G > 0 && fv < 1 ? "" : "none";
  $("#legenda-ouro").innerHTML = G > 0
    ? `<span><i class="vida"></i>Vida ${fmt(x)} (${pct(fv)})</span><span><i class="armadura"></i>Armadura ${fmt(ga)} (${pct(1 - fv)})</span>`
    : "";

  const antes = vidaEfetiva(e.H0, e.A0, e.MR, e.p_f, e.p_m, e.p_v);
  const meio = res.comparacao.meio_a_meio;
  $("#kpis").innerHTML = [
    ["Vida final", fmt(res.H_otimo), `+${fmt(eq.vida_ganha)} de vida`],
    ["Armadura final", fmt(res.A_otimo, 1), `+${fmt(eq.armadura_ganha, 1)} de armadura`],
    ["Vida efetiva", fmt(res.f_otimo), `antes da compra: ${fmt(antes)}`],
    ["vs. meio a meio", meio ? `+${fmt((100 * (res.f_otimo - meio)) / meio, 1)}%` : "—", `meio a meio: ${fmt(meio)}`],
  ].map(([t, v, s]) => `<div class="kpi"><small>${t}</small><strong>${v}</strong><em>${s}</em></div>`).join("");

  $("#notas").innerHTML = G > 0 ? explicarDivisao(r).map((n) => `<li>${n}</li>`).join("") : "";
}

/** Textos curtos que explicam a divisão em linguagem de jogador. */
function explicarDivisao(r) {
  const e = r.entrada, res = r.resultado, eq = r.equivalencia;
  const g0 = res.ganho_por_ouro_inicial, g1 = res.ganho_por_ouro_otimo;
  const empatados = (a, b) => Math.abs(a - b) <= 0.01 * Math.max(a, b);
  const plural = (n, um, varios) => (Math.round(n) === 1 ? um : varios);
  const notas = [];

  // 1. O que isso significa na loja
  const loja = [];
  if (eq.cristais_rubi >= 0.5) {
    loja.push(`${tagImg("item", "1028", "icone-texto", "")}<b>${fmt(eq.cristais_rubi)}</b> ${plural(eq.cristais_rubi, "Cristal de Rubi", "Cristais de Rubi")}`);
  }
  if (eq.couracas_pano >= 0.5) {
    loja.push(`${tagImg("item", "1029", "icone-texto", "")}<b>${fmt(eq.couracas_pano)}</b> ${plural(eq.couracas_pano, "Couraça de Pano", "Couraças de Pano")}`);
  }
  if (loja.length) {
    notas.push(`<b>Na loja</b>, isso é mais ou menos o mesmo que comprar ${loja.join(" e ")} (150 de vida e 15 de armadura cada, sem efeitos extras).`);
  }

  // 2. Por que essa divisão (rendimento de cada ouro ANTES da compra)
  const vidaVence = g0.vida > g0.armadura;
  if (res.tipo === "interior" && empatados(g0.vida, g0.armadura)) {
    notas.push(`<b>Por que assim?</b> ${esc(e.campeao_nome || "Seu campeão")} já está equilibrado: agora, cada 1 de ouro rende <b>${fmt(g0.vida, 3)}</b> de vida efetiva tanto em Vida quanto em Armadura. Então o ouro é dividido sem favorecer nenhum lado.`);
  } else if (res.tipo === "interior") {
    const [lado, outro, a, b] = vidaVence ? ["Vida", "Armadura", g0.vida, g0.armadura] : ["Armadura", "Vida", g0.armadura, g0.vida];
    notas.push(`<b>Por que assim?</b> Agora, cada 1 de ouro em <b>${lado}</b> rende <b>${fmt(a, 3)}</b> de vida efetiva, contra <b>${fmt(b, 3)}</b> em ${outro}. A compra começa por ${lado}; quanto mais ${lado.toLowerCase()} você tem, menos o próximo ouro rende nela, até empatar com ${outro}.`);
  }

  // 3. Por que parar aqui (rendimento no ponto recomendado)
  if (res.tipo === "interior") {
    notas.push(`<b>Por que parar aqui?</b> Com essa divisão, 1 de ouro rende <b>${fmt(g1.vida, 3)}</b> nos dois lados. Tirar ouro de um para colocar no outro só diminui a vida efetiva: este é o topo da curva.`);
  } else {
    const tudoVida = res.x_otimo > 0;
    const [lado, outro, a, b] = tudoVida ? ["Vida", "Armadura", g1.vida, g1.armadura] : ["Armadura", "Vida", g1.armadura, g1.vida];
    let motivo;
    if (tudoVida && e.p_f < 0.7) motivo = `Só ${pct(e.p_f)} do dano inimigo é físico, e a armadura só protege contra essa parte.`;
    else if (tudoVida) motivo = "Seu campeão já tem bastante armadura para a vida que tem.";
    else motivo = "Seu campeão já tem bastante vida para a armadura que tem.";
    notas.push(`<b>Por que tudo em ${lado}?</b> Mesmo depois de gastar todo o ouro, 1 de ouro em ${lado} ainda renderia <b>${fmt(a, 3)}</b>, mais que os <b>${fmt(b, 3)}</b> de ${outro}. Os dois nunca chegam a empatar dentro do orçamento. ${motivo}`);
  }
  return notas;
}

function renderGraficoF(r) {
  const e = r.entrada, res = r.resultado, c = r.curva, G = e.G;
  const mk = [{ x: res.x_otimo, y: res.f_otimo, principal: true, rotulo: `melhor: ${fmt(res.x_otimo)} em Vida · ${fmt(res.f_otimo)}` }];
  if (G > 0) {
    if (res.x_otimo > 0) mk.push({ x: 0, y: res.comparacao.tudo_em_armadura, rotulo: "tudo em Armadura", abaixo: true });
    if (res.x_otimo < G) mk.push({ x: G, y: res.comparacao.tudo_em_vida, rotulo: "tudo em Vida", abaixo: true });
  }
  grafico($("#grafico-f"), {
    titulo: "Vida efetiva em função do ouro gasto em Vida",
    xs: c.x, ys: c.f, marcadores: mk,
    rotuloX: "ouro gasto em Vida (o resto vai para Armadura)", rotuloY: "vida efetiva",
    fmtX: (v) => fmt(v), fmtY: (v) => fmt(v),
    dica: (i) => `Vida <b>${fmt(c.x[i])}</b> · Armadura <b>${fmt(G - c.x[i])}</b><br>vida efetiva <b>${fmt(c.f[i])}</b>`,
  });
  const idx = [...new Set(Array.from({ length: 11 }, (_, k) => Math.round((k * (c.x.length - 1)) / 10)))];
  $("#dados-f").innerHTML = tabela(
    [{ t: "Ouro em Vida", n: 1, v: (i) => fmt(c.x[i]) }, { t: "Ouro em Armadura", n: 1, v: (i) => fmt(G - c.x[i]) },
     { t: "Vida efetiva f(x)", n: 1, v: (i) => fmt(c.f[i], 1) }, { t: "f'(x)", n: 1, v: (i) => fmt(c.df[i], 4) }],
    idx);
}

function raizesReais([a, b, c]) {
  if (Math.abs(a) < 1e-12) return Math.abs(b) < 1e-15 ? [] : [-c / b];
  const disc = b * b - 4 * a * c;
  if (disc < 0) return [];
  const s = Math.sqrt(disc);
  return [(-b - s) / (2 * a), (-b + s) / (2 * a)].sort((p, q) => p - q);
}

function polinomioTex([a, b, c]) {
  const termos = [[a, "x^2"], [b, "x"], [c, ""]].filter(([k]) => Math.abs(k) >= 1e-12);
  if (!termos.length) return "0 = 0";
  return termos.map(([k, v], i) => {
    const sinal = k < 0 ? "-" : i ? "+" : "";
    return `${i ? ` ${sinal} ` : sinal}${texSig(Math.abs(k))}\\,${v}`;
  }).join("") + " = 0";
}

function renderPassos(r) {
  const e = r.entrada, res = r.resultado, G = e.G;
  const soFisico = e.p_f === 1;
  const H = `H(x) = ${texNum(e.H0, 1)} + \\frac{x}{${texNum(e.c_H, 3)}}`;
  const A = `A(x) = ${texNum(e.A0, 1)} + \\frac{${texNum(G)} - x}{${texNum(e.c_A, 0)}}`;
  const f = soFisico
    ? "f(x) = H(x)\\left(1 + \\frac{A(x)}{100}\\right)"
    : `f(x) = \\dfrac{H(x)}{\\dfrac{${texNum(e.p_f, 2)}}{1 + A(x)/100} + \\dfrac{${texNum(e.p_m, 2)}}{1 + ${texNum(e.MR, 1)}/100} + ${texNum(e.p_v, 2)}}`;

  const passos = [];
  passos.push(`<h3>O que estamos maximizando</h3>
    <p>${T("x", true)} = ouro em Vida, entre 0 e ${T(`G = ${texNum(G)}`, true)}. O resto, ${T("G - x", true)}, vai para Armadura.</p>
    ${T(H)}
    ${T(A)}
    ${T(f)}
    <p class="mudo">Vida é o tamanho do tanque; armadura é a economia do motor. Os dois se multiplicam, por isso o melhor costuma ser equilibrar.
    ${soFisico ? "" : "Como parte do dano inimigo não é físico, a armadura só protege contra a fração física."}</p>`);

  const coefs = r.equacao_critica;
  const raizes = raizesReais(coefs);
  let p2 = `<h3>Derivada: onde a curva fica plana</h3>
    <p>No topo da curva a inclinação é zero. O SymPy deriva ${T("f(x)", true)} e resolve ${T("f'(x) = 0", true)}.
    Juntando tudo numa fração, basta zerar o numerador, que é um polinômio de grau no máximo 2:</p>
    ${T(polinomioTex(coefs))}`;
  if (raizes.length) {
    p2 += `<p>${raizes.map((x0) => {
      const dentro = x0 > 0 && x0 < G;
      return `${T(`x \\approx ${texNum(x0, 1)}`, true)} ${dentro ? '<span class="dentro">dentro de [0, G]</span>' : '<span class="fora">fora de [0, G]</span>'}`;
    }).join(" &nbsp;·&nbsp; ")}</p>`;
  } else {
    p2 += `<p>A equação não tem solução real: ${T("f'(x)", true)} nunca zera, então não há ponto crítico.</p>`;
  }
  if (soFisico) {
    const bruto = (G + e.c_A * (100 + e.A0) - e.c_H * e.H0) / 2;
    p2 += `<p>Com só dano físico a equação é de 1º grau e tem fórmula fechada:</p>
      ${T(`x^* = \\frac{G + c_A(100 + A_0) - c_H H_0}{2} = \\frac{${texNum(G)} + ${texNum(e.c_A)}\\cdot${texNum(100 + e.A0, 1)} - ${texNum(e.c_H, 3)}\\cdot${texNum(e.H0, 1)}}{2} = ${texNum(bruto, 1)}`)}`;
  }
  passos.push(p2);

  const cands = [...res.candidatos].sort((a, b) => a.x - b.x);
  const melhor = Math.max(...cands.map((c) => c.f));
  passos.push(`<h3>Candidatos: pontos críticos e bordas</h3>
    <p>Pelo Teorema de Weierstrass, uma função contínua num intervalo fechado sempre tem máximo, e ele está num ponto crítico ou numa borda (${T("x = 0", true)} ou ${T("x = G", true)}). Comparamos todos:</p>
    <div class="tabela-rolagem">${tabela(
      [{ t: "x (ouro em Vida)", n: 1, v: (c) => fmt(c.x, 1) }, { t: "Ouro em Armadura", n: 1, v: (c) => fmt(G - c.x, 1) },
       { t: "f(x)", n: 1, v: (c) => fmt(c.f, 1) }, { t: "Origem", v: (c) => esc(c.origem) },
       { t: "", v: (c) => (c.f === melhor ? '<span class="marca-vencedor">maior f(x)</span>' : "") }],
      cands, (c) => (c.f === melhor ? "vencedor" : ""))}</div>`);

  let p4 = `<h3>Classificação: é mesmo um máximo?</h3>`;
  if (res.tipo === "interior") {
    p4 += `${T(`f'(x^*) \\approx 0 \\qquad f''(x^*) = ${texSig(res.d2f_otimo, 3)} < 0`)}
      <p><b>Teste da 2ª derivada:</b> ${T("f'' < 0", true)} significa curva virada para baixo, como o topo de um morro: é um máximo.
      <b>Teste da 1ª derivada:</b> antes de ${T("x^*", true)} a derivada é positiva (comprar Vida ainda compensa) e depois fica negativa (passa a compensar Armadura).</p>`;
  } else if (G > 0) {
    const lado = res.x_otimo <= 0 ? "Armadura" : "Vida";
    p4 += `${T(`f'(${res.x_otimo <= 0 ? "0" : "G"}) = ${texSig(res.df_otimo, 3)}`)}
      <p>O máximo está na <b>borda</b>. A derivada na borda mostra que, se desse, valeria a pena colocar ainda mais ouro em ${lado}, mas o orçamento acabou.
      Por isso o teste da 2ª derivada não se aplica aqui: quem decide é o <b>teste dos extremos</b>.</p>`;
  } else {
    p4 += "<p>Com orçamento zero o intervalo é um único ponto.</p>";
  }
  passos.push(p4);

  passos.push(`<h3>Em resumo</h3><ul class="resumo">${res.justificativa.map((j) => `<li>${esc(j)}</li>`).join("")}</ul>`);

  const ol = $("#passos");
  ol.innerHTML = passos.map((p) => `<li>${p}</li>`).join("");
  renderTex(ol);
}

function renderFormulasGerais(fm) {
  const el = $("#formulas-gerais");
  el.innerHTML = [`f(x) = ${fm.f}`, `f'(x) = ${fm.df}`, `f''(x) = ${fm.d2f}`, `x^* = ${fm.x_estrela}`, `\\text{misto: } f(x) = ${fm.f_misto}`]
    .map((l) => T(l)).join("");
  renderTex(el);
}

function renderComparacao(r) {
  const res = r.resultado, G = r.entrada.G, cmp = res.comparacao;
  const linhas = [
    { nome: "Recomendado (ótimo)", x: res.x_otimo, f: cmp.otimo, otimo: true },
    { nome: "Meio a meio", x: G / 2, f: cmp.meio_a_meio },
    { nome: "Tudo em Vida", x: G, f: cmp.tudo_em_vida },
    { nome: "Tudo em Armadura", x: 0, f: cmp.tudo_em_armadura },
  ];
  const max = Math.max(...linhas.map((l) => l.f));
  $("#comparacao").innerHTML = tabela(
    [{ t: "Estratégia", v: (l) => l.nome }, { t: "Ouro em Vida", n: 1, v: (l) => fmt(l.x) },
     { t: "Vida efetiva", v: (l) => `<span class="barrinha" style="width:${(120 * l.f) / max}px"></span> <span class="num">${fmt(l.f)}</span>` },
     { t: "vs. recomendado", n: 1, v: (l) => (l.otimo ? "—" : `${fmt((100 * (l.f - cmp.otimo)) / cmp.otimo, 1)}%`) }],
    linhas, (l) => (l.otimo ? "vencedor" : ""));
}

function faixasBorda(xs, ys, G) {
  const faixas = [];
  for (const [teste, rotulo] of [[(y) => y >= G - 0.5, "todo o ouro em Vida"], [(y) => y <= 0.5, "todo o ouro em Armadura"]]) {
    let ini = null;
    ys.forEach((y, i) => {
      if (teste(y) && ini === null) ini = i;
      if ((!teste(y) || i === ys.length - 1) && ini !== null) {
        const fim = teste(y) ? i : i - 1;
        if (fim > ini) faixas.push({ de: xs[ini], ate: xs[fim], rotulo });
        ini = null;
      }
    });
  }
  return faixas;
}

function renderSensibilidade(r) {
  const e = r.entrada, res = r.resultado, G = e.G, sens = r.sensibilidade;
  if (G <= 0) { $("#grafico-sens").innerHTML = '<p class="vazio">Sem orçamento, não há o que analisar.</p>'; return; }
  const xs = sens.map((s) => 100 * s.p_f), ys = sens.map((s) => s.x_otimo);
  grafico($("#grafico-sens"), {
    titulo: "Ouro ótimo em Vida conforme a fração de dano físico",
    xs, ys, yDom: [0, G * 1.12], faixas: faixasBorda(xs, ys, G),
    marcadores: [{ x: 100 * e.p_f, y: res.x_otimo, principal: true, rotulo: `seu cenário: ${fmt(100 * e.p_f)}% físico` }],
    rotuloX: "dano físico do time inimigo (%)", rotuloY: "ouro ótimo em Vida",
    fmtX: (v) => `${fmt(v)}%`, fmtY: (v) => fmt(v),
    dica: (i) => `${fmt(xs[i])}% físico<br>Vida <b>${fmt(ys[i])}</b> · Armadura <b>${fmt(G - ys[i])}</b>`,
  });
  $("#dados-sens").innerHTML = tabela(
    [{ t: "Dano físico", n: 1, v: (s) => pct(s.p_f) }, { t: "Ouro em Vida", n: 1, v: (s) => fmt(s.x_otimo) },
     { t: "Ouro em Armadura", n: 1, v: (s) => fmt(G - s.x_otimo) }, { t: "Vida efetiva", n: 1, v: (s) => fmt(s.f_otimo) }],
    sens.filter((_, i) => i % 4 === 0));
}

// ========================================================= build com itens
function renderBuild(b) {
  const el = $("#build");
  const [melhor, ...outras] = b.combinacoes;
  $("#build-sub").textContent =
    `Combinação de itens reais que cabe no seu ouro e dá a maior vida efetiva. ` +
    `${fmt(b.combinacoes_avaliadas)} combinações testadas entre ${b.itens_considerados} itens.`;
  if (!melhor) {
    el.innerHTML = '<p class="vazio">Nenhum item defensivo cabe nesse orçamento (o mais barato custa 300 de ouro).</p>';
    return;
  }
  const ent = estado.ultimaEntrada || {};
  const dif = (100 * (melhor.vida_efetiva - b.otimo_continuo)) / b.otimo_continuo;
  const subiu = (100 * (melhor.vida_efetiva - b.vida_efetiva_antes)) / b.vida_efetiva_antes;
  let h = `<div class="build-principal">${melhor.itens.map((i, k) =>
    `${k ? '<span class="mais">+</span>' : ""}${tagImg("item", i.id, "", i.nome)}`).join("")}</div>`;
  h += `<p class="build-nomes">${melhor.itens.map((i) => esc(i.nome)).join(" + ")}</p>`;

  // números principais em blocos, como os da recomendação
  const blocos = [
    ["Custo", fmt(melhor.custo), melhor.sobra > 0 ? `sobram ${fmt(melhor.sobra)}` : "usa todo o ouro"],
    ["Vida", `+${fmt(melhor.vida)}`, "somando os itens"],
    ["Armadura", `+${fmt(melhor.armadura)}`, "somando os itens"],
  ];
  if (melhor.resist_magica) blocos.push(["Resist. mágica", `+${fmt(melhor.resist_magica)}`, "somando os itens"]);
  blocos.push(["Vida efetiva", fmt(melhor.vida_efetiva), `era ${fmt(b.vida_efetiva_antes)} (+${fmt(subiu)}%)`]);
  h += `<div class="kpis kpis-build">${blocos.map(([t, v, s]) => `<div class="kpi"><small>${t}</small><strong>${v}</strong><em>${s}</em></div>`).join("")}</div>`;

  // por que a build real fica acima ou abaixo da divisão ideal do modelo
  // o que puxa a build real para baixo e o que puxa para cima, em relação ao modelo
  const contra = [], favor = [];
  if (melhor.itens.length === 6 && melhor.sobra >= 300) {
    contra.push(`o inventário só tem 6 espaços, então <b>${fmt(melhor.sobra)}</b> de ouro ficam sem uso`);
  }
  if (melhor.eficiencia_pct < 99) {
    contra.push(`os atributos desses itens valeriam só <b>${fmt(melhor.valor_atributos)}</b> de ouro em itens básicos (<b>${fmt(melhor.eficiencia_pct)}%</b> do preço); o resto paga efeitos como regeneração, escudos e lentidão, que a vida efetiva não mede`);
  } else if (melhor.eficiencia_pct > 101) {
    favor.push(`esses itens entregam mais atributos do que o mesmo ouro compraria em itens básicos (<b>${fmt(melhor.eficiencia_pct)}%</b> do preço)`);
  }
  if (melhor.resist_magica && ent.p_m > 0) {
    favor.push(`a resistência mágica protege contra os ${pct(ent.p_m)} de dano mágico, que a divisão só entre Vida e Armadura não aproveita`);
  }
  const frase = (lista) => lista.join("; e ");
  let explica;
  if (Math.abs(dif) < 0.5) {
    explica = `esta build fica praticamente igual à divisão ideal do modelo (${fmt(b.otimo_continuo)}).`;
  } else if (dif < 0) {
    explica = `esta build fica <b>${fmt(-dif, 1)}% abaixo</b> da divisão ideal do modelo, que daria ${fmt(b.otimo_continuo)} comprando Vida e Armadura avulsas. ` +
      (contra.length ? `Por quê: ${frase(contra)}.` : "") +
      (favor.length ? ` Ponto a favor, que não chega a compensar: ${frase(favor)}.` : "");
  } else {
    explica = `esta build fica <b>${fmt(dif, 1)}% acima</b> da divisão ideal do modelo (${fmt(b.otimo_continuo)}). ` +
      (favor.length ? `Por quê: ${frase(favor)}.` : "") +
      (contra.length ? ` Mesmo assim, ${frase(contra)}.` : "");
  }
  h += `<p class="build-explica"><b>Comparando com o modelo:</b> ${explica}</p>`;
  if (outras.length) {
    h += `<div class="tabela-rolagem" style="margin-top:12px">${tabela([
      { t: "Outras opções", v: (c) => `<span class="build-alt">${c.itens.map((i) => tagImg("item", i.id, "mini-icone", i.nome)).join("")}</span>` },
      { t: "Custo", n: 1, v: (c) => fmt(c.custo) },
      { t: "Vida efetiva", n: 1, v: (c) => fmt(c.vida_efetiva) },
    ], outras)}</div>`;
  }
  el.innerHTML = h;
}

// =========================================================== comparar itens
function renderRanking(r) {
  const [melhor] = r.itens;
  const max = Math.max(...r.itens.map((i) => i.ganho_por_1000), 1e-9);
  $("#manchete-itens").innerHTML =
    `<b>${esc(melhor.nome)}</b> é o que mais rende: +${fmt(melhor.ganho_por_1000)} de vida efetiva a cada 1.000 de ouro.`;
  const g = r.ganho_por_ouro;
  $("#notas-itens").innerHTML = [
    `Sua vida efetiva agora: <b>${fmt(r.vida_efetiva_antes)}</b>.`,
    `Neste momento, 1 de ouro em Vida rende <b>${fmt(g.vida, 3)}</b> e 1 de ouro em Armadura rende <b>${fmt(g.armadura, 3)}</b> (são as derivadas da vida efetiva). Por isso itens de <b>${g.vida >= g.armadura ? "Vida" : "Armadura"}</b> tendem a render mais agora.`,
    `"Aproveitamento" compara o item com o mesmo ouro dividido da melhor forma entre Vida e Armadura. Acima de 100%: o item é mais barato que os atributos avulsos ou traz RM útil.`,
  ].map((n) => `<li>${n}</li>`).join("");
  $("#ranking").innerHTML = tabela([
    { t: "Item", v: (i) => `<span class="celula-item">${tagImg("item", i.id, "mini-icone", "")}${esc(i.nome)}</span>` },
    { t: "Preço", n: 1, v: (i) => fmt(i.ouro_total) },
    { t: "Atributos", v: (i) => [i.vida && `${fmt(i.vida)} vida`, i.armadura && `${fmt(i.armadura)} arm.`, i.resist_magica && `${fmt(i.resist_magica)} RM`].filter(Boolean).join(" · ") },
    { t: "Ganho", n: 1, v: (i) => `+${fmt(i.ganho)}` },
    { t: "Por 1.000 de ouro", v: (i) => `<span class="barrinha" style="width:${(110 * Math.max(0, i.ganho_por_1000)) / max}px"></span> <span class="num">${fmt(i.ganho_por_1000)}</span>` },
    { t: "Aproveitamento", n: 1, v: (i) => (i.aproveitamento_pct == null ? "—" : `${fmt(i.aproveitamento_pct)}%`) },
  ], r.itens, (_, k) => (k === 0 ? "vencedor" : ""));
}

function renderPassosItens(r) {
  const e = r.entrada, [melhor] = r.itens;
  const E = `E(H, A, MR) = \\dfrac{H}{\\dfrac{${texNum(e.p_f, 2)}}{1 + A/100} + \\dfrac{${texNum(e.p_m, 2)}}{1 + MR/100} + ${texNum(e.p_v, 2)}}`;
  const passos = [
    `<h3>A vida efetiva do seu campeão</h3>
     <p>Com o dano escolhido, a vida efetiva de quem tem vida ${T("H", true)}, armadura ${T("A", true)} e resistência mágica ${T("MR", true)} é:</p>
     ${T(E)}
     <p>Agora: ${T(`E(${texNum(e.H0, 0)};\\ ${texNum(e.A0, 1)};\\ ${texNum(e.MR, 1)}) = ${texNum(r.vida_efetiva_antes, 0)}`, true)}.</p>`,
    `<h3>Ganho de cada item</h3>
     <p>Somamos os atributos do item e calculamos de novo. A diferença é o ganho; dividindo pelo preço, sabemos quanto cada 1.000 de ouro rende.</p>
     ${T(`\\text{ganho} = E(H + h_i,\\ A + a_i,\\ MR + r_i) - E(H, A, MR)`)}
     <p>Exemplo, ${esc(melhor.nome)}: ganho de ${T(`${texNum(melhor.ganho, 0)}`, true)} por ${fmt(melhor.ouro_total)} de ouro, ou ${T(`${texNum(melhor.ganho_por_1000, 0)}`, true)} a cada 1.000.</p>`,
    `<h3>Comparação com o ótimo do modelo</h3>
     <p>Para o mesmo ouro do item, o modelo de derivadas acha a melhor divisão entre Vida e Armadura (resolvendo ${T("f'(x) = 0", true)}). O aproveitamento é ganho do item ÷ ganho desse ótimo.</p>`,
    `<h3>Onde entra a derivada</h3>
     <p>As derivadas parciais dizem quanto 1 de ouro rende em cada atributo, no estado atual:</p>
     ${T(`\\frac{1}{c_H}\\frac{\\partial E}{\\partial H} = ${texNum(r.ganho_por_ouro.vida, 3)} \\qquad \\frac{1}{c_A}\\frac{\\partial E}{\\partial A} = ${texNum(r.ganho_por_ouro.armadura, 3)}`)}
     <p>O lado com o número maior é onde o próximo ouro deve ir. No ótimo do modelo os dois ficam iguais.</p>`,
  ];
  const ol = $("#passos");
  ol.innerHTML = passos.map((p) => `<li>${p}</li>`).join("");
  renderTex(ol);
}

// ============================================================ campeões
function atualizarCartao() {
  const c = estado.porId.get(estado.campeao);
  if (!c) return;
  trocarImg($("#retrato"), "champion", c.id);
  $("#nome-campeao").textContent = c.nome;
  $("#titulo-campeao").textContent = c.titulo;
  const nomes = Object.fromEntries(CLASSES);
  $("#classes-campeao").innerHTML = c.classes.split("|").map((k) => `<i>${esc(nomes[k] || k)}</i>`).join("");
}

const CLASSES = [["", "Todos"], ["Tank", "Tanque"], ["Fighter", "Lutador"], ["Assassin", "Assassino"],
  ["Mage", "Mago"], ["Marksman", "Atirador"], ["Support", "Suporte"]];

function montarSeletor(campeoes) {
  $("#chips-classe").innerHTML = CLASSES.map(([v, t]) =>
    `<button type="button" data-classe="${v}" aria-pressed="${v === "" ? "true" : "false"}">${t}</button>`).join("");
  $("#grade-campeoes").innerHTML = campeoes.map((c) =>
    `<button type="button" class="opcao-campeao" data-id="${esc(c.id)}" data-nome="${esc(c.nome.toLowerCase())}" data-classes="${esc(c.classes)}">${tagImg("champion", c.id, "", "")}<span>${esc(c.nome)}</span></button>`).join("");
}

function filtrarCampeoes() {
  const q = $("#busca-campeao").value.trim().toLowerCase();
  $$(".opcao-campeao").forEach((b) => {
    const ok = b.dataset.nome.includes(q) && (!estado.classeFiltro || b.dataset.classes.split("|").includes(estado.classeFiltro));
    b.hidden = !ok;
  });
}

function abrirSeletor(alvo) {
  estado.alvoSeletor = alvo;
  $("#titulo-seletor").textContent = alvo === "eu" ? "Escolha o seu campeão" : "Escolha o campeão inimigo";
  $("#busca-campeao").value = "";
  filtrarCampeoes();
  $("#seletor").showModal();
  $("#busca-campeao").focus();
}

function escolherCampeao(id) {
  if (estado.alvoSeletor === "eu") {
    estado.campeao = id;
    atualizarCartao();
  } else {
    const i = estado.alvoSeletor;
    if (i < estado.inimigos.length) estado.inimigos[i] = id;
    else estado.inimigos.push(id);
    renderSlots();
  }
  $("#seletor").close();
  calcular();
}

function renderSlots() {
  let h = "";
  for (let i = 0; i < 5; i++) {
    const id = estado.inimigos[i];
    const c = id && estado.porId.get(id);
    h += c
      ? `<button type="button" class="slot cheio" data-slot="${i}" title="Trocar ${esc(c.nome)}">${tagImg("champion", c.id, "", "")}<span class="slot-nome">${esc(c.nome)}</span><span class="tirar" data-tirar="${i}" title="Tirar do time">✕</span></button>`
      : `<button type="button" class="slot" data-slot="${estado.inimigos.length}" aria-label="Adicionar inimigo">+</button>`;
    if (!c) break; // só um espaço vazio por vez, logo depois dos preenchidos
  }
  $("#slots").innerHTML = h;
}

// ================================================================== itens
function montarGradeItens() {
  const lista = estado.listaItens.filter((i) => i.categoria !== "inicial");
  $("#grade-itens").innerHTML = lista.map((i) =>
    `<button type="button" class="item-icone" data-id="${i.id}" data-item="${i.id}" data-nome="${esc(i.nome.toLowerCase())}" aria-pressed="${estado.itens.has(i.id)}" aria-label="${esc(i.nome)}, ${fmt(i.ouro_total)} de ouro">${tagImg("item", i.id, "", i.nome)}</button>`).join("");
  atualizarContagemItens();
}

function atualizarContagemItens() {
  $$(".item-icone").forEach((b) => b.setAttribute("aria-pressed", String(estado.itens.has(b.dataset.id))));
  $("#contagem-itens").textContent = `${estado.itens.size} de 12 itens escolhidos.`;
}

// ======================================== descrição do item (ao passar o mouse)
function conteudoDicaItem(id) {
  const it = estado.porItem.get(String(id));
  if (!it) return null;
  // descricao_html já vem limpa do servidor (só <span class="dd-..."> e <br>)
  return `
    <div class="dica-item-topo">
      ${tagImg("item", it.id, "", "").replace(" data-item=", " data-x=")}
      <div><b>${esc(it.nome)}</b>
        <span class="preco"><svg class="moeda" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5.5"/></svg>${fmt(it.ouro_total)}</span>
      </div>
    </div>
    <div class="dica-item-desc">${it.descricao_html || ""}</div>
    ${it.resumo ? `<p class="dica-item-resumo">${esc(it.resumo)}</p>` : ""}
    <p class="dica-item-rodape">Vida, armadura e RM deste item valem <b>${fmt(it.eficiencia_defensiva_pct)}%</b> do preço em itens básicos.</p>`;
}

function ligarDicaItens() {
  const dica = $("#dica-item");
  let atual = null;
  const posicionar = (x, y) => {
    const w = dica.offsetWidth, h = dica.offsetHeight;
    let esq = x + 18, topo = y + 18;
    if (esq + w > innerWidth - 8) esq = Math.max(8, x - w - 18);
    if (topo + h > innerHeight - 8) topo = Math.max(8, innerHeight - h - 8);
    dica.style.left = esq + "px";
    dica.style.top = topo + "px";
  };
  const mostrar = (el, x, y) => {
    if (el !== atual) {
      const html = conteudoDicaItem(el.dataset.item);
      if (!html) return;
      dica.innerHTML = html;
      dica.hidden = false;
      atual = el;
    }
    posicionar(x, y);
  };
  const esconder = () => { dica.hidden = true; atual = null; };
  // eventos de mouse (no celular o navegador os gera ao tocar no item)
  document.addEventListener("mouseover", (ev) => {
    const el = ev.target.closest("[data-item]");
    if (el) mostrar(el, ev.clientX, ev.clientY);
  });
  document.addEventListener("mousemove", (ev) => {
    if (!atual) return;
    if (!atual.contains(ev.target)) return esconder();
    posicionar(ev.clientX, ev.clientY);
  });
  document.addEventListener("mouseout", (ev) => {
    if (atual && !atual.contains(ev.relatedTarget)) esconder();
  });
  document.addEventListener("focusin", (ev) => {
    const el = ev.target.closest("[data-item]");
    if (!el) return esconder();
    const ret = el.getBoundingClientRect();
    mostrar(el, ret.right, ret.top);
  });
  window.addEventListener("scroll", esconder, { passive: true });
}

// ================================================================ cenários
function avisarCenarios(texto, erro = false) {
  const el = $("#msg-cenarios");
  el.textContent = texto;
  el.classList.toggle("erro", erro);
}

async function carregarCenarios() {
  try {
    const lista = await api("/api/scenarios");
    const el = $("#tabela-cenarios");
    if (!lista.length) {
      el.innerHTML = '<p class="vazio">Nenhum cenário salvo ainda. Ajuste o formulário e clique em <b>Salvar</b>.</p>';
      return;
    }
    el.innerHTML = tabela([
      { t: "Nome", v: (c) => esc(c.nome || `Cenário ${c.id}`) },
      { t: "Campeão", v: (c) => (c.campeao && estado.porId.has(c.campeao)
        ? `<span class="celula-item">${tagImg("champion", c.campeao, "mini-icone", "")}${esc(estado.porId.get(c.campeao).nome)} (nv. ${c.nivel ?? "?"})</span>`
        : "manual") },
      { t: "Ouro", n: 1, v: (c) => fmt(c.G) },
      { t: "Dano F/M/V", n: 1, v: (c) => `${fmt(100 * c.p_f)}/${fmt(100 * c.p_m)}/${fmt(100 * c.p_v)}` },
      { t: "Ouro em Vida", n: 1, v: (c) => fmt(c.x_otimo) },
      { t: "Vida efetiva", n: 1, v: (c) => fmt(c.f_otimo) },
      { t: "Salvo em", v: (c) => new Date(c.criado_em).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) },
      { t: "", v: (c) => `<button type="button" data-abrir="${c.id}">Abrir</button> <button type="button" class="perigo" data-excluir="${c.id}">Excluir</button>` },
    ], lista);
    $$("[data-abrir]", el).forEach((b) => b.addEventListener("click", () => abrirCenario(lista.find((c) => c.id === +b.dataset.abrir))));
    $$("[data-excluir]", el).forEach((b) => b.addEventListener("click", () => excluirCenario(lista.find((c) => c.id === +b.dataset.excluir))));
  } catch (err) {
    $("#tabela-cenarios").innerHTML = `<p class="aviso visivel">${esc(err.message)}</p>`;
  }
}

async function abrirCenario(c) {
  if (c.campeao && estado.porId.has(c.campeao) && c.nivel) {
    const base = await api(`/api/champions/${encodeURIComponent(c.campeao)}?nivel=${c.nivel}`);
    estado.modo = "ouro";
    estado.campeao = c.campeao;
    atualizarCartao();
    $("#nivel").value = c.nivel;
    $("#nivel-saida").value = c.nivel;
    $("#vida-extra").value = Math.max(0, +(c.H0 - base.H0).toFixed(1));
    $("#armadura-extra").value = Math.max(0, +(c.A0 - base.A0).toFixed(1));
    $("#rm-extra").value = Math.max(0, +(c.MR - base.MR).toFixed(1));
  } else {
    estado.modo = "livre";
    $("#H0").value = +c.H0.toFixed(1);
    $("#A0").value = +c.A0.toFixed(1);
    $("#MR").value = +c.MR.toFixed(1);
  }
  $("#G").value = c.G;
  $("#G-faixa").value = Math.min(c.G, 30000);
  $("#p-fisico").value = Math.round(100 * c.p_f);
  $("#p-verdadeiro").value = Math.round(100 * c.p_v);
  $("#nome-cenario").value = c.nome || "";
  aplicarModo();
  atualizarDano();
  calcular();
  avisarCenarios(`Cenário "${c.nome || c.id}" carregado.`);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function excluirCenario(c) {
  if (!confirm(`Excluir o cenário "${c.nome || c.id}"? Isso não pode ser desfeito.`)) return;
  try {
    await api(`/api/scenarios/${c.id}`, { method: "DELETE" });
    avisarCenarios("Cenário excluído.");
    carregarCenarios();
  } catch (err) {
    avisarCenarios(err.message, true);
  }
}

async function salvarCenario() {
  const msg = $("#msg-salvar");
  if (!estado.ultimaEntrada) return;
  try {
    const c = await api("/api/scenarios", { method: "POST", body: JSON.stringify({ ...estado.ultimaEntrada, nome: $("#nome-cenario").value.trim() || null }) });
    msg.textContent = `Salvo como "${c.nome || `Cenário ${c.id}`}".`;
    mostrarErro(null);
    carregarCenarios();
  } catch (err) {
    msg.textContent = "";
    mostrarErro(err.message);
  }
}

async function importarArquivo(ev) {
  const arq = ev.target.files[0];
  if (!arq) return;
  const dados = new FormData();
  dados.append("arquivo", arq);
  try {
    const r = await api("/api/scenarios/import", { method: "POST", body: dados });
    avisarCenarios(`${r.importados} cenário(s) importado(s) e recalculado(s).` +
      (r.erros.length ? ` ${r.erros.length} com problema: ${r.erros.map((e) => `linha ${e.linha} (${e.erro})`).join("; ")}.` : ""));
    carregarCenarios();
  } catch (err) {
    avisarCenarios(err.message, true);
  } finally {
    ev.target.value = "";
  }
}

// ================================================================== início
function ligarEventos() {
  ligarDicaItens();
  $$(".modo").forEach((b) => b.addEventListener("click", () => {
    estado.modo = b.dataset.modo;
    aplicarModo();
    calcular();
  }));

  $("#form").addEventListener("input", (ev) => {
    const id = ev.target.id;
    if (id === "nome-cenario" || id === "busca-item") return;
    if (id === "G-faixa") $("#G").value = ev.target.value;
    if (id === "G") $("#G-faixa").value = Math.min(+ev.target.value || 0, 30000);
    if (id === "nivel") $("#nivel-saida").value = $("#nivel-selo").textContent = ev.target.value;
    if (id === "p-fisico" || id === "p-verdadeiro") atualizarDano();
    calcular();
  });


  // campeão e time inimigo
  $("#trocar-campeao").addEventListener("click", () => abrirSeletor("eu"));
  $("#slots").addEventListener("click", (ev) => {
    const tirar = ev.target.closest("[data-tirar]");
    if (tirar) {
      estado.inimigos.splice(+tirar.dataset.tirar, 1);
      renderSlots();
      calcular();
      return;
    }
    const slot = ev.target.closest("[data-slot]");
    if (slot) abrirSeletor(+slot.dataset.slot);
  });
  $("#grade-campeoes").addEventListener("click", (ev) => {
    const b = ev.target.closest(".opcao-campeao");
    if (b) escolherCampeao(b.dataset.id);
  });
  $("#busca-campeao").addEventListener("input", filtrarCampeoes);
  $("#busca-campeao").addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter") return;
    const primeiro = $$(".opcao-campeao").find((b) => !b.hidden);
    if (primeiro) escolherCampeao(primeiro.dataset.id);
  });
  $("#chips-classe").addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-classe]");
    if (!b) return;
    estado.classeFiltro = b.dataset.classe;
    $$("#chips-classe button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    filtrarCampeoes();
  });

  // itens
  $("#grade-itens").addEventListener("click", (ev) => {
    const b = ev.target.closest(".item-icone");
    if (!b) return;
    const id = b.dataset.id;
    if (estado.itens.has(id)) estado.itens.delete(id);
    else if (estado.itens.size < 12) estado.itens.add(id);
    atualizarContagemItens();
    calcular();
  });
  $("#busca-item").addEventListener("input", (ev) => {
    const q = ev.target.value.trim().toLowerCase();
    $$(".item-icone").forEach((b) => { b.hidden = !b.dataset.nome.includes(q); });
  });
  $$("[data-itens]").forEach((b) => b.addEventListener("click", () => {
    estado.itens = new Set(b.dataset.itens ? b.dataset.itens.split(",") : []);
    atualizarContagemItens();
    calcular();
  }));

  // painéis (dialog): botão fechar e clique fora
  $("#abrir-explicacao").addEventListener("click", () => $("#gaveta").showModal());
  $$("dialog").forEach((d) => d.addEventListener("click", (ev) => {
    if (ev.target === d || ev.target.closest("[data-fechar]")) d.close();
  }));

  $("#salvar").addEventListener("click", salvarCenario);
  $("#nome-cenario").addEventListener("keydown", (ev) => { if (ev.key === "Enter") salvarCenario(); });
  $("#importar").addEventListener("change", importarArquivo);
  window.addEventListener("resize", debounce(() => {
    if (!estado.ultimo || !MODOS_OTIMIZACAO.includes(estado.modo)) return;
    renderGraficoF(estado.ultimo);
    renderSensibilidade(estado.ultimo);
  }, 150));
}

async function iniciar() {
  try {
    const salvo = localStorage.getItem("modo");
    if (["ouro", "time", "itens", "livre"].includes(salvo)) estado.modo = salvo;
  } catch { /* sem armazenamento: começa em "Ouro geral" */ }
  // links diretos para a demo: #modo=itens, #modo=time&explicacao
  const link = new URLSearchParams(location.hash.slice(1));
  if (["ouro", "time", "itens", "livre"].includes(link.get("modo"))) estado.modo = link.get("modo");
  if (link.has("explicacao")) setTimeout(() => $("#gaveta").showModal(), 1500);
  ligarEventos();
  aplicarModo();
  atualizarDano();
  try {
    const [saude, campeoes, itens] = await Promise.all([api("/api/health"), api("/api/champions"), api("/api/items")]);
    estado.patch = saude.patch;
    $("#selo-patch").textContent = `Data Dragon · patch ${saude.patch}`;
    for (const c of campeoes) {
      estado.porId.set(c.id, c);
      estado.porTexto.set(c.nome.toLowerCase(), c);
    }
    estado.listaItens = itens;
    estado.porItem = new Map(itens.map((i) => [String(i.id), i]));
    montarSeletor(campeoes);
    montarGradeItens();
    atualizarCartao();
    renderSlots();
  } catch (err) {
    mostrarErro(err.message);
  }
  calcular();
  carregarCenarios();
}

document.addEventListener("DOMContentLoaded", iniciar);
