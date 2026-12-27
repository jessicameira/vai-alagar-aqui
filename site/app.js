/* Vai alagar aqui? — endereço -> bairro (Nominatim) -> previsão (Open-Meteo) -> probabilidade (API/PostgreSQL)
   Panorama: previsão no centro de cada bairro -> mapa colorido, atalhos e faixa de alerta. */
"use strict";

// preenchidos por carregarDados(), a partir da API (/api/dados e /api/contornos), que lê o PostgreSQL
let D;
let GEO;
let TIPOS_LOGRADOURO;
const CAIXA_CURITIBA = "-49.40,-25.34,-49.18,-25.65"; // oeste, norte, leste, sul
const ALIASES_BAIRRO = {
  "CIDADE INDUSTRIAL DE CURITIBA": "CIDADE INDUSTRIAL",
  "CIC": "CIDADE INDUSTRIAL",
  "SAO BRAS": "SAO BRAZ",
  "VILA ISABEL": "VILA IZABEL",
  "ECOVILLE": "MOSSUNGUE",
};
const NIVEIS = [
  { ate: 10, nome: "Risco baixo", curto: "Baixo", classe: "baixo", cor: "#0aac23" },
  { ate: 20, nome: "Risco moderado", curto: "Moderado", classe: "moderado", cor: "#fbb315" },
  { ate: 35, nome: "Risco alto", curto: "Alto", classe: "alto", cor: "#f18a59" },
  { ate: Infinity, nome: "Risco muito alto", curto: "Muito alto", classe: "muito-alto", cor: "#dc3c3d" },
];
const RECOMENDACOES = {
  "baixo": [
    "Sem chuva relevante para alagamento. Bom momento para tirar lixo e folhas de calhas e bueiros perto de casa.",
    "Viu um bueiro entupido? Registre na Central 156 — é isso que alimenta este mapa.",
  ],
  "moderado": [
    "Acompanhe a previsão ao longo do dia: a chuva pode aumentar.",
    "Evite deixar o carro em ruas que costumam acumular água.",
    "Bueiro entupido ou rua alagando? Avise a Central 156.",
  ],
  "alto": [
    "Não atravesse ruas alagadas, a pé ou de carro: a correnteza e buracos escondidos são perigosos.",
    "Deixe documentos, remédios e eletrônicos em lugar alto.",
    "Se a água entrar em casa, desligue a energia elétrica e vá para um lugar seguro.",
  ],
  "muito-alto": [
    "Evite sair durante a chuva forte e fique longe de rios, córregos e valetas.",
    "Deixe documentos, remédios e eletrônicos em lugar alto e combine com a família um lugar seguro para ir.",
    "Se a água entrar em casa, desligue a energia elétrica e saia. Em risco imediato, ligue 199 (Defesa Civil) ou 193 (Bombeiros).",
  ],
};

// ?simular=40 -> finge 40 mm de chuva (dia + anterior) em todos os dias e bairros; para testes e apresentação
const SIMULAR = (() => {
  const v = Number(new URLSearchParams(location.search).get("simular"));
  return Number.isFinite(v) && v > 0 ? v : null;
})();

const $ = (id) => document.getElementById(id);
let mapaLocal = null, marcador = null, contornoLocal = null;
let mapaGeral = null, camadaBairros = null;
let panorama = null;   // { chave: [ {data, chuvaJanela}, ... ] } para hoje e amanhã
let diaPanorama = 0;
let localAtual = null; // { lat, lon, endereco, rua }

// ------------------------------------------------------------------ texto

function normalizar(texto) {
  return String(texto ?? "")
    .normalize("NFD").replace(/[̀-ͯ]/g, "")
    .toUpperCase().replace(/[^A-Z0-9 ]/g, " ")
    .replace(/\s+/g, " ").trim();
}

function normalizarRua(nome) {
  let palavras = normalizar(nome).split(" ");
  while (palavras.length > 1 && TIPOS_LOGRADOURO.has(palavras[0])) palavras = palavras.slice(1);
  return palavras.join(" ");
}

