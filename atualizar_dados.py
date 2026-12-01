#!/usr/bin/env python3
"""
Atualiza data/associacoes.json a partir dos dados preparados por preparar_dados.py.

Entradas (pasta dados/, geradas por preparar_dados.py):
  producao_fao_nacional.csv   ano, produtividade_kg_ha
  clima_mensal_nacional.csv   data, t, p, r, sm
  indices_climaticos.csv      ano, nino34, el_nino, iod

Saída:
  data/associacoes.json       lido pelo site (index.html + js/app.js)

Desenho (alinhado com os pipelines do estudo):
  - Alvo: ciclo da produtividade face à tendência (filtro HP, lambda=100), em %.
  - Candidatas do LASSO: temperatura, precipitação e radiação, por fase.
    Fases do modelo: vegetativo, generativo, floração e frutificação.
    A queda fica só na análise univariada.
  - Sempre incluídas, sem penalização: humidade do solo (jan a dez) e,
    se existirem, El Niño binário e IOD.
  - Seleção de variáveis por LASSO dentro de cada fold (sem fuga de informação).
  - Validação: leave-one-out e blocos temporais com embargo, sem baralhar.
  - Teste de permutação do R² out-of-sample: só há associação se superar o nulo.
  - Quebras estruturais (ex.: 1995-1996) são cenários de sensibilidade, nunca
    usados para escolher o modelo.

Associação, não previsão nem causalidade.

Uso:
    python atualizar_dados.py
    python atualizar_dados.py --n-perm 99 --n-perm-modelo 10     (teste rápido)
"""
import argparse
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LassoCV, LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.preprocessing import StandardScaler
from statsmodels.tsa.filters.hp_filter import hpfilter

ROOT = Path(__file__).resolve().parent
DADOS = ROOT / "dados"
PRODUCAO = DADOS / "producao_fao_nacional.csv"
CLIMA = DADOS / "clima_mensal_nacional.csv"
INDICES = DADOS / "indices_climaticos.csv"
SAIDA = ROOT / "data" / "associacoes.json"

SEMENTE = 0
LAMBDA_HP = 100
EMBARGO_ANOS = 1
N_BLOCOS = 6
MIN_ANOS_TESTE = 20
MIN_ANOS_MODELO = 25

FASES = [
    {"id": "vegetativo", "nome": "Crescimento vegetativo", "meses": [1, 2, 3]},
    {"id": "generativo", "nome": "Crescimento generativo", "meses": [3, 4, 5, 6]},
    {"id": "floracao", "nome": "Floração", "meses": [5, 6, 7, 8]},
    {"id": "frutificacao", "nome": "Frutificação", "meses": [9, 10, 11]},
    {"id": "queda", "nome": "Queda da fruta", "meses": [11, 12]},
]
FASES_MODELO = ["vegetativo", "generativo", "floracao", "frutificacao"]
VARIAVEIS = {
    "t": {"nome": "Temperatura do ar (°C)", "agregacao": "media"},
    "p": {"nome": "Precipitação (mm)", "agregacao": "soma"},
    "r": {"nome": "Radiação solar (W/m²)", "agregacao": "media"},
    "sm": {"nome": "Humidade do solo (m³/m³)", "agregacao": "media"},
}
VARS_MODELO = ["t", "p", "r"]


# ---------- Dados ----------

def carregar_producao(anos):
    if not PRODUCAO.exists():
        raise SystemExit(f"Falta {PRODUCAO}. Execute primeiro preparar_dados.py.")
    prod = pd.read_csv(PRODUCAO).set_index("ano")["produtividade_kg_ha"].reindex(anos)
    falta = prod[prod.isna()].index.tolist()
    if falta:
        raise SystemExit(f"Anos sem produtividade (o filtro HP exige série contínua): {falta}")
    return prod.astype(float)


def carregar_clima():
    """Lê o clima mensal. Remove o mês corrente, que está incompleto."""
    if not CLIMA.exists():
        raise SystemExit(f"Falta {CLIMA}. Execute primeiro preparar_dados.py.")
    mens = pd.read_csv(CLIMA, index_col=0, parse_dates=True)
    mens.index = pd.to_datetime(mens.index)
    mens = mens.sort_index()

    hoje = dt.date.today()
    corrente = (mens.index.year == hoje.year) & (mens.index.month == hoje.month)
    if corrente.any():
        print(f"Aviso: a ignorar o mês corrente ({hoje:%Y-%m}), que ainda está incompleto.")
        mens = mens[~corrente]
    return mens


