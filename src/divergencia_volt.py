"""Isola as divergências com a Volt Robotics (O Povo, 17/09/2026).

Divergências a explicar:
  (a) % "excesso de geração" (≈ ENE) em 2024: Volt 21% × este projeto 34%;
  (b) "51 dias com restrições acima de 60% da energia renovável disponível; 12 acima de 80%":
      não reproduzido (0 dias no diário do SIN).

Hipóteses testadas (cada uma é uma DEFINIÇÃO alternativa, calculada sobre os mesmos dados):
  H1  unidade de contagem: energia (MWh) × eventos (usina-semi-horas) × duração (minutos, num_minutos_*)
  H2  universo de usinas: todas × só EOL × só FV × por modalidade (Tipo I / II-B / II-C; "despacho
      centralizado" = Tipo I)
  H3  safra: excluir FV mai–dez/2024 (schema antigo, Q-02)
  H4  janela: acumulado por mês de 2024 (Volt pode ter usado ano incompleto)
  H5  "dias críticos": grade numerador (ENE/total) × denominador (potencial/verificada) ×
      resolução (dia/hora/semi-hora máx.) × universo (SIN/NE/EOL/UFV) × período
  H6  safra antiga via Wayback (única forma de testar reclassificação de razões)

Guarda contra "garden of forking paths": uma definição só é aceita se reproduz AS DUAS contagens
(51 e 12) com erro relativo ≤ 15% cada; o nº de definições testadas é reportado.
Saídas: data_clean/eda/divergencia_*.csv
"""
from __future__ import annotations

import itertools
import sys

import numpy as np
import pandas as pd
import requests

from comum import CLEAN, EDA, FIM_BENCH, INI_JANELA, PADROES_DETAIL, arquivos, ler_parquet, setup_logging

log = setup_logging("divergencia_volt")


def carregar() -> pd.DataFrame:
    r = pd.read_parquet(CLEAN / "restricao_semihoraria.parquet",
                        columns=["fonte", "id_subsistema", "id_ons", "din_instante", "val_geracao", "restrito",
                                 "cod_razaorestricao", "gnra_mwmed", "num_minutos_ene", "num_minutos_restricao",
                                 "flag_safra_antiga"])
    for c in ("fonte", "id_subsistema", "id_ons", "cod_razaorestricao"):
        r[c] = r[c].astype(str)
    return r[r.din_instante < FIM_BENCH]


def modalidade_por_id() -> pd.Series:
    """id_ons (arquivo por conjunto) -> modalidade, via _detail. Conjuntos (CJU_*) são Tipo II-C."""
    partes = []
    for pad in PADROES_DETAIL.values():
        for f in arquivos(pad):
            t = ler_parquet(f, ["id_ons", "id_ons_conjuntousina", "nom_modalidadeoperacao"]).to_pandas()
            partes.append(t.drop_duplicates())
    d = pd.concat(partes)
    d["id_arquivo"] = d.id_ons_conjuntousina.fillna(d.id_ons).astype(str)
    return d.groupby("id_arquivo").nom_modalidadeoperacao.agg(lambda s: s.mode().iat[0]).astype(str)


# --------------------------------------------------------------------------- (a) % ENE 2024

def pct_ene_2024(r: pd.DataFrame, mod: pd.Series) -> pd.DataFrame:
    a = r[(r.din_instante >= "2024-01-01") & (r.din_instante < "2025-01-01") & r.restrito].copy()
    a["mod"] = a.id_ons.map(mod).fillna("desconhecida")
    ene = a.cod_razaorestricao == "ENE"
    linhas = []

    def reg(h, nome, num, den):
        linhas.append({"hipotese": h, "definicao": nome, "pct_ene": 100 * num / den if den else np.nan})

    reg("base", "energia GNRa, EOL+UFV, todas as usinas", a.gnra_mwmed[ene].sum(), a.gnra_mwmed.sum())
    reg("H1", "eventos (usina-semi-horas restritas)", ene.sum(), len(a))
    m = a.num_minutos_restricao.notna()
    reg("H1", "duração (num_minutos_ene / num_minutos_restricao) — só safra nova",
        a.loc[m, "num_minutos_ene"].sum(), a.loc[m, "num_minutos_restricao"].sum())
    sist = a.groupby(["din_instante", "cod_razaorestricao"]).size().unstack(fill_value=0)
    reg("H1", "semi-horas do SIN com alguma restrição ENE / com alguma restrição", (sist.get("ENE", 0) > 0).sum(), len(sist))
    for f in ("EOL", "UFV"):
        s = a[a.fonte == f]
        reg("H2", f"energia, só {f}", s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum(), s.gnra_mwmed.sum())
    for mo, s in a.groupby("mod"):
        reg("H2", f"energia, modalidade {mo} (n_ids={s.id_ons.nunique()})",
            s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum(), s.gnra_mwmed.sum())
    s = a[~a.flag_safra_antiga]
    reg("H3", "energia, excluindo FV safra antiga (mai–dez/2024)", s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum(), s.gnra_mwmed.sum())
    s = a[a.id_subsistema == "NE"]
    reg("H2", "energia, só NE", s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum(), s.gnra_mwmed.sum())
    # H4: acumulado jan→mês
    for mes in range(1, 13):
        s = a[a.din_instante.dt.month <= mes]
        reg("H4", f"energia, jan–{mes:02d}/2024", s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum(), s.gnra_mwmed.sum())
    t = pd.DataFrame(linhas)
    t["dist_volt_pp"] = t.pct_ene - 21
    return t