const pct = (p) => `${Math.round(p * 100)}%`;
const mm = (v) => `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mm`;

// ------------------------------------------------------------------ bairro

function encontrarBairro(candidato) {
  const n = normalizar(candidato);
  if (!n) return null;
  if (D.bairros[n]) return n;
  if (ALIASES_BAIRRO[n]) return ALIASES_BAIRRO[n];
  // nome do bairro contido no texto (ex.: "RUA X CIDADE INDUSTRIAL"); o mais longo vence
  const achados = Object.keys(D.bairros).filter((b) => ` ${n} `.includes(` ${b} `));
  return achados.sort((a, b) => b.length - a.length)[0] ?? null;
}

function bairroDoResultado(r) {
  const a = r.address ?? {};
  const candidatos = [a.suburb, a.neighbourhood, a.quarter, a.city_district];
  if (["suburb", "neighbourhood", "quarter"].includes(r.addresstype)) candidatos.unshift(r.name);
  for (const c of candidatos) {
    const b = encontrarBairro(c);
    if (b) return b;
  }
  return null;
}

// ------------------------------------------------------------------ cálculo

function faixaDe(chuvaMm) {
  let f = 0;
  D.faixas_mm.forEach((limite, i) => { if (chuvaMm >= limite) f = i; });
  return f;
}

function riscoDe(chave, chuvaJanela) {
  const b = D.bairros[chave];
  const faixa = faixaDe(chuvaJanela);
  const prob = b.prob[faixa];
  const aumento = (prob - b.prob[0]) * 100;
  return { faixa, prob, aumento, nivel: NIVEIS.find((n) => aumento <= n.ate) };
}

function descricaoFaixa(faixa) {
  const nome = D.nomes_faixas[faixa].replace(/\s*\(.*\)/, "").toLowerCase(); // "Fraca (1–10 mm)" -> "fraca"
  return faixa === 0 ? nome : `chuva ${nome}`;
}

// ------------------------------------------------------------------ serviços externos

// Regras de uso do Nominatim: no máximo 1 consulta por segundo e reaproveitar resultados.
const cacheEnderecos = new Map();
let ultimaConsultaNominatim = 0;

async function consultarNominatim(consulta) {
  const chave = normalizar(consulta);
  if (cacheEnderecos.has(chave)) return cacheEnderecos.get(chave);
  const espera = ultimaConsultaNominatim + 1100 - Date.now();
  if (espera > 0) await new Promise((ok) => setTimeout(ok, espera));
  ultimaConsultaNominatim = Date.now();
  const url = "https://nominatim.openstreetmap.org/search?" + new URLSearchParams({
    q: `${consulta}, Curitiba`, format: "jsonv2", addressdetails: "1", limit: "8",
    countrycodes: "br", viewbox: CAIXA_CURITIBA, bounded: "1", "accept-language": "pt-BR",
  });
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`Serviço de endereços respondeu ${resp.status}`);
  const lista = await resp.json();
  cacheEnderecos.set(chave, lista);
  return lista;
}

async function geocodificar(texto) {
  const semNumero = texto.replace(/\d+/g, " ").replace(/\s*,\s*(,\s*)+/g, ", ").trim();
  for (const consulta of [...new Set([texto, semNumero])].filter(Boolean)) {
    const lista = await consultarNominatim(consulta);
    if (lista.length) return lista;
  }
  return [];
}

/** Previsão diária para um ou vários pontos. Devolve, por ponto, os dias a partir de hoje
    com a chuva da janela (dia + dia anterior). */
