"""Parsers para as fontes brutas em data/raw/.

Cada `load_*` lê um arquivo bruto e devolve um DataFrame limpo (datas como
datetime, números como float), pronto para ser usado no merge do
notebooks/02_limpeza_e_merge.ipynb. Nada aqui agrega por mês ainda — quem
decide a frequência final e os lags é o notebook de merge.

Uso típico, a partir de notebooks/:
    import sys; sys.path.insert(0, "..")
    from src import etl
    df_selic = etl.load_selic()
"""

from pathlib import Path
import json
import re

import pandas as pd
import xlrd

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"

MESES_PT = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
            "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
MES_NUM = {m: i + 1 for i, m in enumerate(MESES_PT)}
MES_ABREV3_NUM = {m.upper()[:3]: i + 1 for i, m in enumerate(MESES_PT)}


# ---------------------------------------------------------------------------
# Utilidades genéricas
# ---------------------------------------------------------------------------

def _pt_to_float(serie):
    """Converte string numérica pt-BR ('1.234,56' ou '3,75') para float."""
    limpo = (
        serie.astype(str)
        .str.strip()
        .replace({"-": None, "nan": None, "": None, "--": None})
        .str.replace(".", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(limpo, errors="coerce")


def _read_xls_corrompido(path):
    """Lê a 1ª aba de um .xls com cabeçalho corrompido (comum em exports do
    CEPEA) usando xlrd diretamente — `pd.read_excel` falha nesses arquivos
    porque o objeto `xlrd.Book` não suporta mais a interface que o pandas
    moderno espera.
    """
    wb = xlrd.open_workbook(path, ignore_workbook_corruption=True)
    sh = wb.sheet_by_index(0)
    linhas = [sh.row_values(r) for r in range(sh.nrows)]
    return pd.DataFrame(linhas)


def safra_para_data_inicio(col_ano_agricola):
    """Converte '2005/06' -> Timestamp('2005-07-01') (início da safra,
    convencionado como 1º de julho do primeiro ano)."""
    ano_inicio = col_ano_agricola.str.slice(0, 4).astype(int)
    return pd.to_datetime(dict(year=ano_inicio, month=7, day=1))


# ---------------------------------------------------------------------------
# Selic (BCB)
# ---------------------------------------------------------------------------

def load_selic(path=RAW / "taxa_selic - Sheet1.csv"):
    df = pd.read_csv(path, header=1)
    df = df.rename(columns={
        "nº": "reuniao_n",
        "viés (1)": "vies",
        "Unnamed: 3": "periodo_vigencia",
        "Unnamed: 4": "meta_selic_perc_aa",
        "Unnamed: 5": "TBAN_perc_am",
        "% (5)": "taxa_selic_perc",
        "% a.a. (6)": "taxa_selic_perc_aa",
    })
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y", errors="coerce")
    for col in ["meta_selic_perc_aa", "TBAN_perc_am", "taxa_selic_perc", "taxa_selic_perc_aa"]:
        df[col] = pd.to_numeric(df[col].astype(str).str.replace(",", ".", regex=False), errors="coerce")
    df = df.dropna(subset=["data"]).sort_values("data")
    return df[["data", "meta_selic_perc_aa", "taxa_selic_perc_aa"]].reset_index(drop=True)


def selic_mensal(df_selic=None):
    """Reamostra a Selic (por reunião, intervalos irregulares) para média
    mensal, preenchendo os dias entre reuniões com a última meta vigente."""
    df_selic = df_selic if df_selic is not None else load_selic()
    diaria = df_selic.set_index("data")["meta_selic_perc_aa"].resample("D").ffill()
    mensal = diaria.resample("MS").mean().rename("selic_meta_perc_aa")
    return mensal.reset_index().rename(columns={"data": "mes"})


# ---------------------------------------------------------------------------
# Câmbio USD/BRL (SGS/BCB, série 1) — baixado via API pública em 2 partes
# porque o SGS limita a ~10 anos por chamada:
#   https://api.bcb.gov.br/dados/serie/bcdata.sgs.1/dados?formato=csv&dataInicial=...&dataFinal=...
# ---------------------------------------------------------------------------

def load_cambio(paths=(RAW / "cambio_usd_brl_sgs1_parte1.csv", RAW / "cambio_usd_brl_sgs1_parte2.csv")):
    partes = [pd.read_csv(p, sep=";") for p in paths]
    df = pd.concat(partes, ignore_index=True)
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df["cambio_usd_brl_venda"] = _pt_to_float(df["valor"])
    return df[["data", "cambio_usd_brl_venda"]].drop_duplicates("data").sort_values("data").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Taxa média de juros do crédito rural com taxas reguladas — PJ (SGS/BCB,
# série 20759). É o substituto direto da Selic pura que faltava na tese:
# custo efetivo do crédito que o produtor realmente paga, não a taxa básica.
# Mensal, disponível de 2011-03 em diante.
#   https://api.bcb.gov.br/dados/serie/bcdata.sgs.20759/dados?formato=json&dataInicial=...&dataFinal=...
# ---------------------------------------------------------------------------

def load_juros_credito_rural(path=RAW / "juros_credito_rural_sgs20759.json"):
    with open(path, encoding="utf-8") as f:
        registros = json.load(f)
    df = pd.DataFrame(registros)
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df["juros_credito_rural_perc_aa"] = df["valor"].astype(float)
    return df[["data", "juros_credito_rural_perc_aa"]].sort_values("data").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Taxa de inadimplência de crédito rural (BCB/SGS, série 26400) — a fonte
# oficial PARA de publicar essa série específica em 2023-04 (confirmado via
# API, não é falha de extração). Ou vira nota metodológica no trabalho, ou
# o Indicador Serasa de Recuperação Judicial (pedir em
# serasaexperian.com.br/conteudos/indicadores-economicos/) precisa cobrir
# 2023-2026 — essa é a lacuna mais importante do projeto hoje.
# ---------------------------------------------------------------------------

def load_inadimplencia(path=RAW / "taxa_inadimplencia.csv"):
    df = pd.read_csv(path, sep=";", decimal=",", parse_dates=["data"], dayfirst=True)
    return df.rename(columns={"valor": "inadimplencia_credito_rural_pj_pequeno_perc"})


# ---------------------------------------------------------------------------
# CEPEA/ESALQ — açúcar e etanol. Granularidade varia entre semanal, mensal
# e anual conforme o indicador.
# ---------------------------------------------------------------------------

# Confira este mapeamento reabrindo cada arquivo: o nome do arquivo é só o
# timestamp da consulta no site da CEPEA, não identifica o indicador.
CEPEA_ARQUIVOS = {
    "cepea-consulta-20260813143958.xls": "etanol_hidratado_combustivel",
    "cepea-consulta-20260813144043.xls": "etanol_anidro",
    "cepea-consulta-20260813144053.xls": "etanol_hidratado_outros_fins",
    "cepea-consulta-20260813144533.xls": "acucar_cristal_branco",
    "cepea-consulta-20260813144622.xls": "acucar_cristal_empacotado",
    "cepea-consulta-20260813144730.xls": "acucar_refinado_amorfo",
}


def _parse_data_cepea(valor):
    """Tenta dd/mm/yyyy (semanal), depois mm/yyyy (mensal), depois yyyy puro (anual)."""
    s = str(valor).strip()
    for fmt in ("%d/%m/%Y", "%m/%Y"):
        dt = pd.to_datetime(s, format=fmt, errors="coerce")
        if pd.notna(dt):
            return dt
    if re.fullmatch(r"\d{4}(\.0)?", s):
        return pd.to_datetime(f"{int(float(s))}-01-01")
    return pd.NaT


def load_cepea(path, nome_indicador):
    """Lê um export CEPEA/ESALQ. `nome_indicador` é um rótulo curto (ver
    CEPEA_ARQUIVOS) usado para nomear as colunas de saída."""
    bruto = _read_xls_corrompido(path)
    dados = bruto.iloc[4:].copy()
    dados.columns = ["data", "preco_reais", "preco_dolar"]
    dados["data"] = dados["data"].apply(_parse_data_cepea)
    dados["preco_reais"] = _pt_to_float(dados["preco_reais"])
    dados["preco_dolar"] = _pt_to_float(dados["preco_dolar"])
    dados = dados.dropna(subset=["data"]).sort_values("data").reset_index(drop=True)
    return dados.rename(columns={
        "preco_reais": f"{nome_indicador}_reais",
        "preco_dolar": f"{nome_indicador}_dolar",
    })


def load_todos_cepea(raw_dir=RAW):
    """Devolve {nome_indicador: DataFrame} — frequências diferentes entre si,
    resample no notebook de merge."""
    return {
        nome: load_cepea(raw_dir / arquivo, nome)
        for arquivo, nome in CEPEA_ARQUIVOS.items()
    }


# ---------------------------------------------------------------------------
# Relatório de insumos SP (CONAB) — um arquivo por categoria de insumo
# ---------------------------------------------------------------------------

def load_relatorio_insumos(path):
    df = pd.read_csv(path, sep=";", quoting=3, dtype=str)
    df.columns = df.columns.str.replace('"', "", regex=False).str.strip()
    for col in df.columns:
        df[col] = df[col].astype(str).str.replace('"', "", regex=False).str.strip()

    meses_presentes = [m for m in MESES_PT if m in df.columns]
    for col in meses_presentes:
        df[col] = _pt_to_float(df[col])
    df["Ano"] = pd.to_numeric(df["Ano"], errors="coerce")

    longo = df.melt(
        id_vars=["Produto", "UF", "Ano", "Unidade"],
        value_vars=meses_presentes,
        var_name="mes_abrev",
        value_name="preco",
    )
    longo["mes"] = longo["mes_abrev"].map(MES_NUM)
    longo["data"] = pd.to_datetime(dict(year=longo["Ano"], month=longo["mes"], day=1))
    return longo.drop(columns=["mes_abrev"]).dropna(subset=["preco", "data"])


def load_todos_insumos(raw_dir=RAW):
    """Concatena os ~14 relatórios de insumos SP em um único DataFrame longo
    (Produto, UF, Ano, Unidade, mes, data, preco). Ainda precisa de uma
    escolha de quais produtos compõem o 'índice de custo de insumos' —
    isso é decisão de modelagem, não de parsing.

    Dois dos arquivos brutos (Relatorio_Insumos_SP_20260813_1454.csv e
    _1455.csv) são duplicatas exatas (mesmo conteúdo, downloads repetidos)
    — sem o drop_duplicates, qualquer produto que caia neles é contado em
    dobro."""
    arquivos = sorted(raw_dir.glob("Relatorio_Insumos_SP_*.csv"))
    longo = pd.concat([load_relatorio_insumos(f) for f in arquivos], ignore_index=True)
    return longo.drop_duplicates(subset=["Produto", "UF", "Ano", "Unidade", "mes", "data", "preco"])


# ---------------------------------------------------------------------------
# Preço da cana comercializada por UF (CONAB)
# ---------------------------------------------------------------------------

def load_preco_cana_uf(path=RAW / "HistoricoPrecoPorUF.csv"):
    df = pd.read_csv(path, sep=";")
    col_mes = [c for c in df.columns if "Mes" in c][-1]
    col_preco = [c for c in df.columns if "Preco Medio" in c][0]

    partes = df[col_mes].str.split("-", expand=True)
    mes = partes[0].str.upper().str[:3].map(MES_ABREV3_NUM)
    ano = partes[1].astype(int)
    df["data"] = pd.to_datetime(dict(year=ano, month=mes, day=1))
    df["preco_cana_reais_ton"] = _pt_to_float(df[col_preco].astype(str))
    return df[["data", "preco_cana_reais_ton"]].dropna().sort_values("data").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Petróleo Brent — afeta diesel/frete e é substituto do etanol via paridade
# internacional de preços de combustíveis. Fonte: EIA (Europe Brent Spot
# Price FOB, série RBRTE), diária desde 1987, sem necessidade de API key:
#   https://www.eia.gov/dnav/pet/hist_xls/RBRTEd.xls
# (Um export manual do investing.com foi testado antes, mas cobria só 23
# dias — inutilizável para uma série 2010-2026.)
# Cuidado ao usar como feature: por afetar câmbio e etanol pelo mesmo
# mecanismo (paridade internacional), Brent tende a ser colinear com
# `cambio_usd_brl_venda` e `etanol_hidratado_combustivel_reais` — checar
# VIF/correlação antes de manter os três juntos no modelo.
# ---------------------------------------------------------------------------

def load_brent(path=RAW / "RBRTEd.xls"):
    df = pd.read_excel(path, sheet_name="Data 1", header=2)
    df = df.rename(columns={
        "Date": "data",
        "Europe Brent Spot Price FOB (Dollars per Barrel)": "brent_fechamento_usd",
    })
    return df[["data", "brent_fechamento_usd"]].dropna().sort_values("data").reset_index(drop=True)


# ---------------------------------------------------------------------------
# IPCA (indice.csv) — formato wide ano x mês, valores em % com vírgula
# ---------------------------------------------------------------------------

def load_ipca(path=RAW / "indice.csv"):
    df = pd.read_csv(path)
    df = df.rename(columns={df.columns[0]: "ano"})
    meses_presentes = [m for m in MESES_PT if m in df.columns]

    longo = df.melt(id_vars=["ano"], value_vars=meses_presentes,
                     var_name="mes_abrev", value_name="ipca_perc")
    longo["ipca_perc"] = (
        longo["ipca_perc"].astype(str)
        .str.replace("%", "", regex=False)
        .str.replace(",", ".", regex=False)
        .replace({"--": None})
    )
    longo["ipca_perc"] = pd.to_numeric(longo["ipca_perc"], errors="coerce")
    longo["mes"] = longo["mes_abrev"].map(MES_NUM)
    longo["data"] = pd.to_datetime(dict(year=longo["ano"].astype(int), month=longo["mes"], day=1))
    return longo.dropna(subset=["ipca_perc"])[["data", "ipca_perc"]].sort_values("data").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Estações climáticas INMET (data/raw/inmet_estacoes_sp/)
# ---------------------------------------------------------------------------

def load_estacao_inmet(path):
    """Lê um arquivo de estação INMET: 9 linhas de metadado + 1 em branco +
    cabeçalho + dados mensais."""
    with open(path, encoding="utf-8") as f:
        linhas_meta = [next(f) for _ in range(9)]
    meta = {}
    for linha in linhas_meta:
        if ":" in linha:
            chave, valor = linha.split(":", 1)
            meta[chave.strip()] = valor.strip()

    df = pd.read_csv(path, sep=";", skiprows=10, encoding="utf-8")
    df = df.loc[:, ~df.columns.str.contains(r"^Unnamed", na=False)]
    df = df.rename(columns={"Data Medicao": "data"})
    df["data"] = pd.to_datetime(df["data"], errors="coerce")
    df["codigo_estacao"] = meta.get("Codigo Estacao")
    df["nome_estacao"] = meta.get("Nome")
    return df.dropna(subset=["data"])


def load_todas_estacoes_inmet(raw_dir=RAW / "inmet_estacoes_sp"):
    """Concatena as 43 estações. Para uso no modelo, filtre por
    codigo_estacao/nome_estacao as ~5-8 estações dos principais polos
    canavieiros (ex.: Piracicaba, Barretos, Bebedouro, São Carlos) em vez
    de usar todas — 43 séries como features é ruído, não sinal."""
    arquivos = sorted(raw_dir.glob("*.csv"))
    return pd.concat([load_estacao_inmet(f) for f in arquivos], ignore_index=True)


# ---------------------------------------------------------------------------
# Serasa Experian (data/raw/serasa/) — indicadores exportados via formulário em
# serasaexperian.com.br/conteudos/indicadores-economicos/. O mais importante é
# "Total de CNPJs Setor": tem Recuperação Judicial Requerida/Deferida/Concedida
# quebrada por setor, incluindo Agropecuária, mensal desde 2024-01 — é a
# variável-alvo mais precisa setorialmente disponível hoje, mas a amostra é
# curta (~2 anos). Ver memória "projeto-sucroenergetico-inadimplencia".
# ---------------------------------------------------------------------------

SERASA_DIR = RAW / "serasa"


def load_serasa_falencias_recuperacoes_setor(
    path=SERASA_DIR / "falencias-e-recuperacoes-abr26.xlsx",
):
    """Falências/Recuperações Judiciais por setor (Comércio, Indústria,
    Serviços, Agropecuária, Total), mensal. Cabeçalho ocupa 3 linhas
    (tipo / situação / setor) — reconstruído manualmente."""
    bruto = pd.read_excel(path, sheet_name="Total de CNPJs Setor", header=None)
    tipo = bruto.iloc[2].ffill()
    situacao = bruto.iloc[3].ffill()
    setor = bruto.iloc[4]

    colunas = ["mes"]
    for c in range(1, bruto.shape[1]):
        prefixo = "falencias" if "falências" in str(tipo[c]).lower() else "recuperacoes_judiciais"
        situacao_s = str(situacao[c]).strip().lower()
        setor_s = str(setor[c]).strip().lower().replace(" ", "_")
        colunas.append(f"{prefixo}_{situacao_s}_{setor_s}")

    dados = bruto.iloc[5:].copy()
    dados.columns = colunas
    dados["mes"] = pd.to_datetime(dados["mes"], errors="coerce")
    dados = dados.dropna(subset=["mes"])
    for col in colunas[1:]:
        dados[col] = pd.to_numeric(dados[col], errors="coerce")
    return dados.reset_index(drop=True)


def load_serasa_falencias_recuperacoes_nacional(
    path=SERASA_DIR / "falencias-e-recuperacoes-abr26.xlsx",
):
    """Mesmas métricas do setorial acima, mas totais nacionais (sem quebra
    por setor) — útil como contexto/controle."""
    bruto = pd.read_excel(path, sheet_name="Total de CNPJs", header=None)
    tipo = bruto.iloc[2].ffill()
    situacao = bruto.iloc[3]

    colunas = ["mes"]
    for c in range(1, bruto.shape[1]):
        prefixo = "falencias" if "falências" in str(tipo[c]).lower() else "recuperacoes_judiciais"
        colunas.append(f"{prefixo}_{str(situacao[c]).strip().lower()}_total")

    dados = bruto.iloc[5:].copy()
    dados.columns = colunas
    dados["mes"] = pd.to_datetime(dados["mes"], errors="coerce")
    dados = dados.dropna(subset=["mes"])
    for col in colunas[1:]:
        dados[col] = pd.to_numeric(dados[col], errors="coerce")
    return dados.reset_index(drop=True)


def load_serasa_inadimplencia_empresas(
    path=SERASA_DIR / "inadimplenciadas-empresas-jun26.xlsx",
):
    """Indicador nacional de inadimplência das empresas (sem quebra
    setorial), mensal desde 2016 — amostra longa, útil como controle
    macro mesmo não sendo específico do agro."""
    df = pd.read_excel(path, sheet_name="Empresas Inadimplentes", header=2)
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
    df = df.rename(columns={
        "Mês": "mes",
        "Empresas Inadimplentes (milhões)": "empresas_inadimplentes_milhoes",
        "Dívidas Negativadas (milhões)": "dividas_negativadas_milhoes",
        "Dívidas Negativadas (R$ bilhões)": "dividas_negativadas_reais_bilhoes",
        "Dívida Média (por CNPJ)": "divida_media_por_cnpj_reais",
        "Dívida Média (R$)": "divida_media_reais",
        "Ticket Médio (R$)": "ticket_medio_reais",
    })
    df["mes"] = pd.to_datetime(df["mes"], errors="coerce")
    for col in df.columns[1:]:
        df[col] = pd.to_numeric(df[col].replace("n.d.", None), errors="coerce")
    return df.dropna(subset=["mes"]).reset_index(drop=True)


def load_serasa_inadimplencia_mpe_setor(
    path=SERASA_DIR / "inadimplencia-das-mpe-jun26.xlsx",
):
    """Micro e pequenas empresas inadimplentes por setor (Comércio, Serviço,
    Indústria, Demais) e por região, mensal desde 2016."""
    df = pd.read_excel(path, sheet_name="Geral", header=3)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.rename(columns={"Mês": "mes", "Unnamed: 10": "Total"})
    df.columns = [
        c if c == "mes" else f"mpe_inadimplentes_{c.lower().replace(' ', '_').replace('-', '_')}"
        for c in df.columns
    ]
    df["mes"] = pd.to_datetime(df["mes"], errors="coerce")
    for col in df.columns[1:]:
        df[col] = pd.to_numeric(df[col].replace("n.d.", None), errors="coerce")
    return df.dropna(subset=["mes"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Produção / área / ATR / etanol (CONAB) — granularidade por safra (anual)
# ---------------------------------------------------------------------------

def load_producao_uf_cana(path=RAW / "Producao_UF_Cana_de_Acucar.xls"):
    return pd.read_excel(path)


def load_producao_uf_etanol(path=RAW / "Producao_UF_Etanol.xls"):
    return pd.read_excel(path)


def load_producao_uf_atr(path=RAW / "Producao_UF_Atr.xls"):
    return pd.read_excel(path)


def load_producao_nacional_etanol(path=RAW / "Producao_Nacional_Etanol.xls"):
    return pd.read_excel(path)


def load_area_plantada_uf(path=RAW / "Area_Plantada_UF_Cana_de_Acucar.xls"):
    return pd.read_excel(path)


def load_area_plantada_producao_nacional(path=RAW / "Area_Plantada_Producao_Nacional_Cana_de_Acucar.xls"):
    return pd.read_excel(path)


# ---------------------------------------------------------------------------
# Custo de produção CONAB (serie-historica-custos-cana-de-acucar-2008-a-2025.xls)
# Cada aba é um relatório detalhado de um município-ano; o layout (nº de
# colunas) muda ano a ano, mas a linha "CUSTO TOTAL" e a coluna 1 (R$/ha
# bruto) se mantiveram estáveis nas abas de SP inspecionadas manualmente
# (Piracicaba e Penápolis, 2011-2025). Vale conferir visualmente ao somar
# safras novas ou outros municípios.
# ---------------------------------------------------------------------------

def _extrair_custo_total(df_bruto):
    col0 = df_bruto[0].astype(str).str.strip().str.upper()
    linha = df_bruto[col0.str.startswith("CUSTO TOTAL")]
    if linha.empty:
        return None
    valor = linha.iloc[0, 1]
    try:
        return float(valor)
    except (TypeError, ValueError):
        return _pt_to_float(pd.Series([valor])).iloc[0]


def load_custos_conab_sp(path=RAW / "serie-historica-custos-cana-de-acucar-2008-a-2025.xls"):
    """Consolida o custo total (R$/ha) de todas as abas de municípios de SP
    (hoje: Piracicaba 2023-2025, Penápolis 2011-2025)."""
    xl = pd.ExcelFile(path)
    registros = []
    for aba in xl.sheet_names:
        if "-SP-" not in aba:
            continue
        municipio, uf, ano = aba.rsplit("-", 2)
        df_bruto = pd.read_excel(path, sheet_name=aba, header=None)
        registros.append({
            "municipio": municipio,
            "uf": uf,
            "ano": int(ano),
            "custo_total_reais_ha": _extrair_custo_total(df_bruto),
        })
    return pd.DataFrame(registros).sort_values(["municipio", "ano"]).reset_index(drop=True)
