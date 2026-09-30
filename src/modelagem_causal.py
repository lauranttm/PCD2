"""Sabatina causal (25/09/2026): o bloco macro-climático, econômico e regulatório destrava a
extrapolação estrutural (OOD) da arquitetura M3c?

Variantes (todas M3c = Ridge no estágio 1 + LightGBM L2 nos resíduos):
  A    M3c base            estágio 1: estrutural | estágio 2: features da sabatina anterior
  B    M3c causal          estágio 1: estrutural + MACRO_LENTO | estágio 2: + MACRO_RAPIDO + carga programada;
                           EAR corrigido de d−1 para d−2 (conjunto de informação D−1)
  B+m  B + mediadores      + CMO/PLD (DESSEM, ex-ante) no estágio 2 — melhora previsão, NÃO é causal
  C    PLACEBO (20 seeds)  como B, mas MACRO_LENTO e MACRO_RAPIDO substituídos por AR(1) SINTÉTICOS com a mesma
                           persistência (φ = autocorrelação lag-1 diária de cada variável real). Controla o
                           "ganho" que vem só de graus de liberdade/variáveis lentas quaisquer.
  D    ex-ante estrito     como B, mas clima (vento, irradiância, fc_mmgd) de D−2 e carga PROGRAMADA de D no lugar
                           da carga/clima observados (sem oráculo meteorológico)

Protocolos: OOD estrutural congelado (8 testes: EOL N/NE/S × cortes dez/24 e jun/25; UFV NE/SE × jun/25) e,
para NE, walk-forward (step 7, horizonte 7, gap 1).
Métricas (ponderadas pelo potencial): RMSE, MAE, viés de energia, R²_OOS (vs. média do treino e vs.
persistência), Diebold–Mariano (HAC) vs. P0 e vs. A; meta-análise de Fisher dos p unilaterais B<A;
posição de B na distribuição dos 20 placebos (p empírico).
"""
from __future__ import annotations

import sys
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy import stats

from alvo_features import CALENDARIO, CURTO_EOL, CURTO_UFV, ESTRUTURAIS, EXANTE_CARGA, MACRO_LENTO, MACRO_RAPIDO, MEDIADORES
from comum import EDA, setup_logging
from modelagem_walkforward import CORTES_OOD, GAP, HORIZONTE, LGB, MIN_TREINO, N_ROUNDS, STEP, carregar, hac_media, ridge_cv

warnings.filterwarnings("ignore")
log = setup_logging("modelagem_causal")
SERIES = [("EOL", "NE"), ("EOL", "N"), ("EOL", "S"), ("UFV", "NE"), ("UFV", "SE")]
N_PLACEBO = 20
VARIANTES = (("A", "A M3c base"), ("B", "B M3c causal"), ("B+m", "B+m com mediadores"), ("D", "D ex-ante estrito"),
             ("B2", "B2 hidrologia (DAG) no estágio 1"), ("B3", "B3 PCA macro no estágio 1"))
LAG1 = {"ear_pct_lag1": "ear_pct_lag2", "ear_se_pct_lag1": "ear_se_pct_lag2"}  # correção D−1
HIDRO_S1 = ["ena_pct_mlt_7d_lag2", "ena_se_pct_mlt_7d_lag2", "ear_pct_lag2", "ear_se_pct_lag2"]


# =========================================================================== conjuntos de features