async function previsao(pontos, dias = 7) {
  const url = "https://api.open-meteo.com/v1/forecast?" + new URLSearchParams({
    latitude: pontos.map((p) => p[0]).join(","),
    longitude: pontos.map((p) => p[1]).join(","),
    daily: "precipitation_sum,precipitation_probability_max",
    timezone: "America/Sao_Paulo", past_days: "1", forecast_days: String(dias),
  });
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`Previsão respondeu ${resp.status}`);
  const corpo = await resp.json();
  return (Array.isArray(corpo) ? corpo : [corpo]).map(({ daily: d }) => {
    if (SIMULAR !== null) d.precipitation_sum = d.precipitation_sum.map(() => SIMULAR / 2);
    const saida = [];
    for (let i = 1; i < d.time.length; i++) {
      const hoje = d.precipitation_sum[i] ?? 0;
      const ontem = d.precipitation_sum[i - 1] ?? 0;
      saida.push({ data: d.time[i], chuvaDia: hoje, chuvaJanela: hoje + ontem,
                   probChuva: d.precipitation_probability_max[i] });
    }
    return saida;
  });
}

// ------------------------------------------------------------------ elementos reutilizáveis

function chipBairro(chave, risco) {
  const botao = document.createElement("button");
  botao.type = "button";
  botao.className = "chip";
  botao.title = `${risco.nivel.nome}: ${pct(risco.prob)} de chance`;
  botao.innerHTML = `<span class="ponto" style="background:${risco.nivel.cor}"></span><span></span>` +
                    `<span class="chip-prob">${pct(risco.prob)}</span>`;
  botao.children[1].textContent = D.bairros[chave].nome;
  botao.addEventListener("click", () => selecionarBairro(chave));
  return botao;
}

// ------------------------------------------------------------------ panorama da cidade

function riscosDoDia(dia) {
  return Object.entries(panorama)
    .map(([chave, dias]) => ({ chave, chuva: dias[dia].chuvaJanela, ...riscoDe(chave, dias[dia].chuvaJanela) }))
    .sort(maisArriscadoPrimeiro);
}

// primeiro o nível de risco; dentro do mesmo nível, a maior chance
function maisArriscadoPrimeiro(a, b) {
  return NIVEIS.indexOf(b.nivel) - NIVEIS.indexOf(a.nivel) || b.prob - a.prob;
}

function iniciarMapaGeral() {
  if (typeof L === "undefined") { $("mapa-geral").hidden = true; return; }
  mapaGeral = L.map("mapa-geral", { scrollWheelZoom: false, zoomSnap: 0.25 });
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "© OpenStreetMap",
  }).addTo(mapaGeral); // fica em tons de cinza pelo CSS, para as cores de risco se destacarem
  camadaBairros = L.geoJSON(GEO, {
    style: { color: "#ffffff", weight: 1, fillColor: "#c9ced6", fillOpacity: 0.6 },
    onEachFeature: (f, camada) => {
      camada.on("click", () => selecionarBairro(f.properties.bairro));
      camada.on("mouseover", () => camada.setStyle({ weight: 3, color: "#191919" }));
      camada.on("mouseout", () => camada.setStyle({ weight: 1, color: "#ffffff" }));
    },
  }).addTo(mapaGeral);
  mapaGeral.fitBounds(camadaBairros.getBounds(), { padding: [8, 8] });
}

function pintarMapaGeral() {
  if (!camadaBairros) return;
  const riscos = Object.fromEntries(riscosDoDia(diaPanorama).map((r) => [r.chave, r]));
  camadaBairros.eachLayer((camada) => {
    const chave = camada.feature.properties.bairro;
    const r = riscos[chave];
    camada.setStyle({ fillColor: r.nivel.cor, fillOpacity: 0.55 });
    camada.unbindTooltip().bindTooltip(
      `<strong>${D.bairros[chave].nome}</strong><br>${r.nivel.nome} · ${pct(r.prob)} de chance<br>` +
      `Chuva prevista: ${mm(r.chuva)} (dia + anterior)`,
      { sticky: true, className: "dica" },
    );
  });
}

