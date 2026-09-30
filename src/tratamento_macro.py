"""Tratamento das bases macro-climáticas, econômicas e regulatórias (sabatina causal, 25/09/2026).

Saída: data_clean/macro_diario.parquet — uma linha por subsistema × dia D, contendo APENAS o que o
ONS sabe ao programar D em D−1 (conjunto de informação D−1). Regras de defasagem, por variável:

  Variável                          Publicação real                         Valor usado para o dia D
  --------------------------------  --------------------------------------  -------------------------------
  ENA, EAR, vertimento turbinável   verificados, apurados no dia seguinte   D−2 (último dia fechado em D−1)
  ONI (NOAA)                        trimestral CENTRADA; 'JJA' sai em set.   estação centrada em mês(D)−2
  IBC-Br, produção industrial       ~45–60 dias após o mês                   mês(D)−3 (conservador)
  Brent, Henry Hub                  cotação diária (fechamento)              último pregão ≤ D−2
  CVU térmico (ONS)                 fixado no PMO antes da semana operativa semana operativa de D
  Bandeira tarifária (ANEEL)        anunciada no fim do mês anterior         mês de D
  Carga programada (ONS)            previsão usada na programação de D       D (é ex-ante por construção)
  CMO semi-horário, PLD (DESSEM)    calculados em D−1 para D                 D — MEDIADORES (ver abaixo)
  Dummies regulatórias              datas legais/operativas                 D

MEDIADORES: CMO e PLD são ex-ante (sem vazamento temporal), mas são SAÍDA do mesmo modelo de despacho
que decide o corte (DESSEM): o CMO cai ao piso exatamente quando há sobreoferta. Entram num bloco
separado; melhoram a previsão e invalidam qualquer leitura causal das demais variáveis.

Portaria MME 140/2026 NÃO vira variável: publicada em 21/07/2026 (depois de todos os cortes OOD),
compensa cortes REL/CNF (não ENE) e é mecanismo financeiro ex post — não altera o despacho.
"""
from __future__ import annotations

import glob
import sys

import numpy as np
import pandas as pd

from comum import CLEAN, FIM_JANELA, INI_BURNIN, RAW, SUBS, salvar_parquet, setup_logging, sub_norm

log = setup_logging("tratamento_macro")
MAC = RAW / "macro"
EVENTOS = {  # fonte verificada em 25/09/2026 (ver insights/Sabatina Causal.md)
    "pos_lei14300": "2023-01-07",   # Lei 14.300/2022: GD solicitada a partir daqui paga Fio B
    "pos_apagao_2023": "2023-08-16",  # ONS reduz exportação do NE e participação de EOL/UFV após 15/08/2023
}
FIO_B = {2023: 0.15, 2024: 0.30, 2025: 0.45, 2026: 0.60}
BANDEIRA_NIVEL = {"verde": 0, "amarela": 1, "vermelha p1": 2, "vermelha patamar 1": 2, "vermelha - patamar 1": 2,
                  "vermelha p2": 3, "vermelha patamar 2": 3, "vermelha - patamar 2": 3, "escassez hídrica": 4,
                  "escassez hidrica": 4}


def grade() -> pd.DataFrame:
    dias = pd.date_range(INI_BURNIN, FIM_JANELA - pd.Timedelta(days=1), freq="D")
    return pd.MultiIndex.from_product([SUBS, dias], names=["id_subsistema", "data"]).to_frame(index=False)


def lag_dias(df: pd.DataFrame, cols: list[str], k: int) -> pd.DataFrame:
    """Defasagem por CALENDÁRIO (não por posição): desloca a data em k dias. Com shift posicional, um
    dia faltante na série faria o 'lag2' apontar para 3 dias antes sem aviso."""
    base = df[["id_subsistema", "data"] + cols].copy()
    lag = base.assign(data=base.data + pd.Timedelta(days=k)).rename(columns={c: f"{c}_lag{k}" for c in cols})
    return df.drop(columns=cols).drop_duplicates(["id_subsistema", "data"]).merge(lag, how="outer", on=["id_subsistema", "data"])


