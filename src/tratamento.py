"""Fase 3 (v2) — Tratamento e estruturação (data_raw/ -> data_clean/).

Mudanças da v2 (sabatina de 23/09/2026):
  * Leitura colunar via PyArrow com strings dicionário-codificadas (comum.ler_parquet) e
    agregações vetorizadas (sem groupby+lambda); dedup por chave em vez de hash das 21 colunas.
    Medido (/usr/bin/time): v1 103 s / pico 8,35 GB -> v2 43 s / pico 5,80 GB, com 5 tabelas a mais.
  * Mapa CEG -> conjunto lido UMA vez (cache em data_clean/mapa_ceg_conjunto.parquet); a v1 lia os
    90 arquivos _detail duas vezes.
  * Q-11 (referência ausente codificada como 0): flag por semi-hora, GNRa imputado (limite superior)
    e fração de lacuna por dia — o alvo oficial NÃO é substituído (ver alvo.py).
  * Novas tabelas: recurso_diario (vento/irradiância medidos — exógenos), carga_mmgd_* (API ONS),
    gd_aneel_mensal, interligacao_diaria (topologia), feriados_diario.

Saídas principais (Parquet zstd): ver insights/Dicionário de Dados.md.

Convenções:
  * din_instante = INÍCIO do intervalo, horário de Brasília (UTC−3, sem horário de verão desde 2019).
  * MWmed semi-horário × 0,5 = MWh; horário × 1 = MWh.
  * GNRa = oficial; na FV mai–dez/2024 (sem o campo) proxy max(ref − ger, 0) sob limitação —
    validado com erro 0 contra o oficial. Fora de restrição, GNRa = 0 (zero estrutural).
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from comum import (CLEAN, FIM_JANELA, INI_BURNIN, INI_JANELA, PADROES_DETAIL, PADROES_RESTRICAO, RAW, SUBS,
                   arquivos, ler_parquet, mapa_ceg_conjunto, mapa_uf_subsistema, salvar_parquet,
                   setup_logging, sub_norm)

log = setup_logging("tratamento")
SAFRA_ANTIGA_ATE = pd.Timestamp("2026-01-01")  # Last-Modified anterior = schema/regra antiga (Q-02)
RAZOES = ("ENE", "CNF", "REL", "SEM_RAZAO")
IRRADIANCIA_MAX = 1500.0  # W/m²; acima disso é fisicamente implausível na superfície (Q-12)


def para_numerico(df: pd.DataFrame, prefixos: tuple[str, ...]) -> pd.DataFrame:
    """Balanço/EAR 2021–2022 vêm com números como string ('0E-8'). Falha se algo não converter."""
    for c in df.columns:
        if c.startswith(prefixos) and not pd.api.types.is_float_dtype(df[c]):
            x = df[c].astype("string").str.strip()
            n = pd.to_numeric(x, errors="coerce")
            falhas = int((n.isna() & x.notna() & (x != "")).sum())
            if falhas:
                raise ValueError(f"{c}: {falhas} valores não numéricos")
            df[c] = n.astype("float64")
    return df


# =========================================================================== restrição

COLS_RESTR = ["id_subsistema", "id_estado", "id_ons", "ceg", "din_instante", "val_geracao",
              "val_geracaolimitada", "val_disponibilidade", "val_geracaoreferencia",
              "cod_razaorestricao", "cod_origemrestricao", "val_geracaonaorealizadaapurada",
              "num_minutos_ene", "num_minutos_restricao"]


def carregar_restricao() -> pd.DataFrame:
    man = pd.read_csv(RAW / "_manifest.csv")
    safra = dict(zip(man.arquivo, pd.to_datetime(man.last_modified_remoto, format="%a, %d %b %Y %H:%M:%S GMT")))
    tabelas = []
    for fonte, pad in PADROES_RESTRICAO.items():
        for f in arquivos(pad):
            t = ler_parquet(f, COLS_RESTR)
            n = t.num_rows
            t = (t.append_column("fonte", pa.array([fonte] * n).dictionary_encode())
                  .append_column("safra", pa.array([safra[str(f.relative_to(RAW))]] * n, pa.timestamp("ns")))
                  .append_column("arquivo", pa.array([f.stem[-7:]] * n).dictionary_encode()))
            # tipos homogêneos entre safras (int64 x null nos num_minutos; dictionary x string)
            t = t.cast(pa.schema([pa.field(c, pa.dictionary(pa.int32(), pa.string()))
                                  if pa.types.is_dictionary(t.schema.field(c).type) or c in
                                  ("id_subsistema", "id_estado", "id_ons", "ceg", "cod_razaorestricao", "cod_origemrestricao")
                                  else (pa.field(c, pa.float64()) if c.startswith(("val_", "num_")) else t.schema.field(c))
                                  for c in t.schema.names]))
            tabelas.append(t)
    t = pa.concat_tables(tabelas, promote_options="permissive").unify_dictionaries()
    del tabelas
    # self_destruct libera cada coluna Arrow ao convertê-la: evita manter as duas cópias (pico 4,5 GB -> ~2 GB)
    df = t.to_pandas(split_blocks=True, self_destruct=True)
    del t
    log.info("restrição bruta: %s linhas, %.2f GB em memória", f"{len(df):,}", df.memory_usage(deep=True).sum() / 1e9)
    return df


def tratar_restricao(df: pd.DataFrame) -> pd.DataFrame:
    # Duplicatas: localiza pela CHAVE (barato) e só então exige identidade total no subconjunto.
    # A v1 fazia drop_duplicates nas 21 colunas (hash de 16 M linhas de strings): pico de 8,4 GB.
    chave = ["fonte", "id_ons", "din_instante"]
    em_dup = df.duplicated(chave, keep=False)
    sub = df.loc[em_dup].drop(columns=["safra", "arquivo"]).astype(str)
    nao_identicas = int((sub.groupby([sub[c] for c in chave]).nunique() > 1).any(axis=1).sum())
    if nao_identicas:
        raise AssertionError(f"{nao_identicas} chaves duplicadas com conteúdo divergente")
    n0 = len(df)
    df = df.loc[~df.duplicated(chave, keep="first")].reset_index(drop=True)
    log.info("duplicatas exatas removidas: %s (todas idênticas em todas as colunas)", f"{n0 - len(df):,}")

    df["id_subsistema"] = sub_norm(df.id_subsistema).astype("category")
    for c in ("cod_razaorestricao", "cod_origemrestricao"):
        df[c] = df[c].astype("string").str.strip().str.upper().replace("", pd.NA)
    df = df[(df.din_instante >= INI_JANELA) & (df.din_instante < FIM_JANELA)].reset_index(drop=True)

    df["restrito"] = df.val_geracaolimitada.notna()
    sem_razao = df.restrito & df.cod_razaorestricao.isna()
    df.loc[sem_razao, "cod_razaorestricao"] = "SEM_RAZAO"
    log.info("semi-horas restritas sem código de razão (-> SEM_RAZAO): %d", int(sem_razao.sum()))
    if (~df.restrito & df.cod_razaorestricao.notna()).any():
        raise AssertionError("razão preenchida sem limitação")

    proxy = (df.val_geracaoreferencia - df.val_geracao).clip(lower=0).where(df.restrito)
    oficial = df.val_geracaonaorealizadaapurada
    ambos = oficial.notna() & proxy.notna()
    err = float((oficial[ambos] - proxy[ambos]).abs().max())
    log.info("validação proxy×oficial: n=%s, erro máx=%.2e MW", f"{int(ambos.sum()):,}", err)
    if err > 1e-6:
        raise AssertionError("proxy de GNRa diverge do oficial")
    df["gnra_mwmed"] = oficial.fillna(proxy).fillna(0.0)
    df["gnra_origem"] = np.select([oficial.notna(), proxy.notna()], ["oficial", "proxy"], "sem_restricao")
    if (df.gnra_mwmed.gt(0) & ~df.restrito).any():
        raise AssertionError("GNRa > 0 fora de restrição")

    # ---- Q-11: referência ausente codificada como zero --------------------------------------
    # Não é censura à esquerda no sentido estatístico (o valor verdadeiro não é "≤ 0"; é
    # DESCONHECIDO e ≥ 0). É um dado faltante não-aleatório (MNAR: some mais nos anos iniciais).
    # Tratamento: (1) flag por semi-hora; (2) GNRa imputado como banda superior — média do GNRa
    # das semi-horas restritas VÁLIDAS da mesma usina-mês-razão (método B, o mais conservador dos
    # dois testados na Fase 4); (3) o alvo oficial é mantido; o peso amostral no alvo.py
    # desconta dias com lacuna relevante.
    lac = df.restrito & (df.val_geracaoreferencia == 0) & (df.val_geracao > 0)
    df["flag_ref_ausente"] = lac
    mes = df.din_instante.dt.to_period("M")
    valido = df.restrito & ~lac
    chave = [df.fonte, df.id_ons, mes, df.cod_razaorestricao]
    media_valida = df.gnra_mwmed.where(valido).groupby(chave, observed=True, dropna=False).transform("mean")
    df["gnra_imput_mwmed"] = np.where(lac, media_valida.fillna(0.0), 0.0)
    log.info("Q-11: %s semi-horas com referência ausente; GNRa imputado (banda sup.) = %.3f TWh",
             f"{int(lac.sum()):,}", df.gnra_imput_mwmed.sum() * 0.5 / 1e6)

    df["flag_safra_antiga"] = df.safra < SAFRA_ANTIGA_ATE
    df["flag_geracao_negativa"] = df.val_geracao < 0
    log.info("safra antiga: %s linhas (%s)", f"{int(df.flag_safra_antiga.sum()):,}",
             sorted(df.loc[df.flag_safra_antiga, "arquivo"].astype(str).unique()))

    cols = ["fonte", "id_subsistema", "id_estado", "id_ons", "ceg", "din_instante", "val_geracao",
            "val_geracaoreferencia", "val_geracaolimitada", "val_disponibilidade", "restrito",
            "cod_razaorestricao", "cod_origemrestricao", "gnra_mwmed", "gnra_origem", "gnra_imput_mwmed",
            "flag_ref_ausente", "num_minutos_ene", "num_minutos_restricao",
            "flag_safra_antiga", "flag_geracao_negativa", "safra"]
    df = df[cols].sort_values(["fonte", "id_ons", "din_instante"], ignore_index=True)
    for c in ("fonte", "id_estado", "id_ons", "ceg", "cod_razaorestricao", "cod_origemrestricao", "gnra_origem"):
        df[c] = df[c].astype("category")
    return df


def agregar_curtailment(r: pd.DataFrame) -> dict[str, pd.DataFrame]:
    raz = r.cod_razaorestricao.astype("string").fillna("NENHUMA").to_numpy(dtype=object)
    x = pd.DataFrame({"fonte": r.fonte, "id_subsistema": r.id_subsistema, "din_instante": r.din_instante,
                      "ger_mwmed": r.val_geracao, "ref_mwmed": r.val_geracaoreferencia,
                      "gnra_total_mwmed": r.gnra_mwmed, "gnra_imput_mwmed": r.gnra_imput_mwmed,
                      "gnra_ene_imput_mwmed": np.where(raz == "ENE", r.gnra_imput_mwmed, 0.0),
                      "n_usinas": 1, "n_usinas_restritas": r.restrito.astype("int16"),
                      "n_usinas_restritas_ene": (raz == "ENE").astype("int16"),
                      "slots_ref_ausente": r.flag_ref_ausente.astype("int16"),
                      "flag_safra_antiga": r.flag_safra_antiga.astype("int8")})
    for rz in RAZOES:
        x[f"gnra_{rz.lower()}_mwmed"] = np.where(raz == rz, r.gnra_mwmed, 0.0)
    key = ["fonte", "id_subsistema", "din_instante"]
    soma = [c for c in x.columns if c not in key and c != "flag_safra_antiga"]
    sh = x.groupby(key, observed=True, sort=True).agg({**{c: "sum" for c in soma}, "flag_safra_antiga": "max"}).reset_index()
    sh["flag_safra_antiga"] = sh.flag_safra_antiga.astype(bool)
    sh["potencial_mwmed"] = sh.ger_mwmed + sh.gnra_total_mwmed
    out = {"curtailment_semihorario": sh}

    p = sh.assign(mes=sh.din_instante.dt.to_period("M").dt.to_timestamp(), slot=sh.din_instante.dt.strftime("%H:%M"))
    out["curtailment_perfil_intradiario"] = (
        p.groupby(["fonte", "id_subsistema", "mes", "slot"], observed=True)
         [["ger_mwmed", "gnra_total_mwmed", "gnra_ene_mwmed", "potencial_mwmed"]].mean().reset_index())

    # diário — vetorizado: soma em MWmed e converte uma vez (× 0,5)
    e = sh.assign(data=sh.din_instante.dt.normalize(),
                  ene_ativo=(sh.gnra_ene_mwmed > 0).astype("int16"),
                  w_ene=sh.gnra_ene_mwmed * (sh.din_instante.dt.hour + sh.din_instante.dt.minute / 60 + 0.25))
    energia = ["ger_mwmed", "ref_mwmed", "gnra_total_mwmed", "gnra_ene_mwmed", "gnra_cnf_mwmed", "gnra_rel_mwmed",
               "gnra_sem_razao_mwmed", "potencial_mwmed", "gnra_imput_mwmed", "gnra_ene_imput_mwmed"]
    g = e.groupby(["fonte", "id_subsistema", "data"], observed=True)
    d = g[energia + ["ene_ativo", "w_ene", "n_usinas_restritas", "slots_ref_ausente"]].sum()
    d[[c.replace("_mwmed", "_mwh") for c in energia]] = d[energia].to_numpy() * 0.5
    d = d.drop(columns=energia)
    d["horas_com_ene"] = d.pop("ene_ativo") * 0.5
    d["hora_centroide_ene"] = (d.pop("w_ene") / (d.gnra_ene_mwh * 2)).where(d.gnra_ene_mwh > 0)
    d["gnra_ene_pico_mw"] = g.gnra_ene_mwmed.max()
    d["potencial_pico_mw"] = g.potencial_mwmed.max()
    d["n_slots"] = g.size()
    d["n_usinas"] = g.n_usinas.max()
    d["flag_safra_antiga"] = g.flag_safra_antiga.max()
    d = d.reset_index().rename(columns={"n_usinas_restritas": "usina_slots_restritos"})
    d["taxa_curtailment_ene"] = (d.gnra_ene_mwh / d.potencial_mwh).where(d.potencial_mwh > 0)
    d["taxa_curtailment_total"] = (d.gnra_total_mwh / d.potencial_mwh).where(d.potencial_mwh > 0)
    # fração das usina-semi-horas restritas cuja referência está ausente (qualidade do alvo do dia)
    d["frac_restr_ref_ausente"] = (d.slots_ref_ausente / d.usina_slots_restritos).where(d.usina_slots_restritos > 0, 0.0)
    d["dia_completo"] = d.n_slots == 48
    out["curtailment_diario"] = d

    m = d.assign(mes=d.data.dt.to_period("M").dt.to_timestamp(), dia_ene=(d.gnra_ene_mwh > 0).astype(int))
    gm = m.groupby(["fonte", "id_subsistema", "mes"], observed=True)
    somas = [c for c in d.columns if c.endswith("_mwh")] + ["horas_com_ene", "slots_ref_ausente", "usina_slots_restritos"]
    mm = gm[somas].sum()
    mm["gnra_ene_pico_mw"] = gm.gnra_ene_pico_mw.max()
    mm["dias_com_ene"] = gm.dia_ene.sum()
    mm["n_dias"] = gm.data.nunique()
    mm["n_usinas"] = gm.n_usinas.max()
    mm["flag_safra_antiga"] = gm.flag_safra_antiga.max()
    mm = mm.reset_index()
    mm["taxa_curtailment_ene"] = (mm.gnra_ene_mwh / mm.potencial_mwh).where(mm.potencial_mwh > 0)
    mm["taxa_curtailment_total"] = (mm.gnra_total_mwh / mm.potencial_mwh).where(mm.potencial_mwh > 0)
    mm["mes_completo"] = mm.n_dias == mm.mes.dt.days_in_month
    out["curtailment_mensal"] = mm
    return out


# =========================================================================== recurso (exógeno)

def tratar_recurso(cad: pd.DataFrame) -> pd.DataFrame:
    """Vento (m/s) e irradiância (W/m²) MEDIDOS, por fonte × subsistema × dia.

    Por que: o FC "potencial" da v1 = (ger + GNRa)/cap contém o alvo (GNRa) — vazamento. Estas
    medições meteorológicas são exógenas ao despacho. Média ponderada pela potência do CEG,
    apenas leituras válidas (flg_*invalido == 0; irradiância ≤ 1.500 W/m²). Qualidade varia muito
    no tempo (vento inválido: 42% em mar/2022, 4% em set/2025) -> frac_valida acompanha.
    """
    pot = cad.assign(ceg=cad.ceg.str.strip().str.upper()).groupby("ceg").val_potenciaefetiva.sum()
    cfg = {"EOL": ("val_ventoverificado", "flg_dadoventoinvalido", 40.0),
           "UFV": ("val_irradianciaverificado", "flg_dadoirradianciainvalido", IRRADIANCIA_MAX)}
    partes = []
    for fonte, pad in PADROES_DETAIL.items():
        var, flg, vmax = cfg[fonte]
        for f in arquivos(pad):
            t = ler_parquet(f, ["id_subsistema", "ceg", "din_instante", var, flg])
            inval = pc.fill_null(pc.cast(t[flg], pa.bool_()), True)
            ok = pc.and_(pc.invert(inval), pc.less_equal(t[var], vmax))
            t = t.append_column("ok", ok)
            df = t.select(["id_subsistema", "ceg", "din_instante", var, "ok"]).to_pandas()
            df["data"] = df.din_instante.dt.normalize()
            df["v"] = df[var].where(df.ok)
            u = df.groupby(["id_subsistema", "ceg", "data"], observed=True).agg(v=("v", "mean"), n_ok=("ok", "sum"),
                                                                                n=("ok", "size")).reset_index()
            partes.append(u.assign(fonte=fonte))
    u = pd.concat(partes, ignore_index=True)
    u["ceg"] = u.ceg.astype(str).str.strip().str.upper()
    u["id_subsistema"] = sub_norm(u.id_subsistema)
    u["w"] = u.ceg.map(pot).fillna(0.0)
    u["frac_ok"] = u.n_ok / u.n
    u = u[(u.w > 0) & (u.n_ok > 0)]
    u["wv"] = u.w * u.v

    def media(x: pd.DataFrame) -> pd.DataFrame:
        g = x.groupby(["fonte", "id_subsistema", "data"])
        return pd.DataFrame({"recurso": g.wv.sum() / g.w.sum(), "cap_com_medicao_mw": g.w.sum(),
                             "n_usinas_medicao": g.ceg.nunique()})
    # hierarquia de qualidade (sabatina 2): estrito = usina-dias com ≥ 50% de leituras válidas;
    # onde não houver nenhuma usina estrita no subsistema-dia, usa qualquer leitura válida do dia
    # (NÃO se preenche com dia vizinho: seria inventar clima). A flag registra o rebaixamento.
    estrito, leniente = media(u[u.frac_ok >= 0.5]), media(u)
    r = estrito.reindex(leniente.index)
    rebaixado = r.recurso.isna()
    r[rebaixado] = leniente[rebaixado]
    r["recurso_qualidade_baixa"] = rebaixado
    r = r.reset_index()
    log.info("recurso: %d subsistema-dias sem usina estrita (≥ 50%% válidas) -> leitura leniente: %s",
             int(rebaixado.sum()), r[r.recurso_qualidade_baixa].groupby(["fonte", "id_subsistema"]).size().to_dict())
    tot = cad.assign(ceg=cad.ceg.str.strip().str.upper()).groupby(["ceg"]).val_potenciaefetiva.sum()
    log.info("recurso: %s usina-dias válidos; vento/irradiância por subsistema-dia: %d linhas",
             f"{len(u):,}", len(r))
    r["vento_ms"] = r.recurso.where(r.fonte == "EOL")
    r["irradiancia_wm2"] = r.recurso.where(r.fonte == "UFV")
    return r.drop(columns="recurso")


# =========================================================================== capacidade

def tratar_capacidade() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    c = pd.read_parquet(RAW / "capacidade_geracao/CAPACIDADE_GERACAO.parquet")
    c = c[c.nom_tipousina.isin(["EOLIELÉTRICA", "FOTOVOLTAICA"])].copy()
    c["fonte"] = c.nom_tipousina.map({"EOLIELÉTRICA": "EOL", "FOTOVOLTAICA": "UFV"})
    c["id_subsistema"] = sub_norm(c.id_subsistema)
    for col in ("dat_entradateste", "dat_entradaoperacao", "dat_desativacao"):
        c[col] = pd.to_datetime(c[col], errors="coerce")
    incoer = c.dat_desativacao.notna() & (c.dat_desativacao < c.dat_entradaoperacao)
    log.info("capacidade: %d unidades com desativação < entrada em operação (desativação ignorada): %s",
             int(incoer.sum()), c.loc[incoer, "nom_usina"].unique().tolist())
    c.loc[incoer, "dat_desativacao"] = pd.NaT
    assert set(c.id_subsistema) <= set(SUBS), set(c.id_subsistema)

    mapa = mapa_ceg_conjunto().set_index("ceg")
    log.info("capacidade: CEGs que mudaram de conjunto no período: %d (usa o mapeamento mais recente)",
             int((mapa.n_conjuntos > 1).sum()))
    c["ceg_n"] = c.ceg.str.strip().str.upper()
    c["grupo_apuracao"] = c.ceg_n.map(mapa.grupo_apuracao).fillna(c.ceg_n)
    c["dat_grupo_ativo"] = c.groupby("grupo_apuracao").dat_entradaoperacao.transform("min")
    c["dat_conta_ons"] = c[["dat_entradateste", "dat_grupo_ativo"]].max(axis=1)
    cob = c.ceg_n.isin(mapa.index)
    log.info("capacidade coberta pelo universo da restrição: %.2f%% dos MW",
             100 * c.val_potenciaefetiva[cob].sum() / c.val_potenciaefetiva.sum())

    dias = pd.date_range(INI_JANELA, FIM_JANELA - pd.Timedelta(days=1), freq="D")

    def acum(g: pd.DataFrame, col: str, peso: str | None = "val_potenciaefetiva") -> np.ndarray:
        w = g[peso] if peso else pd.Series(1.0, index=g.index)
        ent = w.groupby(g[col].dt.normalize()).sum()
        sai = w[g.dat_desativacao.notna()].groupby(g.dat_desativacao.dropna().dt.normalize()).sum()
        ev = ent.sub(sai, fill_value=0).sort_index().cumsum()
        return ev.reindex(ev.index.union(dias)).ffill().fillna(0).reindex(dias).to_numpy()

    linhas = [pd.DataFrame({"fonte": f, "id_subsistema": s, "data": dias,
                            "cap_operacao_mw": acum(g, "dat_entradaoperacao"),
                            "cap_com_teste_mw": acum(g, "dat_entradateste"),
                            "cap_regra_ons_mw": acum(g, "dat_conta_ons"),
                            "n_unidades_operacao": acum(g, "dat_entradaoperacao", None)})
              for (f, s), g in c.groupby(["fonte", "id_subsistema"])]
    cd = pd.concat(linhas, ignore_index=True)
    cd["cap_em_teste_mw"] = cd.cap_com_teste_mw - cd.cap_operacao_mw
    full = pd.MultiIndex.from_product([["EOL", "UFV"], SUBS, dias], names=["fonte", "id_subsistema", "data"])
    cd = cd.set_index(["fonte", "id_subsistema", "data"]).reindex(full, fill_value=0).reset_index()
    cm = (cd.assign(mes=cd.data.dt.to_period("M").dt.to_timestamp())
            .groupby(["fonte", "id_subsistema", "mes"])
            .agg(cap_operacao_mw_media=("cap_operacao_mw", "mean"), cap_operacao_mw_fim=("cap_operacao_mw", "last"),
                 cap_com_teste_mw_media=("cap_com_teste_mw", "mean"), cap_em_teste_mw_media=("cap_em_teste_mw", "mean"),
                 cap_regra_ons_mw_media=("cap_regra_ons_mw", "mean"), cap_regra_ons_mw_fim=("cap_regra_ons_mw", "last"))
            .reset_index())
    cm["cap_adicionada_mw"] = cm.groupby(["fonte", "id_subsistema"]).cap_operacao_mw_fim.diff()
    return c, cd, cm


# =========================================================================== balanço, EAR

def tratar_balanco() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    b = pd.concat([para_numerico(pd.read_parquet(f), ("val_",)) for f in arquivos("balanco_energia_subsistema/*.parquet")])
    b["id_subsistema"] = sub_norm(b.id_subsistema)
    b = b[b.id_subsistema != "SIN"]
    b["din_instante"] = pd.to_datetime(b.din_instante)
    # aquecimento: o teto de exportação (janela passada de 90 d) precisa de histórico antes da janela
    b = b[(b.din_instante >= INI_BURNIN) & (b.din_instante < FIM_JANELA)]
    assert not b.duplicated(["id_subsistema", "din_instante"]).any()
    b = b.rename(columns={"val_gerhidraulica": "ger_hidraulica_mwmed", "val_gertermica": "ger_termica_mwmed",
                          "val_gereolica": "ger_eolica_mwmed", "val_gersolar": "ger_solar_mwmed",
                          "val_carga": "carga_mwmed", "val_intercambio": "intercambio_liquido_mwmed"})
    b = b[["id_subsistema", "din_instante", "ger_hidraulica_mwmed", "ger_termica_mwmed", "ger_eolica_mwmed",
           "ger_solar_mwmed", "carga_mwmed", "intercambio_liquido_mwmed"]].sort_values(["id_subsistema", "din_instante"])
    resid = (b.filter(like="ger_").sum(axis=1) - b.intercambio_liquido_mwmed - b.carga_mwmed).abs()
    log.info("balanço: identidade carga = Σger − intercâmbio, |resíduo| mediano %.2f MW, p99 %.1f MW",
             resid.median(), resid.quantile(.99))
    # ATENÇÃO (sabatina): carga e ger_solar do balanço INCLUEM a MMGD estimada pelo ONS
    # (carga ≈ val_cargaglobal, corr 0,9985; solar − UFV centralizada ≈ MMGD). Ver carga_mmgd_*.
    b["vre_mwmed"] = b.ger_eolica_mwmed + b.ger_solar_mwmed
    b["carga_liquida_mwmed"] = b.carga_mwmed - b.vre_mwmed
    bd = b.assign(data=b.din_instante.dt.normalize())
    energ = ["ger_hidraulica_mwmed", "ger_termica_mwmed", "ger_eolica_mwmed", "ger_solar_mwmed",
             "carga_mwmed", "intercambio_liquido_mwmed", "vre_mwmed", "carga_liquida_mwmed"]
    g = bd.groupby(["id_subsistema", "data"])
    bd = g[energ].sum().rename(columns=lambda c: c.replace("_mwmed", "_mwh"))
    bd["carga_pico_mw"] = g.carga_mwmed.max()
    bd["carga_liquida_min_mw"] = g.carga_liquida_mwmed.min()
    bd["n_horas"] = g.size()
    bd = bd.reset_index()
    bd["penetracao_vre"] = bd.vre_mwh / bd.carga_mwh
    gm = bd.assign(mes=bd.data.dt.to_period("M").dt.to_timestamp()).groupby(["id_subsistema", "mes"])
    bm = gm[[c for c in bd.columns if c.endswith("_mwh")]].sum()
    bm["carga_liquida_min_mw"] = gm.carga_liquida_min_mw.min()
    bm["n_dias"] = gm.data.nunique()
    bm = bm.reset_index()
    bm["penetracao_vre"] = bm.vre_mwh / bm.carga_mwh
    return b, bd, bm


def tratar_ear() -> tuple[pd.DataFrame, pd.DataFrame]:
    a = pd.concat([para_numerico(pd.read_parquet(f), ("ear_max", "ear_verif")) for f in arquivos("ear_diario_subsistema/*.parquet")])
    a["id_subsistema"] = sub_norm(a.id_subsistema)
    a["data"] = pd.to_datetime(a.ear_data)
    a = a[(a.data >= INI_BURNIN) & (a.data < FIM_JANELA)]  # aquecimento: EAR d−1 no 1º dia da janela
    assert not a.duplicated(["id_subsistema", "data"]).any()
    a = a.rename(columns={"ear_max_subsistema": "ear_max_mwmes", "ear_verif_subsistema_mwmes": "ear_mwmes",
                          "ear_verif_subsistema_percentual": "ear_pct"})
    a = a[["id_subsistema", "data", "ear_max_mwmes", "ear_mwmes", "ear_pct"]].sort_values(["id_subsistema", "data"])
    log.info("EAR: consistência %% = mwmes/max, desvio máx %.4f p.p.", (a.ear_mwmes / a.ear_max_mwmes * 100 - a.ear_pct).abs().max())
    am = (a.assign(mes=a.data.dt.to_period("M").dt.to_timestamp()).groupby(["id_subsistema", "mes"])
            .agg(ear_pct_media=("ear_pct", "mean"), ear_pct_fim=("ear_pct", "last"),
                 ear_mwmes_media=("ear_mwmes", "mean"), ear_max_mwmes=("ear_max_mwmes", "last")).reset_index())
    am["ear_pct_var_mes"] = am.groupby("id_subsistema").ear_pct_fim.diff()
    return a, am


# =========================================================================== novas bases

def tratar_carga_mmgd() -> tuple[pd.DataFrame, pd.DataFrame]:
    """API ONS: din_referenciautc marca o FIM da semi-hora em UTC -> início em horário local."""
    c = pd.concat([pd.read_parquet(f) for f in arquivos("ons_carga_verificada/*.parquet")], ignore_index=True)
    c["din_instante"] = (pd.to_datetime(c.din_referenciautc).dt.tz_convert("America/Sao_Paulo")
                         .dt.tz_localize(None) - pd.Timedelta("30min"))
    c = c[(c.din_instante >= INI_BURNIN) & (c.din_instante < FIM_JANELA)]  # aquecimento p/ janelas móveis
    assert not c.duplicated(["id_subsistema", "din_instante"]).any()
    ident = (c.val_cargaglobal - c.val_cargaglobalsmmgd - c.val_cargammgd).abs()
    log.info("carga API: %s semi-horas; identidade global = sMMGD + MMGD, |resíduo| p99 %.2f MW",
             f"{len(c):,}", ident.quantile(.99))
    h = c.assign(din_instante=c.din_instante.dt.floor("h")).groupby(["id_subsistema", "din_instante"])[
        ["val_cargaglobal", "val_cargaglobalsmmgd", "val_cargammgd"]].mean().reset_index()
    h.columns = ["id_subsistema", "din_instante", "carga_global_mwmed", "carga_sem_mmgd_mwmed", "mmgd_mwmed"]
    g = h.assign(data=h.din_instante.dt.normalize()).groupby(["id_subsistema", "data"])
    d = g[["carga_global_mwmed", "carga_sem_mmgd_mwmed", "mmgd_mwmed"]].sum().rename(columns=lambda x: x.replace("_mwmed", "_mwh"))
    d["mmgd_pico_mw"] = g.mmgd_mwmed.max()
    d["carga_sem_mmgd_min_mw"] = g.carga_sem_mmgd_mwmed.min()
    d["carga_sem_mmgd_pico_mw"] = g.carga_sem_mmgd_mwmed.max()
    d["n_horas"] = g.size()
    return h, d.reset_index()


def tratar_gd_aneel() -> pd.DataFrame:
    """Capacidade instalada de MMGD FOTOVOLTAICA acumulada por subsistema × mês (ANEEL).

    Join: cadastro (UF) × arquivo técnico (DatConexao) por CodEmpreendimento. A data de conexão
    é a única que representa a entrada física; DthAtualizaCadastralEmpreend NÃO serve (é a
    última alteração cadastral).
    Limitação: cadastro é snapshot (sistemas descomissionados somem) — viés de sobrevivência.
    Potência: MdaPotenciaInstaladaKW (a do cadastro). Inversor (AC) também é registrado.
    """
    cad = pd.read_parquet(RAW / "aneel_gd/empreendimento-geracao-distribuida.parquet",
                          columns=["CodEmpreendimento", "SigUF", "SigTipoGeracao", "MdaPotenciaInstaladaKW"])
    tec = pd.read_parquet(RAW / "aneel_gd/empreendimento-gd-informacoes-tecnicas-fotovoltaica.parquet",
                          columns=["CodGeracaoDistribuida", "DatConexao", "MdaPotenciaInversores"])
    cad = cad[cad.SigTipoGeracao == "UFV"]
    j = cad.merge(tec, left_on="CodEmpreendimento", right_on="CodGeracaoDistribuida", how="left")
    sem_data = j.DatConexao.isna()
    log.info("GD ANEEL: %s empreendimentos UFV, %.1f GW; sem DatConexao: %s (%.2f%% da potência)",
             f"{len(j):,}", j.MdaPotenciaInstaladaKW.sum() / 1e6, f"{int(sem_data.sum()):,}",
             100 * j.MdaPotenciaInstaladaKW[sem_data].sum() / j.MdaPotenciaInstaladaKW.sum())
    ufsub = mapa_uf_subsistema()
    j["id_subsistema"] = j.SigUF.str.strip().map(ufsub)
    j = j.dropna(subset=["DatConexao", "id_subsistema"])
    j["mes"] = pd.to_datetime(j.DatConexao).dt.to_period("M").dt.to_timestamp()
    add = j.groupby(["id_subsistema", "mes"])[["MdaPotenciaInstaladaKW", "MdaPotenciaInversores"]].sum() / 1e3
    meses = pd.date_range(add.index.get_level_values(1).min(), FIM_JANELA, freq="MS", inclusive="left")
    full = pd.MultiIndex.from_product([SUBS, meses], names=["id_subsistema", "mes"])
    add = add.reindex(full, fill_value=0.0)
    acc = add.groupby(level=0).cumsum()
    out = pd.DataFrame({"gd_ufv_adicionada_mw": add.MdaPotenciaInstaladaKW, "gd_ufv_cap_mw": acc.MdaPotenciaInstaladaKW,
                        "gd_ufv_cap_inversor_mw": acc.MdaPotenciaInversores}).reset_index()
    return out[out.mes >= INI_JANELA - pd.DateOffset(months=13)]  # 1 ano antes p/ lags


def tratar_interligacao() -> pd.DataFrame:
    """Capacidade estrutural de interligação por subsistema × dia (MVA), da topologia do ONS.

    MVA = √3 · V(kV) · I(A) / 1000, com I = capacidade operativa de longa duração COM fator
    limitante. Soma das linhas cujos terminais estão em subsistemas distintos; conta a partir de
    dat_entradaoperacao e sai em dat_desativacao. É o limite TÉRMICO somado — um teto físico, não o
    limite operativo de intercâmbio (estabilidade/contingência N−1), que é menor e não é público
    em formato tabular. Linhas sem capacidade informada: imputadas pela mediana do mesmo nível de
    tensão (registradas no log).
    """
    l = pd.read_parquet(RAW / "linha_transmissao/LINHA_TRANSMISSAO.parquet")
    l["de"], l["para"] = sub_norm(l.id_subsistema_terminalde), sub_norm(l.id_subsistema_terminalpara)
    x = l[l.de.isin(SUBS) & l.para.isin(SUBS) & (l.de != l.para)].copy()
    for c in ("dat_entradaoperacao", "dat_desativacao"):
        x[c] = pd.to_datetime(x[c], errors="coerce")
    x["corrente_a"] = x.val_capacoperlongacomlimit
    falta = x.corrente_a.isna()
    x["corrente_a"] = x.corrente_a.fillna(x.groupby("val_niveltensao_kv").corrente_a.transform("median"))
    log.info("interligação: %d linhas entre subsistemas; %d sem capacidade (imputadas pela mediana da tensão)",
             len(x), int(falta.sum()))
    x["mva"] = np.sqrt(3) * x.val_niveltensao_kv * x.corrente_a / 1000
    dias = pd.date_range(INI_JANELA, FIM_JANELA - pd.Timedelta(days=1), freq="D")
    linhas = []
    for sub in SUBS:
        e = x[(x.de == sub) | (x.para == sub)].copy()
        e["vizinho"] = np.where(e.de == sub, e.para, e.de)
        for viz, g in e.groupby("vizinho"):
            ent = g.groupby(g.dat_entradaoperacao.dt.normalize()).mva.sum()
            sai = g.dropna(subset=["dat_desativacao"])
            sai = sai.groupby(sai.dat_desativacao.dt.normalize()).mva.sum()
            ev = ent.sub(sai, fill_value=0).sort_index().cumsum()
            v = ev.reindex(ev.index.union(dias)).ffill().fillna(0).reindex(dias)
            linhas.append(pd.DataFrame({"id_subsistema": sub, "vizinho": viz, "data": dias, "mva": v.to_numpy()}))
    t = pd.concat(linhas).pivot_table(index=["id_subsistema", "data"], columns="vizinho", values="mva", fill_value=0)
    t.columns = [f"interlig_{c.lower()}_mva" for c in t.columns]
    t["interlig_total_mva"] = t.sum(axis=1)
    return t.reset_index()


def tratar_feriados() -> pd.DataFrame:
    """Calendário por subsistema × dia. Feriado estadual entra como FRAÇÃO da população do
    subsistema em feriado (IBGE), não como dummy — um feriado só na BA pesa mais no NE que um
    em SE-estado (Sergipe)."""
    f = pd.read_parquet(RAW / "complementar/feriados_br.parquet")
    pop = pd.read_parquet(RAW / "complementar/ibge_populacao_uf.parquet").set_index("uf").populacao
    ufsub = mapa_uf_subsistema()
    pop_sub = pop.groupby(pop.index.map(ufsub)).sum()
    dias = pd.date_range(INI_JANELA, FIM_JANELA - pd.Timedelta(days=1), freq="D")
    base = pd.MultiIndex.from_product([SUBS, dias], names=["id_subsistema", "data"]).to_frame(index=False)
    nac = f[(f.uf == "BR") & (f.categoria == "nacional")].data.unique()
    fac = f[(f.uf == "BR") & (f.categoria == "facultativo")].data.unique()
    est = f[f.categoria == "estadual"].assign(id_subsistema=lambda z: z.uf.map(ufsub), pop=lambda z: z.uf.map(pop))
    est = est.drop_duplicates(["data", "uf"]).groupby(["id_subsistema", "data"])["pop"].sum().rename("pop_feriado").reset_index()
    base = base.merge(est, how="left")
    base["frac_pop_feriado_estadual"] = (base.pop_feriado.fillna(0) / base.id_subsistema.map(pop_sub)).clip(upper=1)
    base["feriado_nacional"] = base.data.isin(nac).astype("int8")
    base["ponto_facultativo"] = base.data.isin(fac).astype("int8")
    dow = base.data.dt.dayofweek
    base["sabado"] = (dow == 5).astype("int8")
    base["domingo"] = (dow == 6).astype("int8")
    # "dia não útil" consolidado: separa feriado em dia útil do efeito de fim de semana (evita
    # colinearidade feriado×domingo: um feriado no domingo não traz informação nova)
    base["feriado_em_dia_util"] = ((base.feriado_nacional == 1) & (dow < 5)).astype("int8")
    ponte = base.data.isin(pd.to_datetime(nac) + pd.Timedelta(days=1)) & (dow == 4) | \
            base.data.isin(pd.to_datetime(nac) - pd.Timedelta(days=1)) & (dow == 0)
    base["ponte"] = (ponte & (base.feriado_nacional == 0)).astype("int8")
    return base.drop(columns="pop_feriado")


# =========================================================================== painel

def largo(df: pd.DataFrame, idx: list[str], cols: list[str]) -> pd.DataFrame:
    w = df.pivot_table(index=idx, columns="fonte", values=cols, observed=True, aggfunc="first")
    w.columns = [f"{c}_{f.lower()}" for c, f in w.columns]
    return w.reset_index()


def montar_painel(cur_d, cur_m, cap_d, cap_m, bal_d, bal_m, ear_d, ear_m) -> tuple[pd.DataFrame, pd.DataFrame]:
    cd = [c for c in cur_d.columns if c not in ("fonte", "id_subsistema", "data", "dia_completo")]
    grade_d = pd.MultiIndex.from_product([SUBS, pd.date_range(INI_JANELA, bal_d.data.max(), freq="D")],
                                         names=["id_subsistema", "data"]).to_frame(index=False)
    pd_ = (grade_d.merge(largo(cur_d, ["id_subsistema", "data"], cd), how="left")
                  .merge(largo(cap_d, ["id_subsistema", "data"], ["cap_operacao_mw", "cap_com_teste_mw", "cap_regra_ons_mw"]), how="left")
                  .merge(bal_d, how="left").merge(ear_d, how="left"))
    cm = [c for c in cur_m.columns if c not in ("fonte", "id_subsistema", "mes", "mes_completo")]
    grade_m = pd.MultiIndex.from_product([SUBS, pd.date_range(INI_JANELA, FIM_JANELA, freq="MS", inclusive="left")],
                                         names=["id_subsistema", "mes"]).to_frame(index=False)
    pm = (grade_m.merge(largo(cur_m, ["id_subsistema", "mes"], cm), how="left")
                 .merge(largo(cap_m, ["id_subsistema", "mes"], [c for c in cap_m.columns if c not in ("fonte", "id_subsistema", "mes")]), how="left")
                 .merge(bal_m, how="left").merge(ear_m, how="left"))
    pm["mes_completo"] = pm.n_dias == pm.mes.dt.days_in_month
    return pd_, pm


# =========================================================================== main

def main() -> int:
    r = tratar_restricao(carregar_restricao())
    salvar_parquet(r, "restricao_semihoraria", log)
    agg = agregar_curtailment(r)
    for k, v in agg.items():
        salvar_parquet(v, k, log)
    tot = r.gnra_mwmed.sum() * 0.5
    for k in ("curtailment_diario", "curtailment_mensal"):
        t = agg[k].gnra_total_mwh.sum()
        log.info("conservação GNRa %s: %.6f TWh vs base %.6f TWh (dif %.2e)", k, t / 1e6, tot / 1e6, t - tot)
        assert abs(t - tot) < 1, k
    del r

    cad, cap_d, cap_m = tratar_capacidade()
    salvar_parquet(cap_d, "capacidade_diaria", log)
    salvar_parquet(cap_m, "capacidade_mensal", log)
    salvar_parquet(tratar_recurso(cad), "recurso_diario", log)

    bal_h, bal_d, bal_m = tratar_balanco()
    salvar_parquet(bal_h, "balanco_horario", log); salvar_parquet(bal_d, "balanco_diario", log)
    salvar_parquet(bal_m, "balanco_mensal", log)
    ear_d, ear_m = tratar_ear()
    salvar_parquet(ear_d, "ear_diario", log); salvar_parquet(ear_m, "ear_mensal", log)

    ch, cdia = tratar_carga_mmgd()
    salvar_parquet(ch, "carga_mmgd_horaria", log); salvar_parquet(cdia, "carga_mmgd_diaria", log)
    salvar_parquet(tratar_gd_aneel(), "gd_aneel_mensal", log)
    salvar_parquet(tratar_interligacao(), "interligacao_diaria", log)
    salvar_parquet(tratar_feriados(), "feriados_diario", log)

    p_d, p_m = montar_painel(agg["curtailment_diario"], agg["curtailment_mensal"], cap_d, cap_m, bal_d, bal_m, ear_d, ear_m)
    salvar_parquet(p_d, "painel_diario", log); salvar_parquet(p_m, "painel_mensal", log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