function atualizarPanorama() {
  const riscos = riscosDoDia(diaPanorama);
  const quando = diaPanorama === 0 ? "hoje" : "amanhã";
  const elevados = riscos.filter((r) => r.nivel.classe === "alto" || r.nivel.classe === "muito-alto");
  const chuvaMax = Math.max(...riscos.map((r) => r.chuva));
  $("panorama-sub").textContent = elevados.length
    ? `${elevados.length} bairro(s) com risco alto ${quando}. Chuva prevista de até ${mm(chuvaMax)} (dia + anterior).`
    : `Nenhum bairro com risco alto ${quando}. Chuva prevista de até ${mm(chuvaMax)} (dia + anterior).`;

  $("atalhos-titulo").textContent = `Maior risco ${quando}:`;
  $("atalhos-lista").replaceChildren(...riscos.slice(0, 5).map((r) => chipBairro(r.chave, r)));
  $("atalhos").hidden = false;
  pintarMapaGeral();
}

function atualizarAlerta() {
  // risco alto em hoje OU amanhã -> faixa de alerta; caso contrário ela não aparece
  const porBairro = new Map();
  for (const dia of [0, 1]) {
    for (const r of riscosDoDia(dia)) {
      const atual = porBairro.get(r.chave);
      if (!atual || r.aumento > atual.aumento) porBairro.set(r.chave, { ...r, dia });
    }
  }
  const elevados = [...porBairro.values()]
    .filter((r) => r.nivel.classe === "alto" || r.nivel.classe === "muito-alto")
    .sort(maisArriscadoPrimeiro);
  if (!elevados.length) { $("alerta").hidden = true; return; }

  const muitoAlto = elevados.filter((r) => r.nivel.classe === "muito-alto").length;
  const chuvaMax = Math.max(...elevados.map((r) => r.chuva));
  $("alerta-titulo").textContent =
    `Risco alto de alagamento em ${elevados.length} bairro(s) entre hoje e amanhã` +
    (muitoAlto ? ` — ${muitoAlto} com risco muito alto` : "");
  const texto = $("alerta-texto");
  texto.replaceChildren(`Chuva prevista de até ${mm(chuvaMax)}. Bairros mais afetados: `,
    ...elevados.slice(0, 6).map((r) => chipBairro(r.chave, r)));
  $("alerta").hidden = false;
}

async function carregarPanorama() {
  iniciarMapaGeral();
  const chaves = Object.keys(D.bairros);
  try {
    const resultado = await previsao(chaves.map((c) => D.bairros[c].centro), 2);
    panorama = Object.fromEntries(chaves.map((c, i) => [c, resultado[i]]));
  } catch (e) {
    console.warn(e);
    $("panorama-sub").textContent = "Não foi possível obter a previsão do tempo agora. Busque um endereço para ver o histórico.";
    return;
  }
  atualizarPanorama();
  atualizarAlerta();
}

// ------------------------------------------------------------------ tela de resultado

function mostrarStatus(texto, erro = false) {
  $("status").textContent = texto;
  $("status").classList.toggle("erro", erro);
}

function limparEscolhas() {
  $("opcoes").hidden = true;
  $("opcoes").replaceChildren();
  $("escolha-bairro").hidden = true;
}

function mostrarOpcoes(lista) {
  $("opcoes").replaceChildren(...lista.map((r) => {
    const li = document.createElement("li");
    const botao = document.createElement("button");
    botao.type = "button";
    botao.textContent = r.display_name.replace(/, Região Sul.*$/, "");
    botao.addEventListener("click", () => { limparEscolhas(); usarResultado(r); });
    li.append(botao);
    return li;
  }));
  $("opcoes").hidden = false;
  mostrarStatus("Encontramos mais de um lugar com esse nome. Qual deles?");
}

function pedirBairro() {
  $("escolha-bairro").hidden = false;
  $("bairro-manual").value = "";
  $("bairro-manual").focus();
}

