"""H3: modelo hurdle (ocorrência × magnitude) com quantis de mistura (30/09/2026).

PRÉ-REGISTRO (escrito e confirmado pela usuária ANTES de rodar; não alterar depois):
  Hipótese: separar a OCORRÊNCIA do corte (P(y > 0)) da MAGNITUDE (y | y > 0) melhora o modelo em relação
  à baseline oficial (H0 + carga_residual_sin_min_frac da H1), tratando a fronteira de decisão à parte.

  Especificação única:
    1. Classificador: LightGBM binário para 1{y > 0} (sem limiar: só 0,2% dos dias têm 0 < y < 0,001), mesmas
       features e hiperparâmetros do estágio 2 da baseline (incluindo a feature da H1), peso = w_exposicao.
       SEM decaimento temporal: o decaimento é a hipótese seguinte (janela deslizante); misturá-lo aqui
       impediria atribuir o efeito. Risco aceito conscientemente: o treino cumulativo tem 74–87% de zeros
       antes de 2025, contra 24–30% na janela de teste (prior probability shift).
    2. Magnitude: mesma estrutura da baseline (Ridge com grade estendida como init_score + LightGBM
       quantílico), treinada só nos dias com y > 0, numa grade densa TAUS_G de 13 quantis.
       Salvaguarda (pré-registrada): com menos de 30 dias positivos no treino, G = quantis empíricos dos
       positivos; sem nenhum positivo, todos os quantis = 0. Só ocorre em origens antigas da EOL.
    3. Mistura: P(Y ≤ y) = (1 − p) + p·G(y). Quantil τ = 0 se τ ≤ 1 − p; senão G⁻¹((τ − (1 − p)) / p),
       interpolado linearmente na grade (fora da grade: valor da borda). Saem os mesmos 7 quantis de hoje;
       CQR + ACI ficam idênticos. A mediana vale exatamente 0 quando p < 0,5.

  Protocolo: o mesmo walk-forward ex-ante (CQR + ACI). H0 = baseline oficial (tem de reproduzir
  prob_wf_aci_H1_* exatamente); H3 = hurdle com as mesmas features. Pareada em 2025-01-01..2026-08-31.
  Critérios (idênticos à H1 e à H2, por série):
    K1  MAE da mediana menor, Diebold–Mariano (HAC, 7 defasagens) p < 0,05
    K2  Winkler 90% com queda pontual e sem piora significativa (não t > 1,96)
    K3  cobertura de 90% ∈ [88%, 92%]
  Secundárias (sem peso):
    S1  quantil 5% = 0 em dia com corte
    S2  AUC da mediana para dia com corte. VICIADA CONTRA O HURDLE (mediana = 0 em muitos dias gera empates),
        registrado antes de ver o número
    S3  AUC e escore de Brier do p̂ do classificador (descritivo; a baseline não tem p̂)
    S4  falso zero (mediana = 0 em dia com corte) e falso positivo (mediana > 0 em dia sem corte)

Uso:
  .venv/bin/python src/h3_hurdle.py
"""
from __future__ import annotations

import sys

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from comum import CLEAN, EDA, setup_logging
from h1_carga_residual import FEATURE as FEATURE_H1, comparar
from modelagem_probabilistica import LGBQ, N_ROUNDS, TAUS, dados, ridge_ext, walk_forward_aci

log = setup_logging("h3_hurdle")
TAUS_G = [0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.98]
LGBB = {k: v for k, v in LGBQ.items() if k != "objective"} | {"objective": "binary"}
MIN_POS = 30