def pct_ene_janela_ago(r: pd.DataFrame) -> pd.DataFrame:
    """H4b: a matéria compara 'primeiros oito meses'. Testa jan–ago de CADA ano contra 21/49/67%."""
    x = r[r.restrito & (r.din_instante.dt.month <= 8)]
    g = x.groupby(x.din_instante.dt.year)
    t = pd.DataFrame({"pct_ene_jan_ago": 100 * g.apply(lambda s: s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum() / s.gnra_mwmed.sum()),
                      "pct_ene_ano_inteiro": 100 * r[r.restrito].groupby(r.din_instante.dt.year).apply(
                          lambda s: s.gnra_mwmed[s.cod_razaorestricao == "ENE"].sum() / s.gnra_mwmed.sum())})
    t["volt"] = t.index.map({2024: 21, 2025: 49, 2026: 67})
    return t


# --------------------------------------------------------------------------- (b) dias críticos

def dias_criticos(r: pd.DataFrame) -> pd.DataFrame:
    """Grade de definições; conta dias que ultrapassam 60% e 80%."""
    ene = r.cod_razaorestricao == "ENE"
    base = pd.DataFrame({"fonte": r.fonte, "sub": r.id_subsistema, "t": r.din_instante,
                         "ger": r.val_geracao.clip(lower=0), "gtot": r.gnra_mwmed, "gene": r.gnra_mwmed.where(ene, 0.0)})
    universos = {"SIN": base, "NE": base[base["sub"] == "NE"], "EOL": base[base.fonte == "EOL"],
                 "UFV": base[base.fonte == "UFV"], "EOL-NE": base[(base.fonte == "EOL") & (base["sub"] == "NE")]}
    periodos = {"out21–ago26": ("2021-10-01", "2026-09-01"), "2025": ("2025-01-01", "2026-01-01"),
                "jan–ago26": ("2026-01-01", "2026-09-01"), "2024": ("2024-01-01", "2025-01-01")}
    out = []
    for (un, b), (res, freq), (num, den) in itertools.product(
            universos.items(), [("dia", "D"), ("hora-máx", "h"), ("semihora-máx", "30min")],
            [("ENE", "potencial"), ("total", "potencial"), ("ENE", "verificada"), ("total", "verificada")]):
        s = b.groupby(b.t.dt.floor(freq))[["ger", "gtot", "gene"]].sum()
        n = s.gene if num == "ENE" else s.gtot
        d = (s.ger + s.gtot) if den == "potencial" else s.ger
        taxa = (n / d).where(d > 0)
        dia = taxa.groupby(taxa.index.normalize()).max()
        for per, (i, f) in periodos.items():
            x = dia[(dia.index >= i) & (dia.index < f)]
            out.append({"universo": un, "resolucao": res, "numerador": num, "denominador": den, "periodo": per,
                        "dias_gt60": int((x > .6).sum()), "dias_gt80": int((x > .8).sum())})
    t = pd.DataFrame(out)
    t["erro_rel_60"] = (t.dias_gt60 - 51).abs() / 51
    t["erro_rel_80"] = (t.dias_gt80 - 12).abs() / 12
    t["aceita"] = (t.erro_rel_60 <= .15) & (t.erro_rel_80 <= .15)
    t["dist"] = np.hypot(t.erro_rel_60, t.erro_rel_80)
    return t.sort_values("dist")


# --------------------------------------------------------------------------- H6 wayback

def wayback_parquets() -> pd.DataFrame:
    s = requests.Session()
    linhas = []
    for pref in ("restricao_coff_eolica_tm/RESTRICAO_COFF_EOLICA_2024", "restricao_coff_fotovoltaica_tm/RESTRICAO_COFF_FOTOVOLTAICA_2024"):
        url = f"https://web.archive.org/cdx/search/cdx?url=ons-aws-prod-opendata.s3.amazonaws.com/dataset/{pref}*&output=json&fl=timestamp,original,statuscode,length"
        try:
            rows = s.get(url, timeout=90).json()[1:]
            linhas += [dict(zip(["timestamp", "url", "status", "bytes"], x)) for x in rows]
        except Exception as e:  # noqa: BLE001
            log.warning("wayback CDX falhou para %s: %s", pref, e)
    return pd.DataFrame(linhas)