function atualizarMapaLocal(chave, lat, lon, comMarcador) {
  if (typeof L === "undefined") { $("mapa").hidden = true; return; }
  if (!mapaLocal) {
    mapaLocal = L.map("mapa", { scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: "© OpenStreetMap",
    }).addTo(mapaLocal);
  }
  contornoLocal?.remove();
  const feature = GEO.features.find((f) => f.properties.bairro === chave);
  contornoLocal = feature
    ? L.geoJSON(feature, { style: { color: "#257de0", weight: 2, fillOpacity: 0.05 }, interactive: false }).addTo(mapaLocal)
    : null;
  marcador?.remove();
  marcador = comMarcador ? L.marker([lat, lon]).addTo(mapaLocal) : null;
  setTimeout(() => {
    mapaLocal.invalidateSize();
    if (comMarcador) mapaLocal.setView([lat, lon], 15);
    else if (contornoLocal) mapaLocal.fitBounds(contornoLocal.getBounds());
  }, 0);
}

function renderFaixas(bairro, faixaAtual) {
  const maior = Math.max(...bairro.prob, 0.01);
  $("r-faixas").replaceChildren(...bairro.prob.map((p, i) => {
    const tr = document.createElement("tr");
    if (i === faixaAtual) tr.className = "atual";
    tr.innerHTML = `<td></td><td>${pct(p)}</td><td><div class="barra" style="width:${(p / maior) * 100}%"></div></td>`;
    tr.firstChild.textContent = D.nomes_faixas[i] + (i === faixaAtual ? " — hoje" : "");
    return tr;
  }));
}

function renderRua(chave, rua) {
  const caixa = $("r-rua");
  const b = D.bairros[chave];
  $("r-hist-titulo").textContent = rua ? "Histórico da rua" : "Histórico do bairro";
  if (!rua) {
    caixa.innerHTML = `<p class="secundario">No período, o bairro teve
      <strong>${b.ocorrencias.toLocaleString("pt-BR")}</strong> reclamações de alagamento ou bueiro entupido,
      sendo <strong>${b.alagamentos}</strong> de alagamento declarado. Busque um endereço para ver o histórico da rua.</p>`;
    return;
  }
  caixa.innerHTML = `<p class="secundario">Consultando o histórico da rua…</p>`;
  const pedido = (renderRua.pedido = {}); // ignora respostas de buscas anteriores
  historicoRua(normalizarRua(rua), chave).then((h) => {
    if (renderRua.pedido !== pedido) return;
    if (!h.total) {
      caixa.innerHTML = `<p class="secundario">Nenhuma reclamação de alagamento ou bueiro entupido registrada
        nesta rua, neste bairro, entre ${D.periodo[0]} e ${D.periodo[1]}.</p>`;
      return;
    }
    caixa.innerHTML = `
      <div class="rua-numeros">
        <div><strong>${h.total}</strong>reclamações</div>
        <div><strong>${h.chuvoso}</strong>em dias de chuva</div>
        <div><strong>${h.alagamentos}</strong>de alagamento declarado</div>
      </div>
      <p class="secundario">Entre ${D.periodo[0]} e ${D.periodo[1]}. Última em ${h.ultima}.</p>`;
  }).catch((e) => {
    console.error(e);
    if (renderRua.pedido === pedido) {
      caixa.innerHTML = `<p class="secundario">Não foi possível consultar o histórico da rua agora.</p>`;
    }
  });
}

function renderDias(chave, dias) {
  $("r-dias").replaceChildren(...dias.map((d, i) => {
    const r = riscoDe(chave, d.chuvaJanela);
    const data = new Date(`${d.data}T12:00`);
    const nome = i === 0 ? "Hoje" : data.toLocaleDateString("pt-BR", { weekday: "short" }).replace(".", "");
    const div = document.createElement("div");
    div.className = "dia" + (i === 0 ? " hoje" : "");
    div.title = `${r.nivel.nome}. Chuva prevista no dia: ${mm(d.chuvaDia)}` +
      (d.probChuva != null ? ` (${d.probChuva}% de chance de chover)` : "");
    div.innerHTML = `<div class="nome">${nome}</div>
      <div class="secundario">${data.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })}</div>
      <div class="chuva">${mm(d.chuvaJanela)}</div>
      <div class="prob">${pct(r.prob)}</div>
      <div class="faixa-cor" style="background:${r.nivel.cor}" aria-label="${r.nivel.nome}"></div>`;
    return div;
  }));
}