def ajustar_hurdle(tr: pd.DataFrame, s1: list[str], s2: list[str]):
    y, w = tr.y_taxa_ene, tr.w_exposicao.clip(lower=1e-9)
    pos = (y > 0).to_numpy()
    clf = lgb.train(LGBB, lgb.Dataset(tr[s2], pos.astype(int), weight=w), N_ROUNDS) if 0 < pos.sum() < len(pos) else None
    p_const = float(pos.mean())
    if pos.sum() >= MIN_POS:
        tp = tr[pos]
        f1, a = ridge_ext(tp[s1], tp.y_taxa_ene, tp.w_exposicao.clip(lower=1e-9))
        b = f1(tp[s1])
        mods = {t: lgb.train(dict(LGBQ, alpha=t), lgb.Dataset(tp[s2], tp.y_taxa_ene, weight=tp.w_exposicao.clip(lower=1e-9),
                                                             init_score=b), N_ROUNDS) for t in TAUS_G}

        def quantis_g(X: pd.DataFrame) -> np.ndarray:
            off = f1(X[s1])
            return np.clip(np.sort(np.column_stack([mods[t].predict(X[s2], raw_score=True) + off for t in TAUS_G]), axis=1), 0, 1)
    else:
        a = np.nan
        emp = np.quantile(y[pos], TAUS_G) if pos.any() else np.zeros(len(TAUS_G))

        def quantis_g(X: pd.DataFrame) -> np.ndarray:
            return np.tile(emp, (len(X), 1))

    def prever(X: pd.DataFrame) -> np.ndarray:
        p = clf.predict(X[s2]) if clf is not None else np.full(len(X), p_const)
        G = quantis_g(X)
        pp = np.clip(p, 1e-6, 1)[:, None]
        u = (np.asarray(TAUS)[None, :] - (1 - pp)) / pp
        Q = np.zeros((len(X), len(TAUS)))
        for i in range(len(X)):
            Q[i] = np.where(u[i] <= 0, 0.0, np.interp(u[i], TAUS_G, G[i]))
        prever.p = p
        return np.clip(np.sort(Q, axis=1), 0, 1)
    return prever, a


def secundarias(fonte: str, r0: pd.DataFrame, r1: pd.DataFrame) -> dict:
    m = r0.merge(r1, on="data", suffixes=("_0", "_1"))
    m = m[m.data.between("2025-01-01", "2026-08-31")]
    corte = m.y_0 > 0
    out = {"fonte": fonte}
    for k in "01":
        z = m[f"q50_{k}"] <= 1e-9
        out[f"S4_falso_zero_H{k}"] = float(z[corte].mean())
        out[f"S4_falso_positivo_H{k}"] = float((~z)[~corte].mean())
    p = m.p_corte_1
    out["S3_auc_p"] = float(roc_auc_score(corte.astype(int), p))
    out["S3_brier_p"] = float(np.mean((p - corte.astype(int)) ** 2))
    out["S3_p_medio"] = float(p.mean())
    out["S3_freq_corte"] = float(corte.mean())
    return out


def main() -> int:
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE_H1]]
    res, sec = [], []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(h1, on="data", how="left")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE_H1,), tag="H3_0")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE_H1,), tag="H3", ajuste=ajustar_hurdle)
        r0 = pd.read_parquet(EDA / f"prob_wf_aci_H3_0_{fonte}_NE.parquet")
        r1 = pd.read_parquet(EDA / f"prob_wf_aci_H3_{fonte}_NE.parquet")
        base = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet")  # baseline oficial (H0 + H1)
        assert len(base) == len(r0) and np.allclose(base[["q50", "lo", "hi"]], r0[["q50", "lo", "hi"]]), \
            "H0 da H3 não reproduz a baseline oficial"
        r0["feat"] = r0.data.map(h1.set_index("data")[FEATURE_H1])
        r1["feat"] = r0.feat
        res.append(comparar(fonte, r0, r1))
        sec.append(secundarias(fonte, r0, r1))
    R = pd.DataFrame(res).merge(pd.DataFrame(sec), on="fonte")
    R.to_csv(EDA / "h3_veredito.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("H3 VEREDITO (critérios pré-registrados, idênticos à H1/H2):\n%s", R.T.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