def comparar_safras() -> pd.DataFrame:
    """H6: safra antiga (Wayback: EOL capturada em 29/04/2025, FV em 14/10/2025) × safra atual
    (22/09/2026), linha a linha por (id_ons, din_instante). GNRa recalculado igual nas duas
    (max(ref − ger, 0) sob limitação), para isolar mudança de DADO de mudança de fórmula."""
    from comum import PADROES_RESTRICAO, RAW
    linhas, reclass = [], []
    for f in sorted((RAW / "wayback_safra_antiga").glob("*.csv")):
        ts, nome = f.name.split("_", 1)
        fonte = "EOL" if "EOLICA" in nome else "UFV"
        mes = nome[-11:-4]
        a = pd.read_csv(f, sep=";", decimal=".", dtype={"cod_razaorestricao": str, "id_ons": str},
                        parse_dates=["din_instante"])
        pad = PADROES_RESTRICAO[fonte].replace("*", mes)
        n = pd.read_parquet(RAW / pad, columns=["id_ons", "din_instante", "val_geracao", "val_geracaolimitada",
                                                  "val_geracaoreferencia", "cod_razaorestricao"])
        for d in (a, n):
            d["raz"] = d.cod_razaorestricao.astype("string").str.strip().replace("", pd.NA)
            d["gnra"] = (d.val_geracaoreferencia - d.val_geracao).clip(lower=0).where(d.val_geracaolimitada.notna(), 0.0)
        j = a.merge(n, on=["id_ons", "din_instante"], how="outer", suffixes=("_ant", "_nov"), indicator=True)
        ambos = j._merge == "both"
        mud = ambos & (j.raz_ant.fillna("-") != j.raz_nov.fillna("-"))
        linhas.append({"fonte": fonte, "mes": mes, "captura_wayback": ts, "linhas_ant": len(a), "linhas_nov": len(n),
                       "so_na_antiga": int((j._merge == "left_only").sum()), "so_na_nova": int((j._merge == "right_only").sum()),
                       "gnra_ant_gwh": a.gnra.sum() * .5 / 1e3, "gnra_nov_gwh": n.gnra.sum() * .5 / 1e3,
                       "pct_ene_ant": 100 * a.gnra[a.raz == "ENE"].sum() / a.gnra.sum(),
                       "pct_ene_nov": 100 * n.gnra[n.raz == "ENE"].sum() / n.gnra.sum(),
                       "slots_razao_mudou": int(mud.sum()),
                       "ger_mae_mw": float((j.val_geracao_ant - j.val_geracao_nov)[ambos].abs().mean()),
                       "ref_mae_mw": float((j.val_geracaoreferencia_ant - j.val_geracaoreferencia_nov)[ambos].abs().mean())})
        if mud.any():
            reclass.append(j[mud].groupby([j.raz_ant.fillna("sem"), j.raz_nov.fillna("sem")]).size()
                           .rename("n").reset_index().assign(fonte=fonte, mes=mes))
    t = pd.DataFrame(linhas)
    t["dif_gnra_pct"] = (t.gnra_nov_gwh / t.gnra_ant_gwh - 1) * 100
    rc = pd.concat(reclass) if reclass else pd.DataFrame()
    return t, rc


def main() -> int:
    r = carregar()
    mod = modalidade_por_id()
    log.info("modalidades (ids no arquivo por conjunto): %s", mod.value_counts().to_dict())
    a = pct_ene_2024(r, mod)
    a.round(2).to_csv(EDA / "divergencia_pct_ene_2024.csv", index=False)
    log.info("(a) %% ENE 2024 por definição:\n%s", a.round(1).to_string(index=False))
    j = pct_ene_janela_ago(r)
    j.round(2).to_csv(EDA / "divergencia_pct_ene_jan_ago.csv")
    log.info("(a/H4b) %% ENE, janela jan–ago × ano inteiro:\n%s", j.round(1).to_string())

    d = dias_criticos(r)
    d.round(3).to_csv(EDA / "divergencia_dias_criticos.csv", index=False)
    log.info("(b) %d definições testadas; aceitas (erro ≤ 15%% nas duas contagens): %d", len(d), int(d.aceita.sum()))
    log.info("top 12 mais próximas:\n%s", d.head(12).round(2).to_string(index=False))

    w = wayback_parquets()
    w.to_csv(EDA / "divergencia_wayback_2024.csv", index=False)
    log.info("(H6) capturas Wayback de parquets/CSVs 2024: %d %s", len(w),
             w[["timestamp", "url", "status"]].head(10).to_string(index=False) if len(w) else "")
    t, rc = comparar_safras()
    t.round(3).to_csv(EDA / "divergencia_safras_wayback.csv", index=False)
    if len(rc):
        rc.to_csv(EDA / "divergencia_reclassificacao_razao.csv", index=False)
    log.info("(H6) safra antiga × atual, por mês:\n%s", t.drop(columns=["captura_wayback"]).round(2).to_string(index=False))
    if len(rc):
        log.info("(H6) reclassificações de razão (antiga -> nova):\n%s",
                 rc.groupby(["fonte", "raz_ant", "raz_nov"]).n.sum().sort_values(ascending=False).head(12).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