def carregar_macro(anos):
    if not INDICES.exists():
        print("Aviso: sem indices_climaticos.csv; o modelo corre sem El Niño e IOD.")
        return None
    idx = pd.read_csv(INDICES).set_index("ano").reindex(anos)
    return pd.DataFrame({
        "el_nino": idx["el_nino"].astype(float),
        "iod": idx["iod"].astype(float),
    }, index=anos)


# ---------- Agregação ----------

def agregar_fases(mens, anos):
    """Média (ou soma, na precipitação) por fase. Só conta se a fase estiver completa."""
    linhas = []
    for ano in anos:
        linha = {"ano": ano}
        for f in FASES:
            sub = mens[(mens.index.year == ano) & (mens.index.month.isin(f["meses"]))]
            completa = len(sub) == len(f["meses"])
            for v, cfg in VARIAVEIS.items():
                chave = f"{f['id']}_{v}"
                if not completa:
                    linha[chave] = np.nan
                elif cfg["agregacao"] == "soma":
                    linha[chave] = sub[v].sum()
                else:
                    linha[chave] = sub[v].mean()
        linhas.append(linha)
    return pd.DataFrame(linhas).set_index("ano")


def humidade_janela(mens):
    """Humidade do solo média de janeiro a dezembro (só anos completos)."""
    cont = mens["sm"].groupby(mens.index.year).count()
    media = mens["sm"].groupby(mens.index.year).mean()
    return media[cont == 12].rename("sm_janela")


# ---------- Estatística ----------

def desvio_hp(serie):
    """Ciclo da produtividade em % face à tendência Hodrick-Prescott."""
    ciclo, tendencia = hpfilter(serie.values, lamb=LAMBDA_HP)
    return pd.Series(ciclo / tendencia * 100, index=serie.index)


def holm(pvals):
    p = np.asarray(pvals, dtype=float)
    n = len(p)
    ajustado = np.empty(n)
    maximo = 0.0
    for i, idx in enumerate(np.argsort(p)):
        maximo = max(maximo, min(1.0, (n - i) * p[idx]))
        ajustado[idx] = maximo
    return ajustado


def testar_associacoes(desvio, X, n_perm, seed=SEMENTE):
    """Análise univariada por fase x variável, para a tabela do site."""
    rng = np.random.default_rng(seed)
    resultados = []
    for coluna in X.columns:
        d = pd.concat([desvio.rename("y"), X[coluna].rename("x")], axis=1).dropna()
        if len(d) < MIN_ANOS_TESTE:
            continue
        y, x = d["y"].values, d["x"].values
        z = (x - x.mean()) / x.std(ddof=1)
        r = np.corrcoef(z, y)[0, 1]
        efeito = np.polyfit(z, y, 1)[0]
        cont = sum(abs(np.corrcoef(z, rng.permutation(y))[0, 1]) >= abs(r)
                   for _ in range(n_perm))
        fase, var = coluna.split("_", 1)
        resultados.append({
            "fase": fase, "variavel": var, "n_anos": int(len(d)),
            "r": round(float(r), 3),
            "efeito_pct_por_desvio": round(float(efeito), 2),
            "p_permutacao": round((cont + 1) / (n_perm + 1), 4),
        })
    if resultados:
        for res, pa in zip(resultados, holm([r["p_permutacao"] for r in resultados])):
            res["p_holm"] = round(float(pa), 4)
            res["robusta"] = bool(pa < 0.05)
    return resultados


# ---------- Modelo (LASSO com covariáveis forçadas) ----------

def ajustar_fold(Xtr, Ztr, ytr, Xte, Zte, cv_interno=5):
    """
    1) Covariáveis forçadas (Z) entram por OLS, sem penalização.
    2) Candidatas (X) e y são residualizados nessas covariáveis.
    3) LASSO escolhe as candidatas, com alpha por CV interna sem baralhar.
    Tudo é ajustado só com dados de treino.
    """
    ols_y = LinearRegression().fit(Ztr, ytr)
    ols_x = LinearRegression().fit(Ztr, Xtr)
    Xr_tr = Xtr - ols_x.predict(Ztr)
    Xr_te = Xte - ols_x.predict(Zte)
    yr_tr = ytr - ols_y.predict(Ztr)
    escala = StandardScaler().fit(Xr_tr)
    lasso = LassoCV(cv=cv_interno, n_alphas=30, max_iter=20000).fit(
        escala.transform(Xr_tr), yr_tr)
    pred = ols_y.predict(Zte) + lasso.predict(escala.transform(Xr_te))
    return pred, np.abs(lasso.coef_) > 1e-8