function renderRecomendacoes(classe) {
  $("r-recomendacoes-cartao").hidden = !classe;
  if (!classe) return;
  $("r-recomendacoes").replaceChildren(...RECOMENDACOES[classe].map((t) => {
    const li = document.createElement("li");
    li.textContent = t;
    return li;
  }));
}

async function render(chave) {
  const b = D.bairros[chave];
  const local = localAtual;
  $("r-bairro").textContent = b.nome;
  $("r-endereco").textContent = local.endereco;
  $("resultado").hidden = false;
  atualizarMapaLocal(chave, local.lat, local.lon, Boolean(local.rua));
  renderRua(chave, local.rua);
  $("resultado").scrollIntoView({ behavior: "smooth", block: "start" });

  mostrarStatus("Consultando a previsão do tempo…");
  let dias = null;
  try { [dias] = await previsao([[local.lat, local.lon]]); } catch (e) { console.warn(e); }
  if (localAtual !== local) return; // o usuário já buscou outro lugar

  const nivelEl = $("r-nivel");
  if (dias) {
    const hoje = dias[0];
    const r = riscoDe(chave, hoje.chuvaJanela);
    nivelEl.textContent = r.nivel.nome;
    nivelEl.className = `nivel ${r.nivel.classe}`;
    $("r-prob").textContent = pct(r.prob);
    $("r-explica").textContent =
      `Chuva prevista: ${mm(hoje.chuvaJanela)} entre ontem e hoje — ${descricaoFaixa(r.faixa)}. ` +
      `Num dia sem chuva, a chance neste bairro é de ${pct(b.prob[0])}.`;
    renderDias(chave, dias);
    renderFaixas(b, r.faixa);
    renderRecomendacoes(r.nivel.classe);
    $("r-dias").hidden = false;
    $("r-sem-previsao").hidden = true;
  } else {
    nivelEl.textContent = "Sem previsão";
    nivelEl.className = "nivel";
    $("r-prob").textContent = "—";
    $("r-explica").textContent = `Num dia sem chuva, a chance neste bairro é de ${pct(b.prob[0])}.`;
    renderFaixas(b, -1);
    renderRecomendacoes(null);
    $("r-dias").hidden = true;
    $("r-sem-previsao").hidden = false;
  }
  mostrarStatus("");
}

function atualizarUrl(busca) {
  const params = new URLSearchParams({ q: busca });
  if (SIMULAR !== null) params.set("simular", SIMULAR);
  history.replaceState(null, "", `?${params}`);
}

function selecionarBairro(chave) {
  limparEscolhas();
  const [lat, lon] = D.bairros[chave].centro;
  localAtual = { lat, lon, endereco: "Previsão para o centro do bairro", rua: null };
  $("endereco").value = D.bairros[chave].nome;
  atualizarUrl(D.bairros[chave].nome);
  render(chave);
}

function usarResultado(r) {
  const a = r.address ?? {};
  localAtual = {
    lat: Number(r.lat), lon: Number(r.lon),
    endereco: r.display_name.replace(/, Região Sul.*$/, ""),
    rua: a.road ?? a.pedestrian ?? a.footway ?? null,
  };
  const chave = bairroDoResultado(r);
  if (!chave) {
    mostrarStatus("Endereço encontrado, mas não conseguimos identificar o bairro.");
    pedirBairro();
    return;
  }
  render(chave);
}