def hidrologia() -> pd.DataFrame:
    e = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(str(RAW / "ena_diario_subsistema/*.parquet")))])
    e = e.assign(id_subsistema=sub_norm(e.id_subsistema), data=pd.to_datetime(e.ena_data))
    e = e.rename(columns={"ena_bruta_regiao_percentualmlt": "ena_pct_mlt", "ena_armazenavel_regiao_percentualmlt": "ena_armaz_pct_mlt"})
    e = e[["id_subsistema", "data", "ena_pct_mlt", "ena_armaz_pct_mlt"]].drop_duplicates(["id_subsistema", "data"])
    for c in ("ena_pct_mlt", "ena_armaz_pct_mlt"):  # anos antigos vêm como string (mesma quebra Q-10)
        x = e[c].astype("string").str.strip()
        n = pd.to_numeric(x, errors="coerce")
        if int((n.isna() & x.notna() & (x != "")).sum()):
            raise ValueError(f"ENA {c}: valores não numéricos")
        e[c] = n.astype(float)
    e = e.sort_values(["id_subsistema", "data"])
    # média móvel de 7 d (hidrologia é lenta; o valor diário é ruidoso) — calculada ANTES do lag
    e["ena_pct_mlt_7d"] = e.groupby("id_subsistema").ena_pct_mlt.transform(lambda s: s.rolling(7, min_periods=5).mean())
    ear = pd.read_parquet(CLEAN / "ear_diario.parquet")[["id_subsistema", "data", "ear_pct"]]
    ear["id_subsistema"] = ear.id_subsistema.astype(str)
    v = []
    for f in sorted(glob.glob(str(RAW / "energia_vertida_turbinavel/*.parquet"))):
        x = pd.read_parquet(f, columns=["id_subsistema", "din_instante", "val_energiavertidaturbinavel"])
        x["val_energiavertidaturbinavel"] = pd.to_numeric(x.val_energiavertidaturbinavel, errors="coerce")
        x["data"] = pd.to_datetime(x.din_instante).dt.normalize()
        v.append(x.groupby([sub_norm(x.id_subsistema).rename("id_subsistema"), "data"]).val_energiavertidaturbinavel.sum().div(24)
                 .rename("vertimento_turb_mwmed").reset_index())
    v = pd.concat(v).groupby(["id_subsistema", "data"], as_index=False).vertimento_turb_mwmed.sum()
    h = e.merge(ear, how="outer").merge(v, how="outer")
    h = h[h.id_subsistema.isin(SUBS)]
    h = lag_dias(h, ["ena_pct_mlt", "ena_armaz_pct_mlt", "ena_pct_mlt_7d", "ear_pct", "vertimento_turb_mwmed"], 2)
    # vizinho que regula (SE) e total SIN do vertimento
    se = h[h.id_subsistema == "SE"][["data", "ena_pct_mlt_7d_lag2", "ear_pct_lag2"]].rename(
        columns={"ena_pct_mlt_7d_lag2": "ena_se_pct_mlt_7d_lag2", "ear_pct_lag2": "ear_se_pct_lag2"})
    sin_v = h.groupby("data").vertimento_turb_mwmed_lag2.sum(min_count=1).rename("vertimento_sin_mwmed_lag2").reset_index()
    return h.merge(se, how="left", on="data").merge(sin_v, how="left", on="data")


def enso() -> pd.DataFrame:
    o = pd.read_parquet(MAC / "oni_noaa.parquet")
    meio = {"DJF": 1, "JFM": 2, "FMA": 3, "MAM": 4, "AMJ": 5, "MJJ": 6, "JJA": 7, "JAS": 8, "ASO": 9, "SON": 10, "OND": 11, "NDJ": 12}
    o["mes_centro"] = pd.to_datetime(dict(year=o.ano.astype(int), month=o.estacao.map(meio), day=1))
    o = o.set_index("mes_centro").anom
    meses = pd.date_range(INI_BURNIN, FIM_JANELA, freq="MS")
    # a estação centrada em c usa os meses c−1, c, c+1 e só é publicada depois de c+1 terminar.
    # No mês m, a última completa termina em m−1, logo é a centrada em m−2.
    return pd.DataFrame({"mes": meses, "oni_disp": o.reindex(meses - pd.DateOffset(months=2)).to_numpy()})


def atividade() -> pd.DataFrame:
    a = pd.read_parquet(MAC / "bcb_sgs_atividade.parquet").pivot_table(index="data", columns="serie", values="valor")
    yoy = (a / a.shift(12) - 1) * 100
    yoy.columns = [f"{c}_yoy_pct" for c in yoy.columns]
    meses = pd.date_range(INI_BURNIN, FIM_JANELA, freq="MS")
    out = yoy.reindex(meses - pd.DateOffset(months=3))  # disponível no mês m: referência m−3
    out.index = meses
    return out.rename_axis("mes").reset_index()


