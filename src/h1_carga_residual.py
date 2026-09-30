"""H1: carga residual PREVISTA do SIN (ciclo pós-baseline, 30/09/2026).

PRÉ-REGISTRO (escrito e confirmado pela usuária ANTES de baixar os dados e de rodar; não alterar depois):
  Hipótese: uma variável sintética de balanço do SIN (carga residual prevista) melhora a previsão da taxa
  ENE diária, porque traduz a condição física sistêmica que gera o corte (sobreoferta do SIN inteiro).

  Feature (especificação ÚNICA, fixada antes de ver qualquer resultado):
    carga_residual_sin_min_frac(D) = min_{p=1..48} [ carga_prog_SIN(D,p) − MMGD_est(D,p)
                                                     − prev_EOL+UFV_SIN(D,p) ] / carga_prog_SIN(D,p)
      carga_prog_SIN   carga global PROGRAMADA (API ONS), soma de N, NE, S e SECO; publicada em D−1
      prev_EOL+UFV     val_previsao de programacao_x_previsao (ONS), soma de todas as usinas; feita em D−1
      MMGD_est(D,h)    FC_MMGD(D−2,h) × cap_GD_SIN(D), com FC_MMGD(D−2,h) = MMGD(D−2,h) / cap_GD_SIN(D−2)
    PROIBIDO: val_programado. Ele já desconta o corte decidido pelo DESSEM (amostra de 10/08/2025:
    previsão − programado = 110 GWh contra ~146 GWh de ENE realizado). A coluna nunca é lida.
    Dias sem as 48 meias horas de previsão e de carga: NaN (sem imputação). Entra só no estágio 2
    (LightGBM, NaN nativo); a Ridge não a vê.

  Protocolo: walk-forward ex-ante estrito com CQR + ACI (baseline limpa, EAR em D−2), NE, idêntico nos
  dois braços; H0 = baseline, H1 = baseline + feature. Comparação PAREADA nos mesmos dias.
  Janela de avaliação: 2025-01-01 a 2026-08-31 (a previsão do ONS só existe desde 2024-10-01).

  Critérios de aceitação, avaliados SEPARADAMENTE para EOL NE e UFV NE (a feature entra só na série
  que passar nos três):
    K1  MAE da mediana (ponderado pela energia potencial) MENOR em H1, com Diebold–Mariano
        (HAC, 7 defasagens) p < 0,05.
    K2  Winkler 90% (ponderado) com queda PONTUAL em H1 e SEM piora significativa (DM: não t > 1,96).
    K3  Cobertura do intervalo de 90% de H1 na janela ∈ [88%, 92%] (C4).
  Métricas SECUNDÁRIAS (reportadas, sem peso na decisão):
    S1  fração dos dias com corte (y > 0) em que o quantil 5% bruto prevê zero (falso "sem corte")
    S2  AUC da mediana para discriminar dia com corte (y > 0) de dia sem corte

Uso:
  .venv/bin/python src/etl_ons.py --datasets programacao_x_previsao --no-wayback
  .venv/bin/python src/h1_carga_residual.py            # feature + walk-forward H0/H1 + veredito
  .venv/bin/python src/h1_carga_residual.py --sens-revisao   # sensibilidade: sem os dias republicados
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from comum import CLEAN, EDA, RAW, setup_logging
from modelagem_probabilistica import CRIT, dados, walk_forward_aci, winkler
from modelagem_walkforward import hac_media

log = setup_logging("h1_carga_residual")
FEATURE = "carga_residual_sin_min_frac"
JANELA = (pd.Timestamp("2025-01-01"), pd.Timestamp("2026-08-31"))
DM_LAGS = 7
CRIT_H1 = {"K1_p": 0.05, "K2_t_piora": 1.96, "K3_faixa": (0.90 - CRIT["C4_tol"], 0.90 + CRIT["C4_tol"])}
COLS_PREV = ["dat_programacao", "num_patamar", "cod_usinapdp", "val_previsao"]  # val_programado: PROIBIDO


# =========================================================================== feature

def previsao_sin() -> pd.DataFrame:
    arqs = sorted((RAW / "programacao_x_previsao").glob("PROGRAMACAO_X_PREVISAO_*.parquet"))
    partes = [pd.read_parquet(f, columns=COLS_PREV) for f in arqs]
    p = pd.concat(partes, ignore_index=True)
    assert "val_programado" not in p.columns
    p["val_previsao"] = pd.to_numeric(p.val_previsao, errors="coerce")
    p["data"] = pd.to_datetime(p.dat_programacao.astype(str), format="%Y%m%d")
    g = p.groupby(["data", "num_patamar"]).agg(prev_mw=("val_previsao", "sum"), n_usinas=("cod_usinapdp", "nunique"))
    log.info("previsão EOL+UFV: %d arquivos, %s a %s, %d usinas (mediana/dia)", len(arqs), p.data.min().date(),
             p.data.max().date(), int(g.n_usinas.median()))
    return g.reset_index()


def carga_prog_sin() -> pd.DataFrame:
    c = pd.read_parquet(RAW / "macro" / "carga_programada.parquet")
    c["data"] = pd.to_datetime(c.dat_referencia)
    c = c.sort_values(["cod_areacarga", "din_referenciautc"])
    c["num_patamar"] = c.groupby(["cod_areacarga", "data"]).cumcount() + 1
    g = c.groupby(["data", "num_patamar"]).agg(carga_mw=("val_cargaglobalprogramada", "sum"),
                                               n_areas=("cod_areacarga", "nunique")).reset_index()
    return g[g.n_areas == 4].drop(columns="n_areas")


def mmgd_estimada() -> pd.DataFrame:
    """MMGD_est(D,h) = MMGD(D−2,h) × capGD(D)/capGD(D−2): persistência do FC horário de D−2 (ex-ante)."""
    h = pd.read_parquet(CLEAN / "carga_mmgd_horaria.parquet")
    h = h.groupby("din_instante").mmgd_mwmed.sum().reset_index()
    gd = pd.read_parquet(CLEAN / "gd_aneel_mensal.parquet").groupby("mes").gd_ufv_cap_mw.sum().rename("cap").reset_index()
    h["data"] = h.din_instante.dt.normalize()
    h["hora"] = h.din_instante.dt.hour
    h = pd.merge_asof(h.sort_values("data"), gd.rename(columns={"mes": "data"}), on="data", direction="backward")
    h["fc"] = h.mmgd_mwmed / h.cap
    h["data"] = h.data + pd.Timedelta(days=2)  # FC de D−2 vira a estimativa do dia D
    h = pd.merge_asof(h.drop(columns="cap").sort_values("data"), gd.rename(columns={"mes": "data"}), on="data",
                      direction="backward")
    h["mmgd_est_mw"] = h.fc * h.cap
    # hora cheia (início do intervalo) -> as duas meias horas: patamares 2h+1 e 2h+2
    out = pd.concat([h.assign(num_patamar=2 * h.hora + k) for k in (1, 2)])
    return out[["data", "num_patamar", "mmgd_est_mw"]]


def montar_feature() -> pd.DataFrame:
    x = (previsao_sin().merge(carga_prog_sin(), on=["data", "num_patamar"], how="inner")
         .merge(mmgd_estimada(), on=["data", "num_patamar"], how="inner"))
    x["residual_frac"] = (x.carga_mw - x.mmgd_est_mw - x.prev_mw) / x.carga_mw
    d = x.groupby("data").agg(n=("residual_frac", "size"), feat=("residual_frac", "min"),
                              prev_mwh=("prev_mw", lambda s: s.sum() * 0.5), carga_mwh=("carga_mw", lambda s: s.sum() * 0.5),
                              patamar_min=("residual_frac", lambda s: x.loc[s.idxmin(), "num_patamar"]))
    d[FEATURE] = d.feat.where(d.n == 48)
    d = d.drop(columns="feat").reset_index()
    todos = pd.date_range(d.data.min(), d.data.max())
    log.info("feature: %d dias com as 48 meias horas; %d dias ausentes no intervalo %s–%s; "
             "meia hora do mínimo (mediana) = %s", int(d[FEATURE].notna().sum()),
             len(todos) - int(d[FEATURE].notna().sum()), d.data.min().date(), d.data.max().date(),
             d.patamar_min.median())
    d.to_parquet(CLEAN / "feature_carga_residual_sin.parquet", index=False)
    return d[["data", FEATURE]]


# =========================================================================== avaliação

def dm(l1: np.ndarray, l0: np.ndarray, escala: float) -> tuple[float, float, float]:
    dd = (l1 - l0) / escala
    t, p = hac_media(dd, DM_LAGS)
    return float(dd.mean()), t, p


def auc(y: pd.Series, s: pd.Series) -> float:
    pos = (y > 0).astype(int)
    return float(roc_auc_score(pos, s)) if pos.nunique() > 1 else np.nan


def comparar(fonte: str, r0: pd.DataFrame, r1: pd.DataFrame) -> dict:
    m = r0.merge(r1, on="data", suffixes=("_0", "_1"))
    m = m[m.data.between(*JANELA)]
    assert len(m) == len(r0[r0.data.between(*JANELA)]) and np.allclose(m.y_0, m.y_1), "pareamento quebrado"
    w, ew = m.w_0, m.w_0.mean()
    mae = {k: np.abs(m[f"y_{k}"] - m[f"q50_{k}"]) * w for k in "01"}
    wk = {k: winkler(m[f"y_{k}"], m[f"lo_{k}"], m[f"hi_{k}"], 0.1) * w for k in "01"}
    d_mae, t_mae, p_mae = dm(mae["1"].values, mae["0"].values, ew)
    d_wk, t_wk, p_wk = dm(wk["1"].values, wk["0"].values, ew)
    cob = {k: float(m[f"dentro_{k}"].mean()) for k in "01"}
    com_corte = m.y_0 > 0
    r = {"fonte": fonte, "sub": "NE", "n_dias": len(m), "dias_com_feature": int(m.feat_1.notna().sum()),
         "mae_q50_H0": float(mae["0"].sum() / w.sum()), "mae_q50_H1": float(mae["1"].sum() / w.sum()),
         "dm_mae_t": t_mae, "dm_mae_p": p_mae,
         "winkler_H0": float(wk["0"].sum() / w.sum()), "winkler_H1": float(wk["1"].sum() / w.sum()),
         "dm_winkler_t": t_wk, "dm_winkler_p": p_wk,
         "cobertura_H0": cob["0"], "cobertura_H1": cob["1"],
         "S1_q05_zero_com_corte_H0": float((m.q05_0[com_corte] <= 1e-9).mean()),
         "S1_q05_zero_com_corte_H1": float((m.q05_1[com_corte] <= 1e-9).mean()),
         "S2_auc_q50_H0": auc(m.y_0, m.q50_0), "S2_auc_q50_H1": auc(m.y_0, m.q50_1)}
    r["K1"] = bool(d_mae < 0 and p_mae < CRIT_H1["K1_p"])
    r["K2"] = bool(d_wk < 0 and not t_wk > CRIT_H1["K2_t_piora"])
    lo, hi = CRIT_H1["K3_faixa"]
    r["K3"] = bool(lo <= cob["1"] <= hi)
    r["H1_aceita"] = r["K1"] and r["K2"] and r["K3"]
    return r


def dias_republicados(limite_dias: int = 7) -> pd.DatetimeIndex:
    """Datas cujo arquivo de previsão foi modificado > limite_dias depois do dia de referência (manifesto)."""
    m = pd.read_csv(RAW / "_manifest.csv")
    m = m[(m.dataset == "programacao_x_previsao") & m.arquivo.str.endswith(".parquet")]
    data = pd.to_datetime(m.arquivo.str.extract(r"(\d{4}_\d{2}_\d{2})")[0], format="%Y_%m_%d")
    mod = pd.to_datetime(m.last_modified_remoto, format="%a, %d %b %Y %H:%M:%S GMT")
    return pd.DatetimeIndex(data[(mod - data) > pd.Timedelta(days=limite_dias)])


def sensibilidade_revisao() -> int:
    """SENSIBILIDADE (não é critério): feature anulada nos dias com arquivo republicado > 7 d depois."""
    feat = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]]
    rep = dias_republicados()
    feat.loc[feat.data.isin(rep), FEATURE] = np.nan
    log.info("sensibilidade: feature anulada em %d dias republicados", int(feat.data.isin(rep).sum()))
    res = []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(feat, on="data", how="left")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE,), tag="H1sens")
        r0 = pd.read_parquet(EDA / f"prob_wf_aci_H0_{fonte}_NE.parquet")
        r1 = pd.read_parquet(EDA / f"prob_wf_aci_H1sens_{fonte}_NE.parquet")
        r0["feat"] = r0.data.map(feat.set_index("data")[FEATURE])
        r1["feat"] = r0.feat
        res.append(comparar(fonte, r0, r1))
    R = pd.DataFrame(res)
    R.to_csv(EDA / "h1_sensibilidade_revisao.csv", index=False)
    log.info("SENSIBILIDADE à republicação:\n%s", R.T.to_string())
    return 0


def main() -> int:
    feat = montar_feature()
    res = []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(feat, on="data", how="left")
        s0 = walk_forward_aci(d, fonte, "NE", tag="H0")
        s1 = walk_forward_aci(d, fonte, "NE", extra=(FEATURE,), tag="H1")
        log.info("%s-NE período inteiro | H0 %s | H1 %s", fonte, {k: round(v, 4) for k, v in s0.items() if isinstance(v, float)},
                 {k: round(v, 4) for k, v in s1.items() if isinstance(v, float)})
        r0 = pd.read_parquet(EDA / f"prob_wf_aci_H0_{fonte}_NE.parquet")
        r1 = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet")
        base = pd.read_parquet(EDA / f"prob_wf_aci_{fonte}_NE.parquet")  # baseline limpa (--wf, 28/09)
        assert len(base) == len(r0) and np.allclose(base[["q50", "lo", "hi"]], r0[["q50", "lo", "hi"]]), \
            "H0 não reproduz a baseline limpa"
        r0["feat"] = r0.data.map(feat.set_index("data")[FEATURE])
        r1["feat"] = r0.feat
        res.append(comparar(fonte, r0, r1))
    R = pd.DataFrame(res)
    R.to_csv(EDA / "h1_veredito.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("H1 VEREDITO (janela %s–%s, critérios pré-registrados):\n%s", JANELA[0].date(), JANELA[1].date(),
             R.T.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(sensibilidade_revisao() if "--sens-revisao" in sys.argv else main())