def folds_loo(n):
    return [(np.delete(np.arange(n), i), np.array([i])) for i in range(n)]


def folds_blocos(n, k=N_BLOCOS, embargo=EMBARGO_ANOS):
    """Blocos contíguos sem baralhar; anos vizinhos do bloco de teste saem do treino."""
    idx = np.arange(n)
    folds = []
    for bloco in np.array_split(idx, k):
        ini, fim = bloco[0], bloco[-1]
        mascara = np.ones(n, dtype=bool)
        mascara[max(0, ini - embargo): min(n, fim + embargo + 1)] = False
        folds.append((idx[mascara], bloco))
    return folds


def correr_validacao(Xc, Z, y, folds):
    pred = np.full(len(y), np.nan)
    selecoes = []
    for tr, te in folds:
        p, s = ajustar_fold(Xc[tr], Z[tr], y[tr], Xc[te], Z[te])
        pred[te] = p
        selecoes.append(s)
    return pred, np.array(selecoes)


def metricas(y, pred):
    return {
        "r2": round(float(r2_score(y, pred)), 3),
        "rmse": round(float(np.sqrt(mean_squared_error(y, pred))), 3),
        "mae": round(float(mean_absolute_error(y, pred)), 3),
    }


def avaliar_modelo(Xc, Z, y, nomes_x, nomes_z, n_perm, rng, cenario):
    n = len(y)
    folds_l = folds_loo(n)
    pred_loo, selecoes = correr_validacao(Xc, Z, y, folds_l)
    pred_blocos, _ = correr_validacao(Xc, Z, y, folds_blocos(n))
    pred_in = ajustar_fold(Xc, Z, y, Xc, Z)[0]
    r2_loo = r2_score(y, pred_loo)

    resultado = {
        "cenario": cenario,
        "n_anos": int(n),
        "variaveis_forcadas": nomes_z,
        "candidatas": nomes_x,
        "r2_dentro_amostra": round(float(r2_score(y, pred_in)), 3),
        "loocv": metricas(y, pred_loo),
        "blocos": metricas(y, pred_blocos),
        "selecao_frequencia": {
            nome: round(float(f), 2)
            for nome, f in zip(nomes_x, selecoes.mean(axis=0)) if f > 0
        },
    }
    if n_perm > 0:
        contagem = 0
        for _ in range(n_perm):
            yp = rng.permutation(y)
            pp, _ = correr_validacao(Xc, Z, yp, folds_l)
            contagem += r2_score(yp, pp) >= r2_loo
        p = (contagem + 1) / (n_perm + 1)
        resultado["p_permutacao_r2"] = round(p, 4)
        resultado["supera_nulo"] = bool(p < 0.05 and r2_loo > 0)
    else:
        resultado["p_permutacao_r2"] = None
        resultado["supera_nulo"] = None
    return resultado


# ---------- Condição atual e série ----------

def classe_z(z):
    a = abs(z)
    if a <= 0.5:
        return "normal"
    return "fraca" if a <= 1.5 else "forte"


def z_recente(mens, var, n=3):
    """Anomalia média (σ) dos últimos n meses completos face ao mesmo mês em anos anteriores."""
    s = mens[var].dropna()
    zs = []
    for data, valor in s.iloc[-n:].items():
        historico = s[(s.index.month == data.month) & (s.index.year < data.year)]
        zs.append((valor - historico.mean()) / historico.std(ddof=1))
    return float(np.mean(zs))