def combustiveis() -> pd.DataFrame:
    b = pd.read_parquet(MAC / "brent_ipea.parquet").set_index("data").brent_usd_bbl
    h = pd.read_parquet(MAC / "henry_hub_eia.parquet").set_index("data").henry_hub_usd_mmbtu
    dias = pd.date_range(INI_BURNIN, FIM_JANELA - pd.Timedelta(days=1), freq="D")
    f = lambda s: s.sort_index().reindex(s.index.union(dias)).ffill().shift(2, freq="D").reindex(dias)  # ≤ D−2
    return pd.DataFrame({"data": dias, "brent_usd_lag2": f(b).to_numpy(), "henry_hub_usd_lag2": f(h).to_numpy()})


def cvu() -> pd.DataFrame:
    v = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(str(RAW / "cvu_usitermica/*.parquet")))])
    v["val_cvu"] = pd.to_numeric(v.val_cvu, errors="coerce")
    v = v[v.val_cvu > 0]  # CVU 0 = usinas sem custo declarado/inflexíveis
    for c in ("dat_iniciosemana", "dat_fimsemana"):
        v[c] = pd.to_datetime(v[c])
    # última revisão do PMO por semana (a que vale no início da semana é a revisão 0/anterior;
    # usamos a MENOR revisão da semana para não incorporar revisões posteriores ao início da semana)
    v = v.sort_values("num_revisao").groupby(["dat_iniciosemana", "cod_usinaplanejamento"]).head(1)
    s = v.groupby(["dat_iniciosemana", "dat_fimsemana"]).val_cvu.agg(cvu_mediana="median", cvu_p25=lambda x: x.quantile(.25)).reset_index()
    linhas = [{"data": d, "cvu_mediana": r.cvu_mediana, "cvu_p25": r.cvu_p25}
              for r in s.itertuples() for d in pd.date_range(r.dat_iniciosemana, r.dat_fimsemana)]
    return pd.DataFrame(linhas).drop_duplicates("data", keep="last")


def bandeira() -> pd.DataFrame:
    b = pd.read_parquet(MAC / "bandeira_acionamento.parquet")
    b["mes"] = pd.to_datetime(b.DatCompetencia).dt.to_period("M").dt.to_timestamp()
    nome = b.NomBandeiraAcionada.str.strip().str.lower()
    b["bandeira_nivel"] = nome.map(BANDEIRA_NIVEL)
    falta = nome[b.bandeira_nivel.isna()].unique()
    if len(falta):
        raise ValueError(f"bandeira não mapeada: {falta}")
    b["bandeira_adicional_rs_mwh"] = pd.to_numeric(b.VlrAdicionalBandeira, errors="coerce")
    return b.drop_duplicates("mes", keep="last")[["mes", "bandeira_nivel", "bandeira_adicional_rs_mwh"]]


def carga_prog() -> pd.DataFrame:
    c = pd.read_parquet(MAC / "carga_programada.parquet")
    c["din_instante"] = (pd.to_datetime(c.din_referenciautc).dt.tz_convert("America/Sao_Paulo").dt.tz_localize(None)
                         - pd.Timedelta("30min"))
    c["data"] = c.din_instante.dt.normalize()
    c = c.drop_duplicates(["id_subsistema", "din_instante"])
    g = c.groupby(["id_subsistema", "data"]).val_cargaglobalprogramada
    return pd.DataFrame({"carga_prog_mwh": g.sum() * 0.5, "carga_prog_min_mw": g.min(), "n": g.size()}).reset_index()


def mediadores() -> pd.DataFrame:
    m = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(str(RAW / "cmo_semihorario/*.parquet")))])
    m["val_cmo"] = pd.to_numeric(m.val_cmo, errors="coerce")
    m = m.assign(id_subsistema=sub_norm(m.id_subsistema), data=pd.to_datetime(m.din_instante).dt.normalize())
    g = m.groupby(["id_subsistema", "data"]).val_cmo
    cmo = pd.DataFrame({"cmo_medio_rs_mwh": g.mean(), "cmo_min_rs_mwh": g.min()}).reset_index()
    p = pd.read_parquet(MAC / "pld_media_diaria.parquet")
    p = p.assign(data=pd.to_datetime(p.DIA, format="%d/%m/%Y"), id_subsistema=sub_norm(p.SUBMERCADO),
                 pld_rs_mwh=pd.to_numeric(p.PLD_MEDIA_DIA, errors="coerce"))[["id_subsistema", "data", "pld_rs_mwh"]]
    # a CCEE publica dias repetidos (19/01–20/02/2023): só aceita se forem idênticos
    div = p.groupby(["id_subsistema", "data"]).pld_rs_mwh.nunique()
    if (div > 1).any():
        raise ValueError(f"PLD: dias repetidos com valores diferentes: {div[div > 1].index.tolist()[:5]}")
    log.info("PLD: %d linhas repetidas (idênticas) removidas", int(p.duplicated(["id_subsistema", "data"]).sum()))
    p = p.drop_duplicates(["id_subsistema", "data"])
    log.info("cobertura PLD: %s a %s | CMO: %s a %s", p.data.min().date(), p.data.max().date(),
             cmo.data.min().date(), cmo.data.max().date())
    return cmo.merge(p, how="left")


