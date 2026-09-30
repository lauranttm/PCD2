"""Diagnóstico empírico da função de perda para GBM (LightGBM) — NÃO é o modelo final.

SUPERADO pela sabatina de arquitetura (modelagem_walkforward.py). Mantido por rastreabilidade;
na v3 lê as matrizes separadas por fonte e as features comuns (sem idx_sobreoferta).

Pergunta: dado um alvo diário em [0, 1], inflado de zeros e assimétrico, qual objetivo usar?
Formulações comparadas (mesmas features, mesmos hiperparâmetros, validação temporal):
  L1  l2 sobre y_taxa                    (ingênua: ignora limites e heterocedasticidade)
  L2  l2 sobre log1p(y_taxa), expm1      (transformação: viés de retransformação de Jensen)
  L3  xentropy sobre y_taxa, peso = exposição   (quase-verossimilhança Bernoulli / logit fracionário)
  L4  tweedie(p=1,5) sobre GNRa_ENE (MWh), init_score = log(cap·24)  (exposição EXÓGENA)
  L5  hurdle: binary(y>0) × l2 sobre y|y>0
  L6  L3 + init_score = logit de um GLM binomial em idx_sobreoferta (base estrutural EXTRAPOLÁVEL:
      árvores são constantes por partes e não extrapolam uma feature que só cresce)
Validação: rolling origin, 3 dobras de teste de 4 meses (set/25–dez/25, jan/26–abr/26, mai/26–ago/26),
treino = todo o passado. Métricas no teste (ponderadas pelo potencial):
  mae_taxa, vies_energia_pct (Σ previsto / Σ real − 1), deviance_bernoulli, auc_zero (ordenação de dias com corte)
"""
from __future__ import annotations

import sys
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.metrics import roc_auc_score

from comum import CLEAN, EDA, setup_logging

warnings.filterwarnings("ignore", category=UserWarning)
log = setup_logging("diagnostico_loss")
M = CLEAN / "modelagem"
DOBRAS = [("2025-09-01", "2026-01-01"), ("2026-01-01", "2026-05-01"), ("2026-05-01", "2026-09-01")]
PARAMS = dict(learning_rate=0.03, num_leaves=15, min_data_in_leaf=20, feature_fraction=0.9, bagging_fraction=0.9,
              bagging_freq=1, lambda_l2=1.0, verbose=-1, seed=42)
N_ROUNDS = 500