def limpo(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return round(float(x), 3)


def escrever_json(saida):
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    tmp = SAIDA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(saida, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SAIDA)  # escrita atómica


# ---------- Principal ----------

def main():
    ap = argparse.ArgumentParser(description="Atualiza associacoes.json")
    ap.add_argument("--inicio", type=int, default=1961)
    ap.add_argument("--fim", type=int, default=2024)
    ap.add_argument("--n-perm", type=int, default=5000,
                    help="permutações da análise univariada")
    ap.add_argument("--n-perm-modelo", type=int, default=200,
                    help="permutações do R² do modelo (cada uma refaz o LOOCV; demora)")
    ap.add_argument("--excluir-anos", type=int, nargs="*", default=[],
                    help="cenário de sensibilidade, ex.: --excluir-anos 1995 1996")
    args = ap.parse_args()

    rng = np.random.default_rng(SEMENTE)
    anos = list(range(args.inicio, args.fim + 1))

    # 1. Dados
    prod = carregar_producao(anos)
    desvio = desvio_hp(prod)
    mens = carregar_clima()
    X = agregar_fases(mens, anos)
    Z = pd.DataFrame({"sm_janela": humidade_janela(mens)}).reindex(anos)
    macro = carregar_macro(anos)
    if macro is not None:
        Z = Z.join(macro)

    # 2. Amostra completa (anos com todas as covariáveis forçadas)
    amostra = pd.concat([desvio.rename("y"), Z, X], axis=1)
    amostra = amostra.dropna(subset=["y"] + list(Z.columns))
    cols_x = [c for c in X.columns if amostra[c].notna().all()]
    amostra = amostra.dropna(subset=cols_x)
    if len(amostra) < MIN_ANOS_MODELO:
        raise SystemExit(f"Amostra insuficiente para o modelo: {len(amostra)} anos.")
    print(f"Amostra: {len(amostra)} anos ({amostra.index.min()} a {amostra.index.max()})")

    # 3. Análise univariada (tabela e gráfico do site)
    associacoes = testar_associacoes(desvio.loc[amostra.index], amostra[cols_x], args.n_perm)

    # 4. Modelo principal e cenário de sensibilidade
    cols_modelo = [f"{f}_{v}" for f in FASES_MODELO for v in VARS_MODELO
                   if f"{f}_{v}" in cols_x]
    nomes_z = list(Z.columns)
    y = amostra["y"].values
    Zarr = amostra[nomes_z].values
    Xc = amostra[cols_modelo].values

    modelo = {"principal": avaliar_modelo(
        Xc, Zarr, y, cols_modelo, nomes_z, args.n_perm_modelo, rng, "principal")}

    if args.excluir_anos:
        mascara = ~amostra.index.isin(args.excluir_anos)
        if mascara.sum() >= MIN_ANOS_MODELO:
            modelo["sensibilidade"] = avaliar_modelo(
                Xc[mascara], Zarr[mascara], y[mascara], cols_modelo, nomes_z, 0, rng,
                f"sem os anos {args.excluir_anos} (sensibilidade; não usado para escolher o modelo)")

    # 5. Condição atual
    hoje = dt.date.today()
    anomalias = {}
    for v in VARIAVEIS:
        z = z_recente(mens, v)
        anomalias[v] = {"z": round(z, 2), "classe": classe_z(z)}

    # 6. Série anual (apenas anos completos)
    cont = mens["t"].groupby(mens.index.year).count()
    anual = pd.DataFrame({
        "t": mens["t"].groupby(mens.index.year).mean(),
        "p": mens["p"].groupby(mens.index.year).sum(),
        "r": mens["r"].groupby(mens.index.year).mean(),
        "sm": mens["sm"].groupby(mens.index.year).mean(),
    })[cont == 12]
    z_anual = (anual - anual.mean()) / anual.std(ddof=1)
    z_alinhado = z_anual.reindex(amostra.index)
    desvio_amostra = desvio.loc[amostra.index]

    saida = {
        "atualizado_em": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "periodo": {"inicio": args.inicio, "fim": int(amostra.index.max())},
        "exemplo": False,
        "aviso": "Associações históricas exploratórias. Não são previsões nem relações causais.",
        "fases": FASES,
        "variaveis": {k: {"nome": v["nome"]} for k, v in VARIAVEIS.items()},
        "condicao_atual": {
            "data": hoje.isoformat(),
            "fases_em_curso": [f["id"] for f in FASES if hoje.month in f["meses"]],
            "anomalias": anomalias,
        },
        "associacoes": associacoes,
        "modelo": modelo,
        "serie": {
            "anos": [int(a) for a in amostra.index],
            "desvio_tendencia_pct": [limpo(v) for v in desvio_amostra.values],
            "z": {v: [limpo(x) for x in z_alinhado[v].values] for v in VARIAVEIS},
        },
    }
    escrever_json(saida)

    m = modelo["principal"]
    print(f"Escrito: {SAIDA}")
    print(f"R² LOOCV = {m['loocv']['r2']}  |  p (permutação) = {m['p_permutacao_r2']}  |  "
          f"supera o nulo: {m['supera_nulo']}")


if __name__ == "__main__":
    main()