def rigidez_operativa() -> pd.DataFrame:
    """Índice de rigidez operativa a partir de dsc_restricao (texto livre, só existe desde set/2025).

    NLP básico por regras (o vocabulário do ONS é padronizado): cada semi-hora restrita é classificada em
      'frequencia' (Controle de frequência do SIN — o corte energético clássico),
      'fluxo'      (Controle do fluxo / FNESE / FNS / EXPNE — estrangulamento de intercâmbio),
      'inequacao'  (Controle de inequação — restrição elétrica local/regional), 'outro'.
    Índice diário por subsistema = fração da energia restrita (proxy ref−ger) sob 'fluxo' + 'inequacao',
    e nº de restrições distintas ativas. Defasado 2 dias (o ONS conhece a restrição apurada até D−2).
    LIMITAÇÃO: cobertura só a partir de set/2025 — não entra nos testes OOD (cortes ≤ jun/2025)."""
    from comum import PADROES_RESTRICAO, arquivos, ler_parquet
    partes = []
    for fonte, pad in PADROES_RESTRICAO.items():
        for f in arquivos(pad):
            if f.stem[-7:] < "2025_09":
                continue
            t = ler_parquet(f, ["id_subsistema", "din_instante", "val_geracao", "val_geracaoreferencia", "val_geracaolimitada",
                                "dsc_restricao"]).to_pandas()
            t = t[t.val_geracaolimitada.notna() & t.dsc_restricao.notna()]
            partes.append(t)
    d = pd.concat(partes, ignore_index=True)
    txt = d.dsc_restricao.astype(str).str.lower()
    d["cat"] = np.select([txt.str.contains("frequ"), txt.str.contains("fluxo|fnese|fns|expne|rsul|fnne"),
                          txt.str.contains("inequa")], ["frequencia", "fluxo", "inequacao"], "outro")
    d["e"] = (d.val_geracaoreferencia - d.val_geracao).clip(lower=0)
    d["id_subsistema"] = sub_norm(d.id_subsistema)
    d["data"] = d.din_instante.dt.normalize()
    g = d.groupby(["id_subsistema", "data"])
    out = pd.DataFrame({
        "rigidez_frac_rede": d.assign(r=d.e.where(d.cat.isin(["fluxo", "inequacao"]), 0)).groupby(["id_subsistema", "data"]).r.sum()
                              / g.e.sum().replace(0, np.nan),
        "rigidez_n_restricoes": g.dsc_restricao.nunique()}).reset_index()
    log.info("rigidez: categorias (semi-horas restritas desde set/2025): %s", d.cat.value_counts().to_dict())
    return lag_dias(out, ["rigidez_frac_rede", "rigidez_n_restricoes"], 2)


def teto_exportacao() -> pd.DataFrame:
    """Teto EMPÍRICO de exportação por subsistema (sabatina do Advogado do Diabo).

    O limite operativo de meio-dia (FNESE/EXPNE diurno) não é publicado em forma tabular; o PAR/PEL
    divulga só ponta/noturno. Proxy ex-ante: p99 da exportação horária (intercâmbio > 0) nos 90 dias
    ANTERIORES, só nas horas 9–15 h (janela do ENE), defasado 2 dias. Pós-apagão (16/08/2023) o p99 do NE
    caiu de 11,7 para 9,8 GW e depois voltou a subir (11,4 GW em 2024; 13,7 GW em 2026).
    Também: saturação = exportação média 9–15 h de D−2 / teto (≈ 1 indica que o escoamento está no limite)."""
    b = pd.read_parquet(CLEAN / "balanco_horario.parquet")
    b["id_subsistema"] = b.id_subsistema.astype(str)
    b = b[b.din_instante.dt.hour.between(9, 15)]
    d = b.assign(data=b.din_instante.dt.normalize()).groupby(["id_subsistema", "data"]).intercambio_liquido_mwmed
    dia = pd.DataFrame({"exp_p99_dia": d.quantile(.99), "exp_media_dia": d.mean()}).reset_index().sort_values(["id_subsistema", "data"])
    # p99 dos 90 dias: aproximação pelo máximo móvel dos p99 diários (horas 9–15) — conservador e causal
    dia["teto_export_mw"] = dia.groupby("id_subsistema").exp_p99_dia.transform(lambda s: s.rolling(90, min_periods=60).quantile(.99))
    dia["saturacao_export"] = dia.exp_media_dia / dia.teto_export_mw
    return lag_dias(dia[["id_subsistema", "data", "teto_export_mw", "saturacao_export"]], ["teto_export_mw", "saturacao_export"], 2)


