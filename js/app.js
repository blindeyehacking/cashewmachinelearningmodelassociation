const $ = (sel) => document.querySelector(sel);
const CLASSES = { normal: "Normal", fraca: "Fraca", forte: "Forte" };
const REP = { normal: 0, fraca: 1, forte: 2 }; // σ representativo de cada nível
const MESES = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
const CORES = {
  verde: "#2e6b3a", verdeClaro: "#8fc79a", castanho: "#9a6b3f", cinza: "#b8c0b9",
  normal: "#3c9d55", fraca: "#e0a526", forte: "#c0392b",
  t: "#c0392b", p: "#2c6e9b", r: "#e0a526", sm: "#6d4c41",
};
const FORCADAS = {
  sm_janela: "Humidade do solo (jan–dez)",
  el_nino: "El Niño (binário)",
  iod: "IOD",
};

const fmt = (v, d = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toFixed(d);
const sinal = (v) => (v > 0 ? "+" : "") + fmt(v, 1);

function nomeFase(d, id) {
  const f = d.fases.find((x) => x.id === id);
  return f ? f.nome : id;
}
function nomeVar(d, k) {
  return (d.variaveis[k] || {}).nome || k;
}
function nomeCandidata(d, chave) {
  if (FORCADAS[chave]) return FORCADAS[chave];
  const i = chave.indexOf("_");
  return `${nomeFase(d, chave.slice(0, i))} · ${nomeVar(d, chave.slice(i + 1))}`;
}

const graficos = [];
function novoGrafico(el, config) {
  const g = new Chart(el, config);
  graficos.push(g);
  return g;
}

fetch("data/associacoes.json", { cache: "no-store" })
  .then((r) => {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  })
  .then(render)
  .catch((e) => {
    $("#estado").textContent =
      "Não foi possível carregar os dados (" + e.message + "). " +
      "Abra o site através de um servidor local (python -m http.server), não com duplo clique.";
  });

function render(d) {
  setupMenu();
  renderTopo(d);
  renderStats(d);
  renderCondicao(d);
  renderFases(d);
  renderTabela(d);
  renderGraficoEfeitos(d);
  renderModelo(d);
  setupCenario(d);
  renderSerie(d);
}

function setupMenu() {
  const btn = document.querySelector(".menu-btn");
  const menu = $("#menu");
  btn.addEventListener("click", () => {
    const aberto = menu.classList.toggle("aberto");
    btn.setAttribute("aria-expanded", String(aberto));
  });
  menu.querySelectorAll("a").forEach((a) =>
    a.addEventListener("click", () => {
      menu.classList.remove("aberto");
      btn.setAttribute("aria-expanded", "false");
    })
  );
}

function renderTopo(d) {
  $("#atualizado").textContent = d.atualizado_em
    ? new Date(d.atualizado_em).toLocaleString("pt-PT")
    : "ainda não processado";
  if (d.exemplo) {
    const aviso = $("#aviso");
    aviso.textContent = d.aviso;
    aviso.hidden = false;
  }
}

function renderStats(d) {
  const periodo = d.periodo && d.periodo.inicio
    ? `${d.periodo.inicio}–${d.periodo.fim || "…"}` : "—";
  const itens = [
    { valor: periodo, rotulo: "Período analisado" },
    { valor: d.fases.length, rotulo: "Fases fenológicas" },
    { valor: Object.keys(d.variaveis).length, rotulo: "Variáveis climáticas" },
    { valor: d.associacoes.length || "—", rotulo: "Associações testadas" },
  ];
  $("#stats").innerHTML = itens
    .map((i) => `<div class="stat"><div class="stat-valor">${i.valor}</div><div class="stat-rotulo">${i.rotulo}</div></div>`)
    .join("");
}

function renderCondicao(d) {
  const box = $("#condicao");
  const c = d.condicao_atual;
  if (!c) {
    box.innerHTML = '<p class="vazio">Sem dados climáticos atuais.</p>';
    return;
  }
  box.innerHTML = Object.entries(d.variaveis)
    .map(([k, v]) => {
      const a = c.anomalias && c.anomalias[k];
      const z = a ? a.z : null;
      const classe = a ? a.classe : "";
      return `<div class="cartao ${classe}">
        <h3>${v.nome}</h3>
        <p class="valor">${z === null ? "—" : sinal(z) + " σ"}</p>
        <span class="tag ${classe}">${classe ? CLASSES[classe] : "Sem dados"}</span>
      </div>`;
    })
    .join("");
  const emCurso = (c.fases_em_curso || []).map((id) => nomeFase(d, id));
  $("#fases-curso").textContent = emCurso.length
    ? `Fases em curso neste mês: ${emCurso.join(", ")}.`
    : "";
}

function renderFases(d) {
  const emCurso = new Set((d.condicao_atual && d.condicao_atual.fases_em_curso) || []);
  $("#fases-corpo").innerHTML = d.fases
    .map((f) => {
      const celulas = MESES.map(
        (m, i) => `<td class="${f.meses.includes(i + 1) ? "on" : ""}">${m}</td>`
      ).join("");
      return `<tr class="${emCurso.has(f.id) ? "atual" : ""}"><th scope="row">${f.nome}</th>${celulas}</tr>`;
    })
    .join("");
}

function renderTabela(d) {
  const linhas = d.associacoes || [];
  if (!linhas.length) {
    $("#tabela").innerHTML =
      '<tr><td colspan="6" class="vazio">Ainda sem resultados. Execute o script de atualização.</td></tr>';
    return;
  }
  $("#tabela").innerHTML = linhas
    .map((a) => {
      const efeito = a.efeito_pct_por_desvio === null
        ? "—"
        : sinal(a.efeito_pct_por_desvio) + " %";
      const estado = a.robusta
        ? '<span class="tag ok">Robusta</span>'
        : '<span class="tag warn">Exploratória</span>';
      return `<tr>
        <td>${nomeFase(d, a.fase)}</td>
        <td>${nomeVar(d, a.variavel)}</td>
        <td>${fmt(a.r, 2)}</td>
        <td>${efeito}</td>
        <td>${fmt(a.p_holm, 3)}</td>
        <td>${estado}</td>
      </tr>`;
    })
    .join("");
}

function renderGraficoEfeitos(d) {
  const validas = (d.associacoes || []).filter((a) => a.efeito_pct_por_desvio !== null);
  if (!validas.length) {
    $("#grafico-efeitos-vazio").hidden = false;
    $("#grafico-efeitos").style.display = "none";
    return;
  }
  novoGrafico($("#grafico-efeitos"), {
    type: "bar",
    data: {
      labels: validas.map((a) => `${nomeFase(d, a.fase)} · ${nomeVar(d, a.variavel)}`),
      datasets: [{
        label: "Efeito (% por 1 desvio-padrão)",
        data: validas.map((a) => a.efeito_pct_por_desvio),
        backgroundColor: validas.map((a) => (a.robusta ? CORES.verde : CORES.cinza)),
        borderRadius: 6,
      }],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      plugins: { legend: { display: false } },
      scales: { x: { title: { display: true, text: "% de desvio da produtividade" } } },
    },
  });
}

function renderModelo(d) {
  const m = d.modelo && d.modelo.principal;
  if (!m) {
    $("#modelo-vazio").hidden = false;
    $("#modelo-cartoes").style.display = "none";
    $("#modelo-forcadas").style.display = "none";
    $("#grafico-r2").style.display = "none";
    $("#grafico-selecao").style.display = "none";
    return;
  }

  const supera = m.supera_nulo;
  const cartao = (titulo, valor, detalhe, classe = "") =>
    `<div class="cartao ${classe}"><h3>${titulo}</h3><p class="valor">${valor}</p><p class="detalhe">${detalhe}</p></div>`;

  $("#modelo-cartoes").innerHTML = [
    cartao("R² fora da amostra (LOOCV)", fmt(m.loocv.r2, 2),
      `RMSE ${fmt(m.loocv.rmse, 2)} · MAE ${fmt(m.loocv.mae, 2)}`, "ok"),
    cartao("R² em blocos temporais", fmt(m.blocos.r2, 2),
      `RMSE ${fmt(m.blocos.rmse, 2)} · MAE ${fmt(m.blocos.mae, 2)}`),
    cartao("R² dentro da amostra", fmt(m.r2_dentro_amostra, 2),
      "Só diagnóstico. Sobrestima o desempenho real.", "aviso-cartao"),
    cartao("Teste de permutação", m.p_permutacao_r2 === null ? "—" : fmt(m.p_permutacao_r2, 3),
      "p do R² LOOCV face ao acaso"),
    cartao("Supera o nulo?", supera === null ? "—" : supera ? "Sim" : "Não",
      supera ? "Há suporte estatístico para o modelo" : "Sem suporte: o modelo não supera o acaso",
      supera ? "ok" : "forte"),
    cartao("Anos usados", m.n_anos, "Após alinhar todas as covariáveis"),
  ].join("");

  const forcadas = (m.variaveis_forcadas || []).map((k) => FORCADAS[k] || k);
  $("#modelo-forcadas").innerHTML =
    `<span class="chip-rotulo">Sempre incluídas:</span>` +
    forcadas.map((f) => `<span class="chip">${f}</span>`).join("");

  novoGrafico($("#grafico-r2"), {
    type: "bar",
    data: {
      labels: ["LOOCV", "Blocos temporais", "Dentro da amostra"],
      datasets: [{
        label: "R²",
        data: [m.loocv.r2, m.blocos.r2, m.r2_dentro_amostra],
        backgroundColor: [CORES.verde, CORES.verdeClaro, CORES.cinza],
        borderRadius: 6,
      }],
    },
    options: {
      responsive: true,
      plugins: {
        legend: { display: false },
        title: { display: true, text: "R² por método de validação" },
      },
      scales: { y: { title: { display: true, text: "R²" } } },
    },
  });

  const selecao = Object.entries(m.selecao_frequencia || {}).sort((a, b) => b[1] - a[1]);
  if (!selecao.length) {
    $("#selecao-vazia").hidden = false;
    $("#grafico-selecao").style.display = "none";
  } else {
    novoGrafico($("#grafico-selecao"), {
      type: "bar",
      data: {
        labels: selecao.map(([k]) => nomeCandidata(d, k)),
        datasets: [{
          label: "Frequência de seleção",
          data: selecao.map(([, f]) => f),
          backgroundColor: CORES.verdeClaro,
          borderRadius: 6,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        plugins: {
          legend: { display: false },
          title: { display: true, text: "Frequência de seleção nos folds (0 a 1)" },
        },
        scales: { x: { min: 0, max: 1 } },
      },
    });
  }

  const s = d.modelo.sensibilidade;
  if (s) {
    $("#modelo-sensibilidade").innerHTML = `
      <div class="cartao aviso-cartao" style="margin-top:1.25rem">
        <h3>Análise de sensibilidade</h3>
        <p class="valor">R² LOOCV ${fmt(s.loocv.r2, 2)}</p>
        <p class="detalhe">${s.cenario}. Serve para verificar se os resultados dependem de um período. Não foi usada para escolher o modelo.</p>
      </div>`;
  }
}

function setupCenario(d) {
  const sf = $("#c-fase");
  const sv = $("#c-var");
  const sc = $("#c-classe");
  const out = $("#c-resultado");
  sf.innerHTML = d.fases.map((f) => `<option value="${f.id}">${f.nome}</option>`).join("");
  sv.innerHTML = Object.entries(d.variaveis)
    .map(([k, v]) => `<option value="${k}">${v.nome}</option>`)
    .join("");

  const calcular = () => {
    const a = (d.associacoes || []).find((x) => x.fase === sf.value && x.variavel === sv.value);
    if (!a || a.efeito_pct_por_desvio === null) {
      out.textContent = "Ainda sem associação calculada para esta combinação.";
      return;
    }
    const [nivel, sentido] = sc.value.split("|");
    const z = (REP[nivel] || 0) * (sentido === "-" ? -1 : 1);
    if (z === 0) {
      out.textContent = "Condição normal: é a referência, sem desvio associado.";
      return;
    }
    const efeito = a.efeito_pct_por_desvio * z;
    const tipo = efeito > 0 ? "um aumento" : "uma redução";
    out.innerHTML =
      `Com a variável ${sentido === "+" ? "acima" : "abaixo"} do normal (${CLASSES[nivel].toLowerCase()}) ` +
      `durante <strong>${nomeFase(d, a.fase)}</strong>, a associação observada no passado é de ` +
      `<strong>${tipo} de cerca de ${fmt(Math.abs(efeito), 1)} %</strong> na produtividade face à tendência. ` +
      `Não é uma previsão nem uma relação causal.`;
  };

  sf.onchange = sv.onchange = sc.onchange = calcular;
  calcular();
}

function renderSerie(d) {
  const s = d.serie;
  if (!s || !s.anos || !s.anos.length) {
    $("#serie-vazia").hidden = false;
    $("#grafico-serie").style.display = "none";
    $("#grafico-z").style.display = "none";
    return;
  }
  novoGrafico($("#grafico-serie"), {
    type: "line",
    data: {
      labels: s.anos,
      datasets: [{
        label: "Desvio da produtividade face à tendência (%)",
        data: s.desvio_tendencia_pct,
        borderColor: CORES.verde,
        backgroundColor: "rgba(46,107,58,.12)",
        fill: true,
        tension: 0.25,
        pointRadius: 0,
        spanGaps: true,
      }],
    },
    options: {
      responsive: true,
      plugins: { title: { display: true, text: "Produtividade face à tendência (%)" } },
    },
  });

  novoGrafico($("#grafico-z"), {
    type: "line",
    data: {
      labels: s.anos,
      datasets: Object.entries(s.z).map(([k, valores]) => ({
        label: nomeVar(d, k),
        data: valores,
        borderColor: CORES[k] || "#999",
        tension: 0.2,
        pointRadius: 0,
        borderWidth: 1.5,
        spanGaps: true,
      })),
    },
    options: {
      responsive: true,
      plugins: { title: { display: true, text: "Anomalias climáticas anuais (σ)" } },
    },
  });
}