def conjuntos(fonte: str, variante: str) -> tuple[list[str], list[str]]:
    curto = CURTO_EOL if fonte == "EOL" else CURTO_UFV
    base2 = ESTRUTURAIS + curto + CALENDARIO
    if variante == "A":
        return ESTRUTURAIS, base2
    curto_b = [LAG1.get(c, c) for c in curto]
    if variante == "D":  # ex-ante estrito: clima de D−2, carga programada no lugar da observada
        curto_b = [f"{c}_lag2" if c in ("vento_ms", "irradiancia_wm2", "vento_ne_ms", "fc_mmgd") else c for c in curto_b]
        curto_b = [c for c in curto_b if c != "anom_carga_sem_mmgd_mwh"]
    s1 = ESTRUTURAIS + MACRO_LENTO
    if variante == "B2":   # DAG: só a hidrologia tem canal DIRETO p/ sobreoferta não mediado por algo já medido
        s1 = ESTRUTURAIS + HIDRO_S1
    if variante == "B3":   # PCA(3) do bloco macro lento, ajustado só no treino (colunas "pc_macro_*")
        s1 = ESTRUTURAIS + [f"pc_macro_{k}" for k in range(3)]
    s2 = ESTRUTURAIS + curto_b + CALENDARIO + MACRO_LENTO + MACRO_RAPIDO + EXANTE_CARGA
    if variante == "B+m":
        s2 = s2 + MEDIADORES
    uniq = lambda L: list(dict.fromkeys(L))  # EAR d−2 entra pelo curto prazo corrigido e pelo bloco macro
    return uniq(s1), uniq(s2)


def preparar(d: pd.DataFrame) -> pd.DataFrame:
    """Clima defasado 2 dias (variante D). Por calendário: merge na data + 2."""
    d = d.sort_values("data").copy()
    for c in ("vento_ms", "irradiancia_wm2", "vento_ne_ms", "fc_mmgd"):
        if c in d:
            s = d.set_index("data")[c]
            d[f"{c}_lag2"] = s.reindex(d.data - pd.Timedelta(days=2)).to_numpy()
    return d


