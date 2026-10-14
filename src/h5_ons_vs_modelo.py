"""H5: o modelo agrega valor sobre o corte que o ONS já programa na véspera? (14/10/2026)

PRÉ-REGISTRO (escrito e confirmado pela usuária ANTES de rodar qualquer comparação; não alterar depois):
  Contexto: o arquivo programacao_x_previsao de D sai em D−1 (mediana ~20h20 em 2026; 96% até 23h30), então
  `val_programado` é informação ex-ante legítima (h5_publicacao_programado.py). Sinal do ONS, por fonte, no NE:
      taxa_ons(D) = Σ max(val_previsao − val_programado, 0) / Σ val_previsao      (h5_baseline_ons.py)

  Braços (walk-forward ex-ante estrito, mesmas datas de emissão, gap 1 d, passo 7 d):
    B0  ONS bruto: q50 = taxa_ons(D). DESCRITIVO, sem peso na decisão (inclui REL/CNF e cobre ~metade do corte).
    B1  ONS calibrado (ADVERSÁRIO): calibração isotônica por quantil sobre UMA feature (taxa_ons), sem forma
        imposta além de "mais corte programado → mais corte". Treino só com dados até D−2 desde 2024-10-01; CQR (calibração nos últimos min(120, n/3) dias)
        + ACI γ = 0,005, idêntico ao v2.0.
    M0  v2.0 oficial (H0+H1), reaproveitado de prob_wf_aci_H1_{fonte}_NE.parquet.
    M1  v2.0 + taxa_ons como feature extra no estágio 2 (LightGBM; NaN antes de 2024-10).

  Janela: 2025-01-01 a 2026-08-31, EOL NE e UFV NE separadamente, dias comuns aos braços.
  Métricas: MAE da mediana ponderado por w (energia potencial); Winkler 90% ponderado; cobertura 90%.
  Testes: Diebold–Mariano com HAC de 7 defasagens sobre as perdas ponderadas.

  Critérios:
    V   "X agrega valor sobre o ONS" (X = M0 e X = M1, contra B1): MAE de X menor com p < 0,05; OU MAE
        empatado (p ≥ 0,05) com Winkler de X significativamente menor (p < 0,05) e cobertura de X ∈ [88%, 92%].
    K   "M1 melhora o v2.0": K1–K3 da H1 (MAE menor p < 0,05; Winkler sem piora significativa; cobertura
        ∈ [88%, 92%]).
  Leitura fixada antes: M0 passa V → o modelo agrega valor mesmo sem o programado. M0 não passa V e M1 passa
  V e K → produto D+1 = M1. Nem M0 nem M1 passam V → o ONS calibrado basta em D+1; o valor do projeto
  migra para horizontes em que o ONS não publica (H6).
  Secundárias (sem peso): MAE nos dias com corte; AUC dia com corte; métricas por ano; sensibilidade sem os
  dias cujo arquivo foi reescrito > 24 h depois de D (h5_publicacao_s3.csv).

Nota de implementação (antes de ver qualquer resultado): a 1ª execução usou LightGBM quantílico com
restrição monotônica e falhou (o LightGBM não aceita monotone_constraints com objetivo quantil). O B1 passou a
ser τ-quantil ponderado em faixas de igual contagem + PAVA, que é a mesma especificação pré-registrada.

Uso:
  .venv/bin/python src/h5_ons_vs_modelo.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

from comum import CLEAN, EDA, setup_logging
from h1_carga_residual import FEATURE, auc, dm, montar_feature
from modelagem_probabilistica import TAUS, dados, intervalo, walk_forward_aci, winkler
from modelagem_walkforward import GAP, HORIZONTE

log = setup_logging("h5_ons_vs_modelo")
JANELA = (pd.Timestamp("2025-01-01"), pd.Timestamp("2026-08-31"))
INI_ONS = pd.Timestamp("2024-10-01")
F_ONS = "taxa_ons"
GAMMA = 0.005
MIN_TREINO_B1 = 60
COB = (0.88, 0.92)


def sinal_ons(fonte: str) -> pd.DataFrame:
    b = pd.read_parquet(CLEAN / "modelagem" / "h5_baseline_ons.parquet")
    return b[b.fonte == fonte][["data", F_ONS]]


# =========================================================================== B1: ONS calibrado

def quantil_ponderado(y: np.ndarray, w: np.ndarray, t: float) -> float:
    o = np.argsort(y)
    c = np.cumsum(w[o])
    return float(y[o][np.searchsorted(c, t * c[-1])])


def quantis_b1(tr: pd.DataFrame):
    """Isotônica por quantil: τ-quantil ponderado de y em faixas de igual contagem de taxa_ons, depois PAVA
    crescente sobre as faixas e interpolação linear (constante fora do suporte).
    (O LightGBM não aceita restrição monotônica com objetivo quantílico; ver nota na docstring.)"""
    x, y, w = tr[F_ONS].to_numpy(), tr.y_taxa_ene.to_numpy(), tr.w_exposicao.clip(lower=1e-9).to_numpy()
    n_faixas = int(np.clip(len(tr) // 15, 5, 20))
    faixa = pd.qcut(pd.Series(x).rank(method="first"), n_faixas, labels=False).to_numpy()
    centro = np.array([np.median(x[faixa == k]) for k in range(n_faixas)])
    peso = np.array([w[faixa == k].sum() for k in range(n_faixas)])
    curvas = {}
    for t in TAUS:
        q = np.array([quantil_ponderado(y[faixa == k], w[faixa == k], t) for k in range(n_faixas)])
        curvas[t] = IsotonicRegression(increasing=True).fit(centro, q, sample_weight=peso).predict(centro)
    return lambda Z: np.clip(np.sort(np.column_stack(
        [np.interp(Z[F_ONS].to_numpy(), centro, curvas[t]) for t in TAUS]), axis=1), 0, 1)


def walk_forward_b1(d: pd.DataFrame, datas_emissao: pd.DatetimeIndex) -> pd.DataFrame:
    d = d[d[F_ONS].notna() & (d.data >= INI_ONS)].reset_index(drop=True)
    alpha_t, registros = 0.10, []
    for t0 in datas_emissao:
        tr = d[d.data <= t0 - pd.Timedelta(days=GAP + 1)]
        te = d[(d.data >= t0) & (d.data < t0 + pd.Timedelta(days=HORIZONTE))]
        if len(te) == 0 or len(tr) < MIN_TREINO_B1:
            continue
        for r in registros:
            if r["data"] <= t0 - pd.Timedelta(days=GAP + 1) and not r["usado"]:
                alpha_t += GAMMA * (0.10 - (0 if r["dentro"] else 1))
                r["usado"] = True
        n_cal = min(120, len(tr) // 3)
        prop, cal = tr.iloc[:-n_cal], tr.iloc[-n_cal:]
        prever = quantis_b1(prop)
        Qc = prever(cal)
        esc = {(0.05, 0.95): np.maximum(Qc[:, 0] - cal.y_taxa_ene.values, cal.y_taxa_ene.values - Qc[:, -1])}
        Q = prever(te)
        L, U = intervalo(Q, esc, 0.05, 0.95, alpha=float(np.clip(alpha_t, 0.001, 0.999)))
        for i in range(len(te)):
            yv = te.y_taxa_ene.iloc[i]
            registros.append({"data": te.data.iloc[i], "y": yv, "lo": L[i], "hi": U[i], "q50": Q[i, TAUS.index(0.5)],
                              "dentro": bool(L[i] <= yv <= U[i]), "usado": False, "w": te.potencial_mwh.iloc[i]})
    return pd.DataFrame(registros).drop(columns="usado")


# =========================================================================== comparação

def comparar(X: pd.DataFrame, B: pd.DataFrame, rx: str, rb: str, teste: str) -> dict:
    m = X.merge(B, on="data", suffixes=("_x", "_b"))
    assert np.allclose(m.y_x, m.y_b), "alvos diferentes no pareamento"
    w, ew = m.w_x, m.w_x.mean()
    ae = {k: np.abs(m[f"y_{k}"] - m[f"q50_{k}"]) * w for k in "xb"}
    d_mae, t_mae, p_mae = dm(ae["x"].values, ae["b"].values, ew)
    r = {"teste": teste, "X": rx, "B": rb, "n_dias": len(m),
         f"mae_X": float(ae["x"].sum() / w.sum()), f"mae_B": float(ae["b"].sum() / w.sum()),
         "dm_mae_t": t_mae, "dm_mae_p": p_mae}
    if "lo_b" in m and m.lo_b.notna().all():
        wk = {k: winkler(m[f"y_{k}"], m[f"lo_{k}"], m[f"hi_{k}"], 0.1) * w for k in "xb"}
        d_wk, t_wk, p_wk = dm(wk["x"].values, wk["b"].values, ew)
        r.update({"winkler_X": float(wk["x"].sum() / w.sum()), "winkler_B": float(wk["b"].sum() / w.sum()),
                  "dm_winkler_t": t_wk, "dm_winkler_p": p_wk,
                  "cob_X": float(m.dentro_x.mean()), "cob_B": float(m.dentro_b.mean())})
        cob_ok = COB[0] <= r["cob_X"] <= COB[1]
        mae_ganha = d_mae < 0 and p_mae < 0.05
        mae_empata = p_mae >= 0.05
        wk_ganha = d_wk < 0 and p_wk < 0.05
        if teste == "V":
            r["passa"] = bool(mae_ganha or (mae_empata and wk_ganha and cob_ok))
        elif teste == "K":
            r["passa"] = bool(mae_ganha and not t_wk > 1.96 and cob_ok)
    com = m.y_x > 0
    r.update({"mae_X_dias_corte": float((ae["x"][com]).sum() / w[com].sum()),
              "mae_B_dias_corte": float((ae["b"][com]).sum() / w[com].sum()),
              "auc_X": auc(m.y_x, m.q50_x), "auc_B": auc(m.y_x, m.q50_b)})
    for ano in (2025, 2026):
        s = m.data.dt.year == ano
        r[f"mae_X_{ano}"] = float(ae["x"][s].sum() / w[s].sum())
        r[f"mae_B_{ano}"] = float(ae["b"][s].sum() / w[s].sum())
    return r


def dias_reescritos() -> pd.DatetimeIndex:
    p = pd.read_csv(EDA / "h5_publicacao_s3.csv", parse_dates=["data"])
    return pd.DatetimeIndex(p.data[~p.original])


def main() -> int:
    feat = montar_feature()
    rees = dias_reescritos()
    res, sens = [], []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(feat, on="data", how="left").merge(sinal_ons(fonte), on="data", how="left")
        m0 = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE, F_ONS), tag="H5_M1")
        m1 = pd.read_parquet(EDA / f"prob_wf_aci_H5_M1_{fonte}_NE.parquet")
        assert m0.data.equals(m1.data) and np.allclose(m0.y, m1.y), "M1 fora do pareamento com M0"
        # emissões nas mesmas datas do v2.0 (t0 = primeiro dia de cada bloco de 7)
        emissoes = pd.DatetimeIndex(m0.data[(m0.data - m0.data.iloc[0]).dt.days % 7 == 0])
        b1 = walk_forward_b1(d, emissoes)
        b1.assign(fonte=fonte, sub="NE").to_parquet(EDA / f"prob_wf_aci_H5_B1_{fonte}_NE.parquet", index=False)
        b0 = d[["data", "y_taxa_ene", "potencial_mwh", F_ONS]].dropna(subset=[F_ONS]).rename(
            columns={"y_taxa_ene": "y", "potencial_mwh": "w", F_ONS: "q50"}).assign(lo=np.nan, hi=np.nan, dentro=np.nan)

        comuns = set(m0.data) & set(m1.data) & set(b1.data) & set(b0.data)
        jan = lambda r: r[r.data.isin(comuns) & r.data.between(*JANELA)].reset_index(drop=True)  # noqa: E731
        braços = {k: jan(v) for k, v in {"M0": m0, "M1": m1, "B1": b1, "B0": b0}.items()}
        log.info("%s: %d dias comuns na janela (M0 tinha %d)", fonte, len(braços["M0"]), int(m0.data.between(*JANELA).sum()))
        for nome, (x, b, t) in {"M0 vs B1": ("M0", "B1", "V"), "M1 vs B1": ("M1", "B1", "V"),
                                "M1 vs M0": ("M1", "M0", "K"), "B1 vs B0": ("B1", "B0", "-"),
                                "M0 vs B0": ("M0", "B0", "-")}.items():
            res.append({"fonte": fonte, "comparacao": nome, **comparar(braços[x], braços[b], x, b, t)})
            s = {k: v[~v.data.isin(rees)] for k, v in braços.items()}
            sens.append({"fonte": fonte, "comparacao": nome, **comparar(s[x], s[b], x, b, t)})
    R, S = pd.DataFrame(res), pd.DataFrame(sens)
    R.to_csv(EDA / "h5_veredito.csv", index=False)
    S.to_csv(EDA / "h5_sensibilidade_reescritos.csv", index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 40)
    log.info("H5 VEREDITO (janela %s–%s, critérios pré-registrados):\n%s", JANELA[0].date(), JANELA[1].date(),
             R.set_index(["fonte", "comparacao"]).T.to_string())
    log.info("SENSIBILIDADE sem dias reescritos > 24 h:\n%s",
             S.set_index(["fonte", "comparacao"])[["n_dias", "mae_X", "mae_B", "dm_mae_p", "passa"]].to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