def dados() -> tuple[pd.DataFrame, list[str]]:
    """v3: lê as matrizes SEPARADAS por fonte (a matriz única da v2 truncava a EOL em abr/2024)."""
    from alvo_features import FEATURES
    A = pd.read_parquet(M / "alvo_diario.parquet")
    partes = []
    for fonte, arq in (("EOL", "features_diario_eolica"), ("UFV", "features_diario_solar")):
        F = pd.read_parquet(M / f"{arq}.parquet").drop(columns="fonte")
        a = A[A.apto_modelagem & (A.id_subsistema == "NE") & (A.fonte == fonte)]
        partes.append(a.merge(F, on=["id_subsistema", "data"], how="inner"))
    d = pd.concat(partes, ignore_index=True)
    cols = sorted(set(FEATURES["EOL"]) & set(FEATURES["UFV"]))  # comuns às duas fontes
    d = d.sort_values(["fonte", "data"])
    g = d.groupby("fonte")
    for k in (7, 28):
        num = g.apply(lambda x: (x.y_gnra_ene_mwh.shift(1).rolling(k, min_periods=k // 2).sum()), include_groups=False)
        den = g.apply(lambda x: (x.potencial_mwh.shift(1).rolling(k, min_periods=k // 2).sum()), include_groups=False)
        d[f"ar_taxa_{k}d"] = (num / den).reset_index(level=0, drop=True)
    return d.dropna(subset=cols + ["y_taxa_ene", "ar_taxa_28d"]), cols


def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def monot(cols):
    sinais = {"domingo": 1, "sabado": 1, "feriado_em_dia_util": 1}
    return [sinais.get(c, 0) for c in cols]


def treinar(params, X, y, w=None, init=None):
    """Early stopping: valida nos últimos 60 dias do treino (temporal), até 3000 rodadas; depois
    re-treina no treino inteiro com o nº ótimo de rodadas. Remove o viés de comparação da v1
    (500 rodadas fixas subajustavam objetivos no espaço logit)."""
    n_val = 60
    ds_tr = lgb.Dataset(X.iloc[:-n_val], y.iloc[:-n_val], weight=None if w is None else w.iloc[:-n_val],
                        init_score=None if init is None else np.asarray(init)[:-n_val])
    ds_va = lgb.Dataset(X.iloc[-n_val:], y.iloc[-n_val:], weight=None if w is None else w.iloc[-n_val:],
                        init_score=None if init is None else np.asarray(init)[-n_val:], reference=ds_tr)
    m = lgb.train(params, ds_tr, 3000, valid_sets=[ds_va], callbacks=[lgb.early_stopping(100, verbose=False)])
    best = max(m.best_iteration, 50)
    return lgb.train(params, lgb.Dataset(X, y, weight=w, init_score=init), best)


def ajustar_prever(nome, tr, te, cols):
    if nome.endswith("+AR"):
        cols = cols + ["ar_taxa_7d", "ar_taxa_28d"]
        nome = nome[:-3].strip()
    Xtr, Xte = tr[cols], te[cols]
    w = tr.w_exposicao.clip(lower=0)
    p = dict(PARAMS, monotone_constraints=monot(cols))
    if nome == "L1 l2(taxa)":
        m = treinar(dict(p, objective="regression"), Xtr, tr.y_taxa_ene)
        return np.clip(m.predict(Xte), 0, 1)
    if nome == "L1w l2(taxa) pond.":
        m = treinar(dict(p, objective="regression"), Xtr, tr.y_taxa_ene, w=w)
        return np.clip(m.predict(Xte), 0, 1)
    if nome == "L3u xentropy s/ peso":
        m = treinar(dict(p, objective="cross_entropy"), Xtr, tr.y_taxa_ene)
        return m.predict(Xte)
    if nome == "L2 l2(log1p)":
        m = treinar(dict(p, objective="regression"), Xtr, np.log1p(tr.y_taxa_ene))
        return np.clip(np.expm1(m.predict(Xte)), 0, 1)
    if nome == "L3 xentropy pond.":
        m = treinar(dict(p, objective="cross_entropy"), Xtr, tr.y_taxa_ene, w=w)
        return m.predict(Xte)
    if nome == "L4 tweedie+offset":
        m = treinar(dict(p, objective="tweedie", tweedie_variance_power=1.5), Xtr, tr.y_gnra_ene_mwh, init=tr.offset_log)
        e = np.exp(m.predict(Xte, raw_score=True) + te.offset_log)
        return np.clip(e / te.potencial_mwh, 0, 1)  # taxa implícita (só p/ comparar; o alvo é energia)
    if nome == "L5 hurdle":
        c = treinar(dict(p, objective="binary"), Xtr, tr.y_pos)
        pos = tr.y_pos == 1
        r = treinar(dict(p, objective="cross_entropy"), Xtr[pos], tr.y_taxa_ene[pos], w=w[pos])
        return c.predict(Xte) * r.predict(Xte)
    if nome == "L6 xentropy+base GLM":
        X = sm.add_constant(tr[["cap_ufv_mw"]])
        glm = sm.GLM(tr.y_taxa_ene, X, family=sm.families.Binomial(), freq_weights=w / w.mean()).fit()
        b_tr = logit(glm.predict(X))
        b_te = logit(glm.predict(sm.add_constant(te[["cap_ufv_mw"]], has_constant="add")))
        m = treinar(dict(p, objective="cross_entropy"), Xtr, tr.y_taxa_ene, w=w, init=b_tr)
        return 1 / (1 + np.exp(-(m.predict(Xte, raw_score=True) + b_te)))
    raise ValueError(nome)


def metricas(te, yhat):
    y, w = te.y_taxa_ene.to_numpy(), te.potencial_mwh.to_numpy()
    e_real, e_prev = (y * w).sum(), (yhat * w).sum()
    p = np.clip(yhat, 1e-6, 1 - 1e-6)
    dev = -2 * np.sum(w * (y * np.log(p) + (1 - y) * np.log(1 - p))) / w.sum()
    return {"mae_taxa_pond": np.average(np.abs(y - yhat), weights=w), "vies_energia_pct": 100 * (e_prev / e_real - 1),
            "deviance_bernoulli": dev, "auc_dia_com_corte": roc_auc_score(te.y_pos, yhat) if te.y_pos.nunique() > 1 else np.nan,
            "taxa_media_real": np.average(y, weights=w), "taxa_media_prev": np.average(yhat, weights=w),
            "idx_teste_max_sobre_treino_max": np.nan}


def main() -> int:
    d, cols = dados()
    nomes = ["L1 l2(taxa)", "L1w l2(taxa) pond.", "L2 l2(log1p)", "L3 xentropy pond.", "L3u xentropy s/ peso",
             "L4 tweedie+offset", "L5 hurdle", "L6 xentropy+base GLM",
             "L1 l2(taxa) +AR", "L3 xentropy pond. +AR", "L4 tweedie+offset +AR", "L5 hurdle +AR"]
    linhas, prev = [], []
    for fonte in ("EOL", "UFV"):
        x = d[d.fonte == fonte].sort_values("data")
        for i, (ini, fim) in enumerate(DOBRAS, 1):
            tr, te = x[x.data < ini], x[(x.data >= ini) & (x.data < fim)]
            frac_fora = (te.cap_ufv_mw > tr.cap_ufv_mw.max()).mean()
            for n in nomes:
                yhat = ajustar_prever(n, tr, te, cols)
                prev.append(pd.DataFrame({"fonte": fonte, "dobra": i, "data": te.data.values, "formulacao": n,
                                          "y": te.y_taxa_ene.values, "w": te.potencial_mwh.values, "yhat": yhat}))
                mt = metricas(te, yhat)
                mt.update(fonte=fonte, dobra=i, teste=f"{ini[:7]}→{fim[:7]}", n_treino=len(tr), n_teste=len(te),
                          formulacao=n, frac_teste_fora_do_suporte_idx=frac_fora)
                linhas.append(mt)
            log.info("%s dobra %d (%s): treino %d, teste %d; %.0f%% dos dias de teste com idx acima do máx. do treino",
                     fonte, i, ini[:7], len(tr), len(te), 100 * frac_fora)
    t = pd.DataFrame(linhas).drop(columns="idx_teste_max_sobre_treino_max")
    t.to_csv(EDA / "diagnostico_loss_dobras.csv", index=False)
    r = (t.groupby(["fonte", "formulacao"])[["mae_taxa_pond", "vies_energia_pct", "deviance_bernoulli", "auc_dia_com_corte"]]
          .agg(["mean"]).droplevel(1, axis=1))
    r["abs_vies_medio"] = t.assign(a=t.vies_energia_pct.abs()).groupby(["fonte", "formulacao"]).a.mean()
    r.round(4).to_csv(EDA / "diagnostico_loss_resumo.csv")
    log.info("resumo (média das 3 dobras):\n%s", r.round(4).to_string())
    log.info("por dobra (viés de energia %%):\n%s", t.pivot_table(index=["fonte", "formulacao"], columns="dobra",
                                                                  values="vies_energia_pct").round(1).to_string())
    dm = diebold_mariano(pd.concat(prev, ignore_index=True))
    dm.round(4).to_csv(EDA / "diagnostico_loss_diebold_mariano.csv", index=False)
    log.info("Diebold–Mariano (erro absoluto ponderado; HAC Newey–West 7 lags), vs. L3 e vs. L1:\n%s",
             dm.round(3).to_string(index=False))
    return 0


def diebold_mariano(p: pd.DataFrame, lags: int = 7) -> pd.DataFrame:
    """d_t = w_t(|e_A,t| − |e_B,t|) / mean(w); H0: E[d]=0. Estatística com variância HAC (Bartlett)."""
    p = p.assign(perda=np.abs(p.y - p.yhat) * p.w / p.w.mean())
    out = []
    for fonte, g in p.groupby("fonte"):
        L = g.pivot_table(index=["dobra", "data"], columns="formulacao", values="perda")
        for ref in ("L3 xentropy pond.", "L1 l2(taxa)"):
            for c in L.columns:
                if c == ref:
                    continue
                d = (L[c] - L[ref]).dropna().to_numpy()
                n, dbar = len(d), d.mean()
                dc = d - dbar
                gamma = [np.dot(dc[k:], dc[:n - k]) / n for k in range(lags + 1)]
                var = gamma[0] + 2 * sum((1 - k / (lags + 1)) * gamma[k] for k in range(1, lags + 1))
                t = dbar / np.sqrt(var / n)
                from scipy import stats
                out.append({"fonte": fonte, "referencia": ref, "formulacao": c, "dif_perda_media": dbar,
                            "dm_stat": t, "p_valor": 2 * (1 - stats.norm.cdf(abs(t))),
                            "leitura": "pior que ref" if t > 1.96 else ("melhor que ref" if t < -1.96 else "indistinguível")})
    return pd.DataFrame(out)


if __name__ == "__main__":
    sys.exit(main())
