"""Alvo + matrizes de features SEPARADAS por fonte (v3 — sabatina de arquitetura, 24/09/2026).

Mudanças da v3:
  * Pipelines independentes: features_diario_eolica.parquet e features_diario_solar.parquet. A v2
    usava uma matriz única e o dropna sobre a irradiância (que só existe desde abr/2024) descartava
    30 meses de histórico eólico. Outras duas truncagens (janela móvel de 365 d e de 28 d, 176 e
    13 dias) foram eliminadas com aquecimento de 12 meses (comum.INI_BURNIN).
  * Proxy solar com histórico completo para a eólica: fc_mmgd = MMGD_ONS / (GD_ANEEL · 24). Duas
    fontes independentes; FC implícito estável em 0,15–0,23 de 2021 a 2026 (sem quebra).
  * idx_sobreoferta DESCARTADO (pesos 0,75/0,45 e forma funcional arbitrários, não calibrados).
    O bloco estrutural colinear entra cru e é tratado por Ridge/PLS no estágio linear.
  * Asserção: nenhum dia apto de nenhuma fonte pode ter feature ausente.

Saídas (data_clean/modelagem/): alvo_diario, features_diario_eolica, features_diario_solar,
auditoria_features.csv, vif_bloco_estrutural.csv, cobertura_features.csv.
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.tools.tools import add_constant

from comum import CLEAN, FIM_BENCH, FIM_JANELA, INI_JANELA, setup_logging

log = setup_logging("alvo_features")
OUT = CLEAN / "modelagem"

CALENDARIO = ["sabado", "domingo", "feriado_em_dia_util", "ponto_facultativo", "ponte",
              "frac_pop_feriado_estadual", "sen_ano", "cos_ano", "sen_2ano", "cos_2ano"]
ESTRUTURAIS = ["cap_eol_mw", "cap_ufv_mw", "gd_ufv_cap_mw", "interlig_total_mva", "carga_ref_365_mwh"]
CURTO_EOL = ["vento_ms", "fc_mmgd", "anom_carga_sem_mmgd_mwh", "ear_pct_lag1", "ear_se_pct_lag1"]
CURTO_UFV = ["irradiancia_wm2", "vento_ne_ms", "fc_mmgd", "anom_carga_sem_mmgd_mwh", "ear_pct_lag1", "ear_se_pct_lag1"]
FEATURES = {"EOL": ESTRUTURAIS + CURTO_EOL + CALENDARIO, "UFV": ESTRUTURAIS + CURTO_UFV + CALENDARIO}
# ---- v4 (sabatina causal, 25/09/2026): blocos novos, todos no conjunto de informação D−1 -------------
MACRO_LENTO = ["ena_pct_mlt_7d_lag2", "ena_se_pct_mlt_7d_lag2", "ear_pct_lag2", "ear_se_pct_lag2", "oni_disp",
               "brent_usd_lag2", "henry_hub_usd_lag2", "cvu_mediana", "cvu_p25", "ibc_br_yoy_pct",
               "producao_industrial_yoy_pct", "bandeira_nivel", "pos_lei14300", "pos_apagao_2023", "fio_b_pct"]
MACRO_RAPIDO = ["ena_pct_mlt_lag2", "vertimento_turb_mwmed_lag2", "vertimento_sin_mwmed_lag2"]
MEDIADORES = ["cmo_min_rs_mwh", "cmo_medio_rs_mwh", "pld_rs_mwh"]
EXANTE_CARGA = ["anom_carga_prog"]  # carga PROGRAMADA de D vs média verificada passada (ex-ante estrito)
BLOCOS_V4 = MACRO_LENTO + MACRO_RAPIDO + MEDIADORES + EXANTE_CARGA
PODE_NAN = set(MEDIADORES)  # tratados nativamente pelo GBM; nunca entram na Ridge
ARQUIVO = {"EOL": "features_diario_eolica", "UFV": "features_diario_solar"}


# =========================================================================== alvo

def montar_alvo() -> pd.DataFrame:
    d = pd.read_parquet(CLEAN / "curtailment_diario.parquet")
    cap = pd.read_parquet(CLEAN / "capacidade_diaria.parquet")
    for x in (d, cap):
        x["fonte"] = x.fonte.astype(str)
        x["id_subsistema"] = x.id_subsistema.astype(str)
    d = d.merge(cap[["fonte", "id_subsistema", "data", "cap_regra_ons_mw"]], how="left")
    a = pd.DataFrame({"fonte": d.fonte, "id_subsistema": d.id_subsistema, "data": d.data})
    a["y_taxa_ene"] = (d.gnra_ene_mwh / d.potencial_mwh).where(d.potencial_mwh > 0)
    a["y_gnra_ene_mwh"] = d.gnra_ene_mwh
    a["y_pos"] = (d.gnra_ene_mwh > 0).astype("int8")
    pot_sup = d.potencial_mwh + d.gnra_imput_mwh
    a["y_taxa_ene_sup"] = ((d.gnra_ene_mwh + d.gnra_ene_imput_mwh) / pot_sup).where(pot_sup > 0)
    a["potencial_mwh"] = d.potencial_mwh
    a["frac_restr_ref_ausente"] = d.frac_restr_ref_ausente
    a["w_exposicao"] = d.potencial_mwh * (1 - d.frac_restr_ref_ausente)
    a["offset_log"] = np.log((d.cap_regra_ons_mw * 24).where(d.cap_regra_ons_mw > 0))
    a["flag_safra_antiga"] = d.flag_safra_antiga.astype(bool)
    a["apto_modelagem"] = ((d.potencial_mwh > 0) & d.dia_completo & (d.frac_restr_ref_ausente <= 0.5)
                           & ~((d.fonte == "EOL") & (d.id_subsistema == "SE")))
    log.info("alvo: %d linhas; aptas: %d", len(a), int(a.apto_modelagem.sum()))
    return a


# =========================================================================== base comum (subsistema × dia)

def montar_base() -> pd.DataFrame:
    """Todas as variáveis candidatas, desde o aquecimento. Janelas móveis estritamente passadas."""
    cal = pd.read_parquet(CLEAN / "feriados_diario.parquet")
    rec = pd.read_parquet(CLEAN / "recurso_diario.parquet")
    car = pd.read_parquet(CLEAN / "carga_mmgd_diaria.parquet")
    cap = pd.read_parquet(CLEAN / "capacidade_diaria.parquet")
    gd = pd.read_parquet(CLEAN / "gd_aneel_mensal.parquet")
    itl = pd.read_parquet(CLEAN / "interligacao_diaria.parquet")
    ear = pd.read_parquet(CLEAN / "ear_diario.parquet")
    for x in (cal, rec, car, cap, gd, itl, ear):
        for c in ("id_subsistema", "fonte"):
            if c in x:
                x[c] = x[c].astype(str)

    # grade a partir do aquecimento (a carga é o dado mais antigo que precisamos)
    f = car[["id_subsistema", "data", "carga_global_mwh", "carga_sem_mmgd_mwh", "mmgd_mwh"]].copy()
    # grade estendida até o fim da janela: na produção, D (e D−1) ainda não têm carga verificada, mas precisam
    # de linha para receber as features ex-ante. Só acrescenta linhas no fim; as janelas móveis são passadas.
    grade = pd.MultiIndex.from_product([sorted(f.id_subsistema.unique()),
                                        pd.date_range(f.data.min(), FIM_JANELA - pd.Timedelta(days=1))],
                                       names=["id_subsistema", "data"])
    f = f.set_index(["id_subsistema", "data"]).reindex(f.set_index(["id_subsistema", "data"]).index.union(grade)).reset_index()
    f = f.merge(cal, how="left", on=["id_subsistema", "data"])
    doy = f.data.dt.dayofyear
    for k, nome in ((1, "ano"), (2, "2ano")):
        f[f"sen_{nome}"] = np.sin(2 * np.pi * k * doy / 365.25)
        f[f"cos_{nome}"] = np.cos(2 * np.pi * k * doy / 365.25)
    r = rec.pivot_table(index=["id_subsistema", "data"], columns="fonte", values=["vento_ms", "irradiancia_wm2"])
    r = pd.DataFrame({"vento_ms": r[("vento_ms", "EOL")], "irradiancia_wm2": r[("irradiancia_wm2", "UFV")]}).reset_index()
    f = f.merge(r, how="left")
    vne = r[r.id_subsistema == "NE"][["data", "vento_ms"]].rename(columns={"vento_ms": "vento_ne_ms"})
    f = f.merge(vne, how="left", on="data")
    c = cap.pivot_table(index=["id_subsistema", "data"], columns="fonte", values="cap_regra_ons_mw")
    c.columns = [f"cap_{x.lower()}_mw" for x in c.columns]
    f = f.merge(c.reset_index(), how="left")
    g = gd.rename(columns={"mes": "data"})[["id_subsistema", "data", "gd_ufv_cap_mw"]]
    f = pd.merge_asof(f.sort_values("data"), g.sort_values("data"), on="data", by="id_subsistema", direction="backward")
    f = f.merge(itl[["id_subsistema", "data", "interlig_total_mva"]], how="left")
    e = ear[["id_subsistema", "data", "ear_pct"]].sort_values(["id_subsistema", "data"]).copy()
    e["ear_pct_lag1"] = e.groupby("id_subsistema").ear_pct.shift(1)
    f = f.merge(e[["id_subsistema", "data", "ear_pct_lag1"]], how="left")
    f = f.merge(e[e.id_subsistema == "SE"][["data", "ear_pct_lag1"]].rename(columns={"ear_pct_lag1": "ear_se_pct_lag1"}),
                how="left", on="data")

    f = f.sort_values(["id_subsistema", "data"]).reset_index(drop=True)
    # Imputação ESPACIAL CAUSAL do vento onde não há nenhuma leitura válida no subsistema-dia
    # (5 subsistema-dias: EOL-N ×3, EOL-SE ×2): vento_NE do dia × mediana da razão sub/NE nos 28 dias ANTERIORES.
    # Só usa informação exógena do próprio dia e do passado; flag registra o caso.
    razao = (f.vento_ms / f.vento_ne_ms).where(f.id_subsistema != "NE")
    razao_passada = razao.groupby(f.id_subsistema).transform(lambda s: s.shift(1).rolling(28, min_periods=7).median())
    faltou = f.vento_ms.isna() & f.vento_ne_ms.notna() & razao_passada.notna()
    f["vento_imputado_espacial"] = faltou
    f.loc[faltou, "vento_ms"] = f.vento_ne_ms[faltou] * razao_passada[faltou]
    log.info("vento imputado espacialmente (causal): %s", f.loc[faltou, ["id_subsistema", "data"]].astype(str).values.tolist())
    grp = f.groupby("id_subsistema")
    f["carga_ref_365_mwh"] = grp.carga_global_mwh.transform(lambda s: s.shift(1).rolling(365, min_periods=300).mean())
    f["_base28"] = grp.carga_sem_mmgd_mwh.transform(lambda s: s.shift(1).rolling(28, min_periods=21).mean())
    f["anom_carga_sem_mmgd_mwh"] = f.carga_sem_mmgd_mwh / f._base28 - 1
    # proxy solar exógeno com histórico completo: FC implícito da MMGD (estimativa ONS por irradiância)
    f["fc_mmgd"] = f.mmgd_mwh / (f.gd_ufv_cap_mw * 24)
    # v4: bloco macro/hidro/preços/regulação (já no conjunto D−1) + carga programada ex-ante
    mac = pd.read_parquet(CLEAN / "macro_diario.parquet")
    mac["id_subsistema"] = mac.id_subsistema.astype(str)
    n0 = len(f)
    f = f.merge(mac, how="left", on=["id_subsistema", "data"])
    assert len(f) == n0 and not f.duplicated(["id_subsistema", "data"]).any(), "merge macro duplicou linhas"
    # base28 é COLUNA (não Series solta): imune a reordenação/duplicação no merge
    f["anom_carga_prog"] = f.carga_prog_mwh / f._base28 - 1
    f = f.drop(columns="_base28")
    return f[f.data >= INI_JANELA].reset_index(drop=True)


# =========================================================================== auditoria

LINHAGEM = {
    **{c: ("calendário", False, True, "") for c in CALENDARIO},
    "cap_eol_mw": ("cadastro ONS (regra de apuração)", False, True, "estrutural — estágio linear"),
    "cap_ufv_mw": ("cadastro ONS (regra de apuração)", False, True, "estrutural — estágio linear"),
    "gd_ufv_cap_mw": ("ANEEL DatConexao", False, True, "estrutural; leve look-ahead de cadastro (Q-14)"),
    "interlig_total_mva": ("topologia ONS", False, True, "estrutural; teto térmico"),
    "carga_ref_365_mwh": ("API carga, shift(1).rolling(365)", False, True, "estrutural"),
    "vento_ms": ("_detail EOL (anemômetro)", False, False, "observado no dia; exige previsão em produção"),
    "vento_ne_ms": ("_detail EOL NE", False, False, "idem; competição sistêmica p/ a FV"),
    "irradiancia_wm2": ("_detail FV (piranômetro)", False, False, "só desde abr/2024 -> SÓ no pipeline solar"),
    "fc_mmgd": ("MMGD ONS / GD ANEEL", False, False, "proxy de irradiância com histórico desde 2021"),
    "anom_carga_sem_mmgd_mwh": ("API carga; base 28 d passada", False, False, "choque de demanda do dia"),
    "ear_pct_lag1": ("EAR d−1", False, True, ""), "ear_se_pct_lag1": ("EAR SE d−1", False, True, ""),
    "idx_sobreoferta": ("pesos fixos 0,75/0,45", False, True,
                        "DESCARTADO: pesos e forma funcional arbitrários; bloco colinear vai p/ Ridge/PLS"),
    "fc_potencial": ("(ger+GNRa)/cap", True, False, "CONTÉM O ALVO"),
    "carga_liq_pot": ("carga − (ger+GNRa)", True, False, "CONTÉM O ALVO"),
    "intercambio_liquido": ("balanço", True, False, "endógena"),
    "ger_hidraulica / ger_termica": ("balanço", True, False, "endógena (despacho simultâneo)"),
    "tempo_dias": ("índice", False, True, "descartado: não-físico; bloco estrutural já cobre a tendência"),
}


def vif(X: pd.DataFrame) -> pd.Series:
    Xc = add_constant(X.dropna(), has_constant="add")
    return pd.Series([variance_inflation_factor(Xc.values, i) for i in range(1, Xc.shape[1])], index=X.columns)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    A = montar_alvo()
    B = montar_base()
    cob, vifs = [], []
    for fonte, cols in FEATURES.items():
        a = A[(A.fonte == fonte) & A.apto_modelagem][["id_subsistema", "data"]]
        subs = sorted(a.id_subsistema.unique())
        extra = [c for c in BLOCOS_V4 + ["carga_prog_fallback", "rigidez_frac_rede_lag2", "rigidez_n_restricoes_lag2"] if c not in cols]
        F = B[B.id_subsistema.isin(subs)][["id_subsistema", "data"] + cols + extra].assign(fonte=fonte)
        j = a.merge(F, how="left", on=["id_subsistema", "data"])
        faltam_v4 = j[[c for c in BLOCOS_V4 if c not in PODE_NAN]].isna().sum()
        if faltam_v4.sum():
            raise AssertionError(f"{fonte}: blocos v4 com ausentes em dias aptos: {faltam_v4[faltam_v4 > 0].to_dict()}")
        for s, gj in j.groupby("id_subsistema"):
            cob.append({"fonte": fonte, "id_subsistema": s, "dias_aptos": len(gj),
                        "dias_com_feature_ausente": int(gj[cols].isna().any(axis=1).sum()),
                        "primeiro_dia": gj.data.min().date(), "ultimo_dia": gj.data.max().date()})
        falt = j[cols].isna().sum()
        if falt.sum():
            log.error("%s: features ausentes em dias aptos:\n%s", fonte, falt[falt > 0].to_string())
            for c in falt[falt > 0].index:
                log.error("   %s ausente em: %s", c, j.loc[j[c].isna(), ["id_subsistema", "data"]].head(8).values.tolist())
            raise AssertionError(f"{fonte}: histórico truncado por feature ausente")
        log.info("%s: %d dias aptos em %s, NENHUM com feature ausente (%d features)", fonte, len(j), subs, len(cols))
        F.to_parquet(OUT / f"{ARQUIVO[fonte]}.parquet", index=False)
        ne = j[(j.id_subsistema == "NE") & (j.data < FIM_BENCH)]
        v = vif(ne[ESTRUTURAIS])
        vifs.append(pd.DataFrame({"fonte": fonte, "feature": v.index, "vif": v.values}))
        log.info("%s NE: VIF do bloco estrutural (esperado alto; tratado por Ridge/PLS): %s", fonte, v.round(0).to_dict())
    pd.DataFrame(cob).to_csv(OUT / "cobertura_features.csv", index=False)
    pd.concat(vifs).to_csv(OUT / "vif_bloco_estrutural.csv", index=False)
    aud = pd.DataFrame([{"feature": k, "origem": v[0], "contem_alvo": v[1], "conhecida_ex_ante": v[2], "comentario": v[3],
                         "pipeline_eolica": k in FEATURES["EOL"], "pipeline_solar": k in FEATURES["UFV"]}
                        for k, v in LINHAGEM.items()])
    aud.to_csv(OUT / "auditoria_features.csv", index=False)
    A.to_parquet(OUT / "alvo_diario.parquet", index=False)
    for velho in ("features_diario.parquet", "features_selecionadas.csv", "vif_iteracoes.csv", "teste_vazamento_temporal.csv"):
        (OUT / velho).unlink(missing_ok=True)  # matriz única da v2: removida para não ser usada por engano
    log.info("cobertura:\n%s", pd.DataFrame(cob).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