def placebo(d: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Substitui MACRO_LENTO e MACRO_RAPIDO por AR(1) sintéticos com a mesma persistência e escala."""
    rng = np.random.default_rng(seed)
    p = d.copy()
    for c in MACRO_LENTO + MACRO_RAPIDO:
        x = d[c].astype(float)
        phi = float(np.clip(x.autocorr(1), 0, 0.9999)) if x.std() > 0 else 0.0
        e = rng.normal(size=len(x)) * np.sqrt(max(1 - phi ** 2, 1e-6))
        z = np.empty(len(x)); z[0] = rng.normal()
        for t in range(1, len(x)):
            z[t] = phi * z[t - 1] + e[t]
        p[c] = x.mean() + x.std() * z
    return p


# =========================================================================== modelo M3c genérico

def com_pca(tr: pd.DataFrame, te: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """PCA(3) do bloco MACRO_LENTO ajustada SÓ no treino (padronização e cargas não veem o teste)."""
    from sklearn.decomposition import PCA
    from sklearn.preprocessing import StandardScaler
    cols = [c for c in MACRO_LENTO if tr[c].std() > 0]
    sc = StandardScaler().fit(tr[cols])
    pca = PCA(3).fit(sc.transform(tr[cols]))
    tr, te = tr.copy(), te.copy()
    for X in (tr, te):
        Z = pca.transform(sc.transform(X[cols]))
        for k in range(3):
            X[f"pc_macro_{k}"] = Z[:, k]
    return tr, te


def m3c(tr: pd.DataFrame, te: pd.DataFrame, s1: list[str], s2: list[str]) -> np.ndarray:
    y, w = tr.y_taxa_ene, tr.w_exposicao.clip(lower=1e-9)
    if any(c.startswith("pc_macro_") for c in s1):
        tr, te = com_pca(tr, te)
    # guarda: coluna constante na janela de treino (ex.: pos_apagao_2023 = 1 em toda a janela FV) torna o
    # estágio 1 singular (nº de condição infinito na iteração 1) — é removida do estágio linear
    s1 = [c for c in s1 if tr[c].std() > 1e-12]
    f1, _, _ = ridge_cv(tr[s1], y, w)
    b_tr, b_te = f1(tr[s1]), f1(te[s1])
    m = lgb.train(LGB, lgb.Dataset(tr[s2], y - b_tr, weight=w), N_ROUNDS)
    return np.clip(b_te + m.predict(te[s2]), 0, 1)


def persistencia(tr: pd.DataFrame, n: int) -> np.ndarray:
    u = tr.tail(7)
    return np.full(n, np.average(u.y_taxa_ene, weights=u.w_exposicao.clip(lower=1e-9)))


# =========================================================================== métricas

def metricas(g: pd.DataFrame, media_treino: float) -> dict:
    y, p, w = g.y.to_numpy(), g.yhat.to_numpy(), g.w.to_numpy()
    sse = np.sum(w * (y - p) ** 2)
    sst_mean = np.sum(w * (y - media_treino) ** 2)
    return {"rmse": np.sqrt(sse / w.sum()), "mae": np.average(np.abs(y - p), weights=w),
            "vies_energia_pct": 100 * ((p * w).sum() / (y * w).sum() - 1),
            "r2_oos_vs_media_treino": 1 - sse / sst_mean}


def dm(a: pd.Series, b: pd.Series, lags: int) -> tuple[float, float, float]:
    """DM sobre perda ABSOLUTA ponderada. Retorna (estatística, p bilateral, p unilateral 'a melhor que b')."""
    d = (a - b).dropna().to_numpy()
    t, p2 = hac_media(d, lags)
    return t, p2, stats.norm.cdf(t)


# =========================================================================== protocolos

def ood(d: pd.DataFrame, fonte: str, sub: str, corte: str, placebos: list[pd.DataFrame]) -> tuple[pd.DataFrame, list[dict]]:
    c = pd.Timestamp(corte)
    sel = lambda x: (x[x.data <= c], x[x.data > c + pd.Timedelta(days=GAP)])
    tr, te = sel(d)
    prev = {"P0 persistência": persistencia(tr, len(te))}
    for v, nome in VARIANTES:
        s1, s2 = conjuntos(fonte, v)
        prev[nome] = m3c(tr, te, s1, s2)
    plac = {"C": [], "C2": []}   # C: placebo casado com B; C2: casado com B2
    for k, dp in enumerate(placebos):
        trp, tep = sel(dp)
        for tag, v in (("C", "B"), ("C2", "B2")):
            s1, s2 = conjuntos(fonte, v)
            plac[tag].append(m3c(trp, tep, s1, s2))
    base = pd.DataFrame({"data": te.data.values, "y": te.y_taxa_ene.values, "w": te.potencial_mwh.values})
    long = pd.concat([base.assign(modelo=n, yhat=v) for n, v in prev.items()]
                     + [base.assign(modelo=f"{tag} placebo {k:02d}", yhat=v) for tag, L in plac.items() for k, v in enumerate(L)],
                     ignore_index=True)
    long = long.assign(fonte=fonte, sub=sub, corte=corte)
    media_tr = np.average(tr.y_taxa_ene, weights=tr.potencial_mwh)
    perda = long.assign(l=np.abs(long.y - long.yhat) * long.w / long.w.mean()).pivot_table(index="data", columns="modelo", values="l")
    sq = long.assign(l=(long.y - long.yhat) ** 2 * long.w).pivot_table(index="data", columns="modelo", values="l")
    linhas = []
    for n in long.modelo.unique():
        g = long[long.modelo == n]
        m = metricas(g, media_tr)
        m["r2_oos_vs_persistencia"] = 1 - sq[n].sum() / sq["P0 persistência"].sum()
        for ref in ("P0 persistência", "A M3c base"):
            if n != ref:
                t, p2, p1 = dm(perda[n], perda[ref], 14)
                m[f"dm_vs_{ref[:2].strip()}"] = t
                m[f"p_dm_vs_{ref[:2].strip()}"] = p2
                m[f"p1_melhor_que_{ref[:2].strip()}"] = p1
        linhas.append({"fonte": fonte, "sub": sub, "corte": corte, "modelo": n, "n_treino": len(tr), "n_teste": len(te),
                       "frac_teste_fora_suporte": float((te.cap_vre_mw > tr.cap_vre_mw.max()).mean()), **m})
    return long, linhas


def walk_forward(d: pd.DataFrame, fonte: str, sub: str) -> pd.DataFrame:
    inicio = d.data.min() + pd.Timedelta(days=MIN_TREINO[fonte])
    out = []
    for t0 in pd.date_range(inicio, d.data.max(), freq=f"{STEP}D"):
        tr = d[d.data <= t0 - pd.Timedelta(days=GAP + 1)]
        te = d[(d.data >= t0) & (d.data < t0 + pd.Timedelta(days=HORIZONTE))]
        if len(te) == 0:
            continue
        base = pd.DataFrame({"data": te.data.values, "y": te.y_taxa_ene.values, "w": te.potencial_mwh.values})
        out.append(base.assign(modelo="P0 persistência", yhat=persistencia(tr, len(te))))
        for v, nome in VARIANTES:
            s1, s2 = conjuntos(fonte, v)
            out.append(base.assign(modelo=nome, yhat=m3c(tr, te, s1, s2)))
    return pd.concat(out, ignore_index=True).assign(fonte=fonte, sub=sub)


# =========================================================================== colinearidade do novo bloco

def diagnostico_colinearidade(d: pd.DataFrame, fonte: str) -> dict:
    from sklearn.preprocessing import StandardScaler
    from statsmodels.stats.outliers_influence import variance_inflation_factor
    s1, _ = conjuntos(fonte, "B")
    X = StandardScaler().fit_transform(d[s1])
    vifs = {c: variance_inflation_factor(np.c_[np.ones(len(X)), X], i + 1) for i, c in enumerate(s1)}
    sv = np.linalg.svd(X, compute_uv=False)
    _, alpha, _ = ridge_cv(d[s1], d.y_taxa_ene, d.w_exposicao.clip(lower=1e-9))
    gl_efetivos = float(np.sum(sv ** 2 / (sv ** 2 + alpha)))
    rho_t = {c: float(pd.Series(d[c].values).corr(pd.Series(np.arange(len(d))), method="spearman")) for c in s1}
    return {"fonte": fonte, "n_vars_estagio1": len(s1), "numero_condicao": float(sv[0] / sv[-1]),
            "alpha_ridge": alpha, "graus_liberdade_efetivos": gl_efetivos, "vif": vifs, "rho_spearman_tempo": rho_t}


# =========================================================================== main

def main() -> int:
    todos, linhas, wf, col = [], [], [], []
    for fonte, sub in SERIES:
        d = preparar(carregar(fonte, sub))
        if sub == "NE":
            col.append(diagnostico_colinearidade(d, fonte))
            log.info("%s-NE colinearidade estágio 1 (B): %d vars, nº condição %.0f, α=%.3g, gl efetivos %.1f",
                     fonte, col[-1]["n_vars_estagio1"], col[-1]["numero_condicao"], col[-1]["alpha_ridge"], col[-1]["graus_liberdade_efetivos"])
        placebos = [placebo(d, s) for s in range(N_PLACEBO)]
        for c in CORTES_OOD[fonte]:
            if d.data.min() < pd.Timestamp(c) - pd.Timedelta(days=MIN_TREINO[fonte]):
                lo, li = ood(d, fonte, sub, c, placebos)
                todos.append(lo); linhas += li
                r = pd.DataFrame(li).set_index("modelo")
                log.info("%s-%s OOD %s: MAE A=%.4f B=%.4f B+m=%.4f D=%.4f | placebo mediana=%.4f",
                         fonte, sub, c, r.loc["A M3c base", "mae"], r.loc["B M3c causal", "mae"], r.loc["B+m com mediadores", "mae"],
                         r.loc["D ex-ante estrito", "mae"], r[r.index.str.startswith("C placebo")].mae.median())
        if sub == "NE":
            wf.append(walk_forward(d, fonte, sub))
    res = pd.DataFrame(linhas)
    res.to_csv(EDA / "causal_ood_metricas.csv", index=False)
    pd.concat(todos).to_parquet(EDA / "causal_ood_previsoes.parquet", index=False)
    pd.DataFrame([{k: v for k, v in c.items() if not isinstance(v, dict)} for c in col]).to_csv(EDA / "causal_colinearidade.csv", index=False)
    pd.DataFrame([{"fonte": c["fonte"], "feature": k, "vif": v, "rho_tempo": c["rho_spearman_tempo"][k]}
                  for c in col for k, v in c["vif"].items()]).to_csv(EDA / "causal_vif_estagio1.csv", index=False)

    # ---- inferência agregada sobre os 8 testes OOD ---------------------------------------------------
    chave = ["fonte", "sub", "corte"]
    A_ = res[res.modelo == "A M3c base"].set_index(chave)
    inf, ag_all = [], []
    for nome, tag in (("B M3c causal", "C"), ("B2 hidrologia (DAG) no estágio 1", "C2"), ("B3 PCA macro no estágio 1", None),
                      ("B+m com mediadores", None), ("D ex-ante estrito", None)):
        X = res[res.modelo == nome].set_index(chave)
        ag = pd.DataFrame({"mae_A": A_.mae, "mae": X.mae, "p1_melhor_que_A": X.p1_melhor_que_A})
        if tag:
            P = res[res.modelo.str.startswith(f"{tag} placebo")].groupby(chave)
            ag["mae_placebo_mediana"] = P.mae.median()
            ag["p_empirico_vs_placebos"] = [(1 + (res[(res.modelo.str.startswith(f"{tag} placebo")) & (res.fonte == k[0]) & (res["sub"] == k[1])
                                                      & (res.corte == k[2])].mae <= X.loc[k, "mae"]).sum()) / (1 + N_PLACEBO) for k in ag.index]
        sinais = int((ag.mae < ag.mae_A).sum())
        inf.append({"modelo": nome, "melhor_que_A": sinais, "n_testes": len(ag),
                    "p_teste_sinal": stats.binomtest(sinais, len(ag), 0.5, alternative="greater").pvalue,
                    "fisher_p_melhor_que_A": stats.combine_pvalues(ag.p1_melhor_que_A.clip(1e-12, 1), method="fisher")[1],
                    "mae_medio_rel_A_pct": 100 * (ag.mae / ag.mae_A - 1).mean()})
        ag_all.append(ag.reset_index().assign(modelo=nome))
    inf = pd.DataFrame(inf)
    pd.concat(ag_all).to_csv(EDA / "causal_ood_agregado.csv", index=False)
    inf.to_csv(EDA / "causal_ood_inferencia.csv", index=False)
    log.info("INFERÊNCIA AGREGADA OOD (8 testes):\n%s", inf.round(4).to_string(index=False))
    log.info("por teste:\n%s", pd.concat(ag_all).round(4).to_string(index=False))

    w = pd.concat(wf)
    w.to_parquet(EDA / "causal_wf_previsoes.parquet", index=False)
    lw = []
    for (f, s), g in w.groupby(["fonte", "sub"]):
        perda = g.assign(l=np.abs(g.y - g.yhat) * g.w / g.w.mean()).pivot_table(index="data", columns="modelo", values="l")
        for n, gm in g.groupby("modelo"):
            m = metricas(gm, np.nan)
            m.pop("r2_oos_vs_media_treino")
            row = {"fonte": f, "sub": s, "modelo": n, **m}
            if n != "A M3c base":
                row["dm_vs_A"], row["p_dm_vs_A"], _ = dm(perda[n], perda["A M3c base"], 7)
            lw.append(row)
    lw = pd.DataFrame(lw)
    lw.to_csv(EDA / "causal_wf_metricas.csv", index=False)
    log.info("WALK-FORWARD NE:\n%s", lw.round(4).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
