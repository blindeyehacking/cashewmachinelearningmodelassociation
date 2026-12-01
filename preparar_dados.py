#!/usr/bin/env python3
"""
Prepara os dados do estudo a partir dos ficheiros locais (pasta DATA).

Gera, em dados/ (na raiz do projeto):
  producao_fao_nacional.csv   ano, produtividade_kg_ha
  clima_mensal_nacional.csv   data, t, p, r, sm          (média nacional mensal)
  indices_climaticos.csv      ano, nino34, el_nino, iod

Os ficheiros são procurados automaticamente dentro da pasta DATA.
Se a pasta for outra, indique-a com --base.

Uso:
    python preparar_dados.py
    python preparar_dados.py --base "<pasta DATA>"

Requisitos:
    python -m pip install pandas numpy xarray netCDF4 openpyxl
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

ROOT = Path(__file__).resolve().parent
DADOS = ROOT / "dados"
BASE_PADRAO = Path(r"C:\Users\administrator\OneDrive\Desktop\H\theme2\DATA")

# Caixa geográfica de Moçambique
LAT_MOZ = (-27.0, -10.0)
LON_MOZ = (30.0, 41.0)

# Índices macro: maio a novembro (cobre floração e frutificação)
JANELA_MACRO = [5, 6, 7, 8, 9, 10, 11]
LIMIAR_EL_NINO = 0.5

FICHEIROS_CLIMA = ["t2m.nc", "tp_era5land.nc", "ssrd.nc", "Soil.nc"]

# Limites de plausibilidade para a média nacional mensal
LIMITES_CLIMA = {
    "t": (10, 35),     # °C
    "p": (0, 1000),    # mm no mês
    "r": (0, 400),     # W/m²
    "sm": (0, 1),      # m³/m³
}

# ---------- Localização dos ficheiros ----------

def localizar(base, padrao, descricao):
    """Procura um ficheiro dentro de base (em todas as subpastas)."""
    achados = sorted(p for p in base.rglob(padrao)
                     if p.is_file() and not p.name.startswith("~$"))
    if not achados:
        raise SystemExit(f"Não encontrei {descricao} ({padrao}) dentro de {base}.")
    if len(achados) > 1:
        print(f"Aviso: há {len(achados)} ficheiros para {descricao}. A usar: {achados[0]}")
    print(f"{descricao}: {achados[0]}")
    return achados[0]


def localizar_pasta_clima(base):
    """Procura a pasta meteo_mzn que contenha todos os NetCDF do clima."""
    for pasta in sorted(base.rglob("meteo_mzn")):
        if pasta.is_dir() and all((pasta / f).exists() for f in FICHEIROS_CLIMA):
            print(f"Clima (ERA5): {pasta}")
            return pasta
    raise SystemExit(f"Não encontrei uma pasta 'meteo_mzn' com {FICHEIROS_CLIMA} dentro de {base}.")


# ---------- NetCDF ----------

def para_datetime(indice):
    """Converte o índice temporal de um NetCDF (datetime64 ou cftime) em DatetimeIndex."""
    try:
        return pd.DatetimeIndex(indice)
    except (TypeError, ValueError):
        return pd.DatetimeIndex([f"{t.year:04d}-{t.month:02d}-{t.day:02d}" for t in indice])


def recortar_mocambique(da):
    """Seleciona a caixa de Moçambique, com latitude crescente ou decrescente."""
    lat = next((d for d in ("latitude", "lat") if d in da.dims), None)
    lon = next((d for d in ("longitude", "lon") if d in da.dims), None)
    if lat is None or lon is None:
        raise SystemExit(f"Não encontrei coordenadas lat/lon nas dimensões {da.dims}.")

    lat_vals = da[lat].values
    if lat_vals[0] > lat_vals[-1]:          # decrescente (típico do ERA5)
        lat_sel = slice(LAT_MOZ[1], LAT_MOZ[0])
    else:                                   # crescente
        lat_sel = slice(LAT_MOZ[0], LAT_MOZ[1])

    recortado = da.sel({lat: lat_sel, lon: slice(LON_MOZ[0], LON_MOZ[1])})
    if recortado.sizes[lat] == 0 or recortado.sizes[lon] == 0:
        raise SystemExit("O recorte a Moçambique ficou vazio. Intervalo de latitude do ficheiro: "
                         f"{lat_vals.min():.2f} a {lat_vals.max():.2f}.")
    return recortado


def serie(caminho, candidatos):
    """Média espacial (dentro de Moçambique) de uma variável NetCDF, como série temporal."""
    with xr.open_dataset(caminho) as ds:
        var = next((v for v in candidatos if v in ds.variables), None)
        if var is None:
            raise SystemExit(f"{caminho.name}: nenhuma das variáveis {candidatos}. "
                             f"Disponíveis: {list(ds.data_vars)}")
        da = ds[var]
        tempo = next((d for d in ("valid_time", "time") if d in da.dims), None)
        if tempo is None:
            raise SystemExit(f"{caminho.name}: não encontrei dimensão temporal em {da.dims}.")
        if "latitude" in da.dims or "lat" in da.dims:
            da = recortar_mocambique(da)
        espacial = [d for d in da.dims if d != tempo]
        if espacial:
            da = da.mean(dim=espacial)
        s = da.to_series()
    s.index = para_datetime(s.index)
    return s.sort_index()


def passo_horas(s):
    """Intervalo mediano entre registos, em horas (1 = horário, 24 = diário, ~720 = mensal)."""
    return pd.Series(s.index).diff().dt.total_seconds().median() / 3600


# ---------- Clima ----------

def clima_mensal(pasta):
    """Série mensal nacional de temperatura (°C), precipitação (mm), radiação (W/m²) e humidade do solo."""
    t = (serie(pasta / "t2m.nc", ["t2m"]) - 273.15).resample("MS").mean()

    tp = serie(pasta / "tp_era5land.nc", ["tp"])            # metros
    if passo_horas(tp) >= 24 * 25:                          # médias mensais: m/dia
        p = (tp * tp.index.days_in_month.values * 1000).resample("MS").mean()
    else:                                                   # horário ou diário: acumulados
        p = tp.resample("MS").sum() * 1000

    ssrd = serie(pasta / "ssrd.nc", ["ssrd"])               # J/m² acumulados
    if passo_horas(ssrd) <= 1.5:                            # horário: acumulado de 1 h
        r = (ssrd / 3600).resample("MS").mean()
    else:                                                   # diário ou mensal: J/m² por dia
        r = (ssrd / 86400).resample("MS").mean()

    sm = serie(pasta / "Soil.nc", ["swvl1", "swvl1_0_7cm", "soil_moisture"]).resample("MS").mean()

    mensal = pd.DataFrame({"t": t, "p": p, "r": r, "sm": sm}).dropna(how="all")
    mensal.index.name = "data"
    return mensal


def verificar_clima(mensal):
    """Para o script se algum valor médio nacional estiver fora do plausível."""
    problemas = []
    for variavel, (minimo, maximo) in LIMITES_CLIMA.items():
        s = mensal[variavel].dropna()
        if s.empty:
            problemas.append(f"{variavel}: sem valores")
            continue
        if s.min() < minimo or s.max() > maximo:
            problemas.append(f"{variavel}: intervalo {s.min():.2f} a {s.max():.2f} "
                             f"fora de [{minimo}, {maximo}]")
    if problemas:
        raise SystemExit("Valores climáticos implausíveis (verifique unidades e recorte):\n  "
                         + "\n  ".join(problemas))
    print("Verificação de sanidade do clima: OK")


# ---------- Produtividade (FAOSTAT) ----------

def preparar_faostat(caminho):
    df = pd.read_csv(caminho, encoding="utf-8-sig", low_memory=False)
    obrigatorias = {"Area", "Item", "Element", "Year", "Value", "Unit"}
    if not obrigatorias <= set(df.columns):
        raise SystemExit(f"FAOSTAT: faltam colunas {sorted(obrigatorias - set(df.columns))}. "
                         f"Colunas do ficheiro: {list(df.columns)}")

    f = df[df["Area"].astype(str).str.contains("Mozambique", case=False, na=False)
           & df["Item"].astype(str).str.contains("cashew", case=False, na=False)
           & df["Element"].astype(str).str.contains("yield", case=False, na=False)]
    f = f.dropna(subset=["Value"])
    if f.empty:
        raise SystemExit("FAOSTAT: não encontrei linhas de rendimento do cajueiro para Moçambique.")

    itens = f["Item"].astype(str).unique().tolist()
    print("Itens de rendimento encontrados:", itens)
    if len(itens) > 1:
        com_casca = f[f["Item"].astype(str).str.contains("with shell", case=False, na=False)]
        if com_casca.empty:
            raise SystemExit(f"FAOSTAT: há vários itens {itens} e nenhum é 'with shell'. "
                             "Indique qual usar.")
        f = com_casca
        print("A usar apenas: cashew nuts, with shell")

    unidades = f["Unit"].astype(str).str.strip().unique().tolist()
    fatores = {"hg/ha": 0.1, "kg/ha": 1.0}          # 1 kg = 10 hg
    if len(unidades) != 1 or unidades[0] not in fatores:
        raise SystemExit(f"FAOSTAT: unidade inesperada {unidades}. Esperado hg/ha ou kg/ha.")
    print(f"Unidade original: {unidades[0]} (convertida para kg/ha)")

    out = pd.DataFrame({
        "ano": f["Year"].astype(int),
        "produtividade_kg_ha": f["Value"].astype(float) * fatores[unidades[0]],
    })
    return out.drop_duplicates("ano").sort_values("ano").reset_index(drop=True)


# ---------- Índices macro ----------

def nino34_mensal(caminho):
    with xr.open_dataset(caminho) as ds:
        candidatas = [v for v in ds.data_vars if "time" in ds[v].dims or "valid_time" in ds[v].dims]
    if not candidatas:
        raise SystemExit(f"{caminho.name}: não encontrei variáveis com dimensão temporal.")
    var = next((v for v in candidatas
                if any(k in v.lower() for k in ("nina34", "nino34", "anom"))), candidatas[0])
    print(f"Niño 3.4: variável '{var}'")
    return serie(caminho, [var]).resample("MS").mean()


def dmi_mensal(caminho):
    df = pd.read_excel(caminho)
    df.columns = [str(c).strip() for c in df.columns]
    print("DMI – colunas:", list(df.columns)[:15])

    col_ano = next((c for c in df.columns if c.lower() in ("year", "ano", "anos")), df.columns[0])
    colunas_meses = [c for c in df.columns if c != col_ano][:12]
    if len(colunas_meses) < 12:
        raise SystemExit("DMI: são precisas 12 colunas de meses (formato ano x mês). "
                         f"Colunas encontradas: {list(df.columns)}")

    base = df[[col_ano] + colunas_meses].copy()
    base[col_ano] = pd.to_numeric(base[col_ano], errors="coerce")
    base = base.dropna(subset=[col_ano])
    longo = base.melt(id_vars=col_ano, value_vars=colunas_meses,
                      var_name="coluna", value_name="dmi")
    longo["mes"] = longo["coluna"].map({c: i + 1 for i, c in enumerate(colunas_meses)})
    longo["dmi"] = pd.to_numeric(longo["dmi"], errors="coerce")
    longo = longo.dropna(subset=["dmi"])

    datas = pd.to_datetime(dict(year=longo[col_ano].astype(int),
                                month=longo["mes"].astype(int), day=1))
    return pd.Series(longo["dmi"].values, index=datas).sort_index()


def indices_anuais(nino, dmi, anos):
    """Média de maio a novembro de cada ano. Só conta se os 7 meses existirem."""
    linhas = []
    n_meses = len(JANELA_MACRO)
    for ano in anos:
        n = nino[(nino.index.year == ano) & nino.index.month.isin(JANELA_MACRO)]
        d = dmi[(dmi.index.year == ano) & dmi.index.month.isin(JANELA_MACRO)]
        n_med = n.mean() if len(n) == n_meses else np.nan
        d_med = d.mean() if len(d) == n_meses else np.nan
        el_nino = np.nan if np.isnan(n_med) else float(n_med >= LIMIAR_EL_NINO)
        linhas.append({"ano": ano, "nino34": n_med, "el_nino": el_nino, "iod": d_med})
    return pd.DataFrame(linhas)


# ---------- Principal ----------

def main():
    ap = argparse.ArgumentParser(description="Prepara os dados do estudo")
    ap.add_argument("--base", type=Path, default=BASE_PADRAO,
                    help="pasta DATA com os ficheiros do estudo")
    ap.add_argument("--inicio", type=int, default=1961)
    ap.add_argument("--fim", type=int, default=2024)
    a = ap.parse_args()

    if not a.base.exists():
        raise SystemExit(f"A pasta base não existe: {a.base}")
    DADOS.mkdir(exist_ok=True)
    anos = list(range(a.inicio, a.fim + 1))

    print("== Localizar ficheiros ==")
    f_prod = localizar(a.base, "FAOSTAT*.csv", "FAOSTAT")
    f_nino = localizar(a.base, "nina34*.nc", "Niño 3.4")
    f_dmi = localizar(a.base, "DMI*.xlsx", "DMI")
    pasta_clima = localizar_pasta_clima(a.base)

    print("\n== Produtividade ==")
    prod = preparar_faostat(f_prod)
    prod = prod[prod["ano"].between(a.inicio, a.fim)]
    faltam = sorted(set(anos) - set(prod["ano"]))
    if faltam:
        raise SystemExit(f"Anos sem produtividade no FAOSTAT: {faltam}. "
                         "O filtro HP exige série contínua.")
    prod.to_csv(DADOS / "producao_fao_nacional.csv", index=False)
    print(f"Gravado: {len(prod)} anos -> dados/producao_fao_nacional.csv")

    print("\n== Clima nacional ==")
    mens = clima_mensal(pasta_clima)
    verificar_clima(mens)
    mens.to_csv(DADOS / "clima_mensal_nacional.csv")
    ini, fim = mens.index.min(), mens.index.max()
    print(f"Gravado: {len(mens)} meses ({ini:%Y-%m} a {fim:%Y-%m}) -> dados/clima_mensal_nacional.csv")
    if ini.year > a.inicio or fim.year < a.fim:
        print(f"Aviso: o clima cobre {ini.year}-{fim.year}, mas pediu {a.inicio}-{a.fim}.")
    print(mens.head(3).round(2))

    print("\n== Índices macro ==")
    nino = nino34_mensal(f_nino)
    dmi = dmi_mensal(f_dmi)
    idx = indices_anuais(nino, dmi, anos)
    idx.to_csv(DADOS / "indices_climaticos.csv", index=False)
    incompletos = idx[idx["nino34"].isna() | idx["iod"].isna()]["ano"].tolist()
    if incompletos:
        print(f"Aviso: anos sem os meses maio–novembro completos: {incompletos}")
    print("Gravado -> dados/indices_climaticos.csv")
    print(idx.head(3).round(3))

    print("\nConcluído. Verifique os valores acima e depois execute: python atualizar_dados.py")


if __name__ == "__main__":
    main()