def regulacao(g: pd.DataFrame) -> pd.DataFrame:
    for k, d in EVENTOS.items():
        g[k] = (g.data >= d).astype("int8")
    g["fio_b_pct"] = g.data.dt.year.map(FIO_B).fillna(0.0).where(g.data >= EVENTOS["pos_lei14300"], 0.0)
    return g


def _unico(df: pd.DataFrame, etapa: str) -> pd.DataFrame:
    """Guarda estrutural: um merge que duplique a chave (subsistema, data) falha aqui, não em silêncio
    lá na frente (bug de 25/09/2026: PLD duplicado deslocou o alinhamento de uma Series a jusante)."""
    n = int(df.duplicated(["id_subsistema", "data"]).sum())
    if n:
        raise AssertionError(f"{etapa}: {n} chaves (id_subsistema, data) duplicadas")
    return df


def main() -> int:
    g = grade()
    g = _unico(g.merge(hidrologia(), how="left"), "hidrologia")
    g["mes"] = g.data.dt.to_period("M").dt.to_timestamp()
    g = _unico(g.merge(enso(), how="left").merge(atividade(), how="left").merge(bandeira(), how="left"), "clima/atividade/bandeira")
    g = _unico(g.merge(combustiveis(), how="left").merge(cvu(), how="left"), "preços")
    g = _unico(g.merge(carga_prog().drop(columns="n"), how="left").merge(mediadores(), how="left"), "carga/mediadores")
    g = _unico(g.merge(rigidez_operativa(), how="left"), "rigidez")
    g = _unico(g.merge(teto_exportacao(), how="left"), "teto de exportação")
    g = g.sort_values(["id_subsistema", "data"]).reset_index(drop=True)
    # lacunas, tratadas com a informação que existiria em D−1:
    #  CVU: semana do PMO ausente (20–26/09/2025) -> último CVU publicado
    for c in ("cvu_mediana", "cvu_p25"):
        g[c] = g.groupby("id_subsistema")[c].ffill()
    #  carga programada ausente (3 dias) -> carga verificada do mesmo dia da semana anterior (D−7)
    cv = pd.read_parquet(CLEAN / "carga_mmgd_diaria.parquet")[["id_subsistema", "data", "carga_global_mwh"]]
    cv = cv.assign(id_subsistema=cv.id_subsistema.astype(str), data=cv.data + pd.Timedelta(days=7))
    g = g.merge(cv.rename(columns={"carga_global_mwh": "_carga_d7"}), how="left")
    g["carga_prog_fallback"] = g.carga_prog_mwh.isna() & g._carga_d7.notna()
    g["carga_prog_mwh"] = g.carga_prog_mwh.fillna(g._carga_d7)
    g = g.drop(columns="_carga_d7")
    g = _unico(g, "fallbacks")
    jan = (g.data >= "2021-10-01") & (g.data <= pd.Timestamp.today())
    log.info("fallbacks: carga programada por D−7 em %d subsistema-dias da janela (os demais são aquecimento/futuro)",
             int((g.carga_prog_fallback & jan).sum()))
    #  CMO/PLD (mediadores) NÃO são imputados: ficam NaN e só entram no estágio de árvores (NaN nativo)
    g = regulacao(g).drop(columns="mes")
    ini = pd.Timestamp("2021-10-01")
    cob = g[g.data >= ini].drop(columns=["id_subsistema", "data"]).isna().mean().mul(100).round(2)
    log.info("%% de dias sem valor (desde out/2021):\n%s", cob[cob > 0].to_string())
    salvar_parquet(g, "macro_diario", log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