async function buscar(evento) {
  evento.preventDefault();
  const texto = $("endereco").value.trim();
  if (!texto) return;
  limparEscolhas();
  atualizarUrl(texto);

  // nome exato de bairro: não precisa procurar endereço
  const n = normalizar(texto);
  const bairroExato = D.bairros[n] ? n : ALIASES_BAIRRO[n];
  if (bairroExato) return selecionarBairro(bairroExato);

  const botao = evento.target.querySelector("button");
  botao.disabled = true;
  mostrarStatus("Procurando o endereço…");
  try {
    const lista = (await geocodificar(texto))
      .filter((r) => (r.address?.city ?? r.address?.municipality) === "Curitiba");
    if (!lista.length) {
      mostrarStatus("Não encontramos esse endereço em Curitiba. Tente rua + bairro, sem abreviações.", true);
      return;
    }
    // um resultado por combinação rua + bairro
    let unicos = [...new Map(lista.map((r) => [`${r.address?.road ?? r.name}|${bairroDoResultado(r)}`, r])).values()];
    // se a pessoa escreveu o bairro (ex.: "Rua X, Cidade Industrial"), fica só o trecho desse bairro
    const bairroDigitado = encontrarBairro(texto);
    const doBairro = unicos.filter((r) => bairroDoResultado(r) === bairroDigitado);
    if (doBairro.length) unicos = doBairro;
    unicos.length > 1 ? mostrarOpcoes(unicos.slice(0, 5)) : usarResultado(unicos[0]);
  } catch (e) {
    console.error(e);
    mostrarStatus("Não foi possível consultar o endereço agora. Verifique a internet e tente de novo.", true);
  } finally {
    botao.disabled = false;
  }
}

// ------------------------------------------------------------------ dados (API sobre o PostgreSQL)

async function api(caminho) {
  const resp = await fetch(caminho);
  if (!resp.ok) throw new Error(`${caminho} respondeu ${resp.status}`);
  return resp.json();
}

const historicoRua = (rua, bairro) => api("api/rua?" + new URLSearchParams({ rua, bairro }));

async function carregarDados() {
  mostrarStatus("Carregando os dados…");
  try {
    [D, GEO] = await Promise.all([api("api/dados"), api("api/contornos")]);
  } catch (e) {
    console.error(e);
    mostrarStatus("Não foi possível carregar os dados agora. Tente de novo em alguns minutos.", true);
    $("panorama-sub").textContent = "Dados indisponíveis no momento.";
    return;
  }
  TIPOS_LOGRADOURO = new Set(D.tipos_logradouro);
  mostrarStatus("");
  iniciar();
}

// ------------------------------------------------------------------ início

function iniciar() {
  document.querySelectorAll(".periodo").forEach((el) => { el.textContent = `${D.periodo[0]} a ${D.periodo[1]}`; });
  $("gerado-em").textContent = D.gerado_em;

  const select = $("bairro-manual");
  select.append(new Option("Selecione…", ""));
  Object.entries(D.bairros)
    .sort(([, a], [, b]) => a.nome.localeCompare(b.nome, "pt-BR"))
    .forEach(([chave, b]) => select.append(new Option(b.nome, chave)));
  select.addEventListener("change", () => {
    if (!select.value || !localAtual) return;
    $("escolha-bairro").hidden = true;
    render(select.value);
  });

  document.querySelectorAll(".seletor-dia button").forEach((botao) => {
    botao.addEventListener("click", () => {
      diaPanorama = Number(botao.dataset.dia);
      document.querySelectorAll(".seletor-dia button")
        .forEach((b) => b.setAttribute("aria-pressed", String(b === botao)));
      if (panorama) atualizarPanorama();
    });
  });

  $("busca").addEventListener("submit", buscar);
  if (SIMULAR !== null) $("simulacao").hidden = false, $("simulacao-mm").textContent = mm(SIMULAR);
  carregarPanorama();

  // link direto: index.html?q=Rua+XV+de+Novembro
  const q = new URLSearchParams(location.search).get("q");
  if (q) {
    $("endereco").value = q;
    $("busca").requestSubmit();
  } else {
    $("endereco").focus();
  }
}

carregarDados();
