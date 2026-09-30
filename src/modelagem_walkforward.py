"""Arquitetura de modelagem + validação walk-forward (sabatina de arquitetura, 24/09/2026).

Problema: tendência determinística de alta (expansão de capacidade). Árvores são constantes por
partes e NÃO extrapolam — na sabatina 1, 68–100% dos dias de teste estavam fora do suporte do treino.

Arquiteturas comparadas (mesmos dados, mesmos protocolos):
  P0   persistência: taxa ponderada dos 7 dias mais recentes DISPONÍVEIS (respeita o gap)
  M1   LightGBM puro (todas as features)                       <- a arquitetura criticada
  M2   Ridge puro (estrutural + curto prazo + calendário + interações)
  M3a  DOIS ESTÁGIOS aditivo:  Ridge(estrutural + harmônicos + estrutural×harmônicos)
                               + LightGBM nos RESÍDUOS (curto prazo + calendário)
  M3m  DOIS ESTÁGIOS multiplicativo: ŷ = ŷ₁ · ĝ(x), ĝ = LightGBM em y/ŷ₁ (desvio RELATIVO ao
       baseline linear — a amplitude sazonal é multiplicativa, EDA §4)
  M3p  como M3a, estágio 1 = PLS (componentes escolhidos por CV temporal) em vez de Ridge
Colinearidade do bloco estrutural (VIF até 123): tratada por Ridge (α por CV temporal interna)
ou PLS — sem pesos fixos (o idx_sobreoferta foi descartado).

Protocolos:
  (i)  WALK-FORWARD operacional: janela de treino EXPANSIVA (mín. 365 d EOL / 270 d UFV),
       step = 7 d, horizonte = 7 d, GAP = 1 d (para prever D, o último dia de treino é D−2:
       na programação de D feita em D−1 o dia D−1 ainda não está apurado).
  (ii) OOD ESTRUTURAL: modelo CONGELADO num corte e prevendo ~14 meses à frente sem retreino.
       É o único teste que mede extrapolação de verdade — o walk-forward avança 7 d por vez e
       mantém o teste perto do suporte (por construção, mascara o problema).
Estatística: Diebold–Mariano com variância HAC (Newey–West) sobre a perda absoluta ponderada;
regressão do erro assinado na DISTÂNCIA OOD (quanto a capacidade VRE do dia excede o máx. do
treino), com erros HAC — inclinação ≈ 0 ⇔ o modelo extrapola sem viés crescente.

Features: data_clean/modelagem/features_diario_{eolica,solar}.parquet (pipelines separados).
Saídas: data_clean/eda/wf_*.csv, ood_*.csv, estabilidade_coef_estrutural.csv
"""
from __future__ import annotations

import argparse
import sys
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from sklearn.cross_decomposition import PLSRegression
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler

from alvo_features import CALENDARIO, CURTO_EOL, CURTO_UFV, ESTRUTURAIS
from comum import CLEAN, EDA, FIM_BENCH, setup_logging

warnings.filterwarnings("ignore")
log = setup_logging("modelagem_walkforward")
M = CLEAN / "modelagem"
HARM = ["sen_ano", "cos_ano", "sen_2ano", "cos_2ano"]
ESTR_SIN = ["sin_cap_eol_mw", "sin_cap_ufv_mw", "sin_gd_ufv_cap_mw"]
CURTO = {"EOL": CURTO_EOL, "UFV": CURTO_UFV}
MIN_TREINO = {"EOL": 365, "UFV": 270}
STEP, HORIZONTE, GAP = 7, 7, 1
ALPHAS = np.logspace(-3, 3, 13)
LGB = dict(objective="regression", learning_rate=0.05, num_leaves=15, min_data_in_leaf=20, feature_fraction=0.9,
           bagging_fraction=0.9, bagging_freq=1, lambda_l2=1.0, verbose=-1, seed=42, num_threads=4)
N_ROUNDS = 300
CORTES_OOD = {"EOL": ["2024-12-31", "2025-06-30"], "UFV": ["2025-06-30"]}
MODELOS = ["P0 persistência", "M1 LightGBM puro", "M2 Ridge puro", "M3a 2 estágios aditivo",
           "M3m 2 estágios multiplicativo", "M3p 2 estágios PLS",
           # iteração 2 (após diagnóstico: interações estrutural×harmônicos explodem a amplitude sazonal OOD)
           "M3b 2 estágios Ridge-tendência", "M4 desvio da persistência", "M5 2 estágios GLM-logit",
           # iteração 3: estágio 2 também vê o bloco estrutural (interações clima × escala no suporte)
           "M3c 2 estágios Ridge-tendência + estrutural no GBM",
           # iteração 4: estágio 1 com estrutura LOCAL + SIN
           "M3d 2 estágios Ridge local+SIN + estrutural no GBM"]


# =========================================================================== dados

def carregar(fonte: str, sub: str) -> pd.DataFrame:
    A = pd.read_parquet(M / "alvo_diario.parquet")
    arq = "features_diario_eolica" if fonte == "EOL" else "features_diario_solar"
    F = pd.read_parquet(M / f"{arq}.parquet")
    a = A[(A.fonte == fonte) & (A.id_subsistema == sub) & A.apto_modelagem]
    d = a.merge(F[F.id_subsistema == sub].drop(columns="fonte"), on=["id_subsistema", "data"], how="left")
    d = d[d.data < FIM_BENCH].sort_values("data").reset_index(drop=True)
    cols = ESTRUTURAIS + CURTO[fonte] + CALENDARIO
    assert not d[cols].isna().any().any(), "feature ausente em dia apto"
    d["cap_vre_mw"] = d.cap_eol_mw + d.cap_ufv_mw + d.gd_ufv_cap_mw
    # bloco estrutural do SIN (iteração 4): o corte de N e S é em parte IMPORTADO da sobreoferta
    # sistêmica (NE exportador) — o estágio 1 só com estrutura local não o captura.
    cap = pd.read_parquet(CLEAN / "capacidade_diaria.parquet")
    sin = cap.groupby(["data", cap.fonte.astype(str)]).cap_regra_ons_mw.sum().unstack()
    sin.columns = [f"sin_cap_{c.lower()}_mw" for c in sin.columns]
    gd = pd.read_parquet(CLEAN / "gd_aneel_mensal.parquet").groupby("mes").gd_ufv_cap_mw.sum().rename("sin_gd_ufv_cap_mw")
    sin = pd.merge_asof(sin.reset_index().sort_values("data"), gd.reset_index().rename(columns={"mes": "data"}),
                        on="data", direction="backward")
    return d.merge(sin, on="data", how="left")


def interacoes(X: pd.DataFrame) -> pd.DataFrame:
    """estrutural × harmônicos: permite amplitude sazonal crescente com a escala (multiplicativa)."""
    out = X[ESTRUTURAIS + HARM].copy()
    for e in ESTRUTURAIS:
        for h in HARM:
            out[f"{e}×{h}"] = X[e] * X[h]
    return out


# =========================================================================== estágio linear

def ridge_cv(X: pd.DataFrame, y: pd.Series, w: pd.Series):
    """Ridge com padronização e α escolhido por CV TEMPORAL interna (TimeSeriesSplit(4)), MAE ponderado."""
    sc = StandardScaler().fit(X)
    Z = sc.transform(X)
    tss = TimeSeriesSplit(4)
    melhor, a_best = np.inf, ALPHAS[len(ALPHAS) // 2]
    for a in ALPHAS:
        erros = []
        for tr, va in tss.split(Z):
            m = Ridge(alpha=a).fit(Z[tr], y.iloc[tr], sample_weight=w.iloc[tr])
            erros.append(np.average(np.abs(y.iloc[va] - m.predict(Z[va])), weights=w.iloc[va]))
        if np.mean(erros) < melhor:
            melhor, a_best = np.mean(erros), a
    m = Ridge(alpha=a_best).fit(Z, y, sample_weight=w)
    return lambda Xn: m.predict(sc.transform(Xn)), a_best, m


def pls_cv(X: pd.DataFrame, y: pd.Series, w: pd.Series):
    sc = StandardScaler().fit(X)
    Z = sc.transform(X)
    tss = TimeSeriesSplit(4)
    melhor, k_best = np.inf, 1
    for k in range(1, min(6, X.shape[1]) + 1):
        erros = []
        for tr, va in tss.split(Z):
            m = PLSRegression(n_components=k, scale=False).fit(Z[tr], y.iloc[tr])
            erros.append(np.average(np.abs(y.iloc[va] - m.predict(Z[va]).ravel()), weights=w.iloc[va]))
        if np.mean(erros) < melhor:
            melhor, k_best = np.mean(erros), k
    m = PLSRegression(n_components=k_best, scale=False).fit(Z, y)
    return lambda Xn: m.predict(sc.transform(Xn)).ravel(), k_best


# =========================================================================== modelos

def ajustar(nome: str, tr: pd.DataFrame, te: pd.DataFrame, fonte: str) -> np.ndarray:
    y, w = tr.y_taxa_ene, tr.w_exposicao.clip(lower=1e-9)
    todas = ESTRUTURAIS + CURTO[fonte] + CALENDARIO
    curto = CURTO[fonte] + CALENDARIO
    if nome == "P0 persistência":
        # últimos 7 dias do TREINO (que já termina em D−2 por causa do gap), ponderado pelo potencial
        u = tr.tail(7)
        return np.full(len(te), np.average(u.y_taxa_ene, weights=u.w_exposicao.clip(lower=1e-9)))
    if nome == "M1 LightGBM puro":
        m = lgb.train(LGB, lgb.Dataset(tr[todas], y, weight=w), N_ROUNDS)
        return np.clip(m.predict(te[todas]), 0, 1)
    if nome == "M2 Ridge puro":
        sem_harm = [c for c in curto if c not in HARM]  # harmônicos já entram no bloco de interações
        Xtr = pd.concat([interacoes(tr), tr[sem_harm]], axis=1)
        Xte = pd.concat([interacoes(te), te[sem_harm]], axis=1)
        f, _, _ = ridge_cv(Xtr, y, w)
        return np.clip(f(Xte), 0, 1)
    if nome in ("M3a 2 estágios aditivo", "M3m 2 estágios multiplicativo"):
        f1, _, _ = ridge_cv(interacoes(tr), y, w)
        b_tr, b_te = f1(interacoes(tr)), f1(interacoes(te))
        if nome.startswith("M3a"):
            m = lgb.train(LGB, lgb.Dataset(tr[curto], y - b_tr, weight=w), N_ROUNDS)
            return np.clip(b_te + m.predict(te[curto]), 0, 1)
        eps = 0.005  # piso do baseline p/ o desvio relativo (taxas ~0 em 2021–22 tornariam y/ŷ₁ instável)
        btr, bte = np.clip(b_tr, eps, 1), np.clip(b_te, eps, 1)
        m = lgb.train(LGB, lgb.Dataset(tr[curto], y / btr, weight=w * btr), N_ROUNDS)
        return np.clip(bte * np.clip(m.predict(te[curto]), 0, None), 0, 1)
    if nome == "M3p 2 estágios PLS":
        f1, _ = pls_cv(interacoes(tr), y, w)
        b_tr, b_te = f1(interacoes(tr)), f1(interacoes(te))
        m = lgb.train(LGB, lgb.Dataset(tr[curto], y - b_tr, weight=w), N_ROUNDS)
        return np.clip(b_te + m.predict(te[curto]), 0, 1)
    if nome == "M3b 2 estágios Ridge-tendência":
        # estágio 1 = SÓ tendência estrutural (sem harmônicos/interações); sazonalidade e clima no estágio 2
        f1, _, _ = ridge_cv(tr[ESTRUTURAIS], y, w)
        b_tr, b_te = f1(tr[ESTRUTURAIS]), f1(te[ESTRUTURAIS])
        m = lgb.train(LGB, lgb.Dataset(tr[curto], y - b_tr, weight=w), N_ROUNDS)
        return np.clip(b_te + m.predict(te[curto]), 0, 1)
    if nome == "M3c 2 estágios Ridge-tendência + estrutural no GBM":
        f1, _, _ = ridge_cv(tr[ESTRUTURAIS], y, w)
        b_tr, b_te = f1(tr[ESTRUTURAIS]), f1(te[ESTRUTURAIS])
        m = lgb.train(LGB, lgb.Dataset(tr[todas], y - b_tr, weight=w), N_ROUNDS)
        return np.clip(b_te + m.predict(te[todas]), 0, 1)
    if nome == "M3d 2 estágios Ridge local+SIN + estrutural no GBM":
        e1 = ESTRUTURAIS + ESTR_SIN
        f1, _, _ = ridge_cv(tr[e1], y, w)
        b_tr, b_te = f1(tr[e1]), f1(te[e1])
        m = lgb.train(LGB, lgb.Dataset(tr[todas], y - b_tr, weight=w), N_ROUNDS)
        return np.clip(b_te + m.predict(te[todas]), 0, 1)
    if nome == "M4 desvio da persistência":
        # estacionarização (opção b): alvo = y − nível recente DISPONÍVEL (média ponderada dos 7 dias
        # que terminam no dia D−2, respeitando o gap). O nível acompanha a tendência sozinho; o GBM
        # aprende só o desvio (clima, calendário, choque de carga) — que é estacionário.
        nivel = _nivel_persistencia(tr)
        dev = y - nivel.reindex(tr.index)
        ok = dev.notna()
        m = lgb.train(LGB, lgb.Dataset(tr.loc[ok, curto], dev[ok], weight=w[ok]), N_ROUNDS)
        base = np.average(tr.tail(7).y_taxa_ene, weights=tr.tail(7).w_exposicao.clip(lower=1e-9))
        return np.clip(base + m.predict(te[curto]), 0, 1)
    if nome == "M5 2 estágios GLM-logit":
        # estágio 1 = GLM binomial (quase-verossimilhança, alvo fracionário) com penalidade ridge sobre
        # estrutural + harmônicos SEM interações: a escala logit produz sazonalidade multiplicativa
        # e saturação em [0,1] sem parâmetros extras. α por CV temporal. Estágio 2 = GBM no resíduo.
        f1 = glm_logit_cv(tr[ESTRUTURAIS + HARM], y, w)
        b_tr, b_te = f1(tr[ESTRUTURAIS + HARM]), f1(te[ESTRUTURAIS + HARM])
        sem_harm = [c for c in curto if c not in HARM]
        m = lgb.train(LGB, lgb.Dataset(tr[sem_harm], y - b_tr, weight=w), N_ROUNDS)
        return np.clip(b_te + m.predict(te[sem_harm]), 0, 1)
    raise ValueError(nome)


def _nivel_persistencia(d: pd.DataFrame) -> pd.Series:
    """Para cada dia t: taxa ponderada dos 7 dias [t−8, t−2] (mesmo gap do protocolo)."""
    num = (d.y_taxa_ene * d.w_exposicao).shift(2).rolling(7, min_periods=5).sum()
    den = d.w_exposicao.shift(2).rolling(7, min_periods=5).sum()
    return num / den


def glm_logit_cv(X: pd.DataFrame, y: pd.Series, w: pd.Series):
    sc = StandardScaler().fit(X)
    Z = sm.add_constant(sc.transform(X), has_constant="add")
    ww = (w / w.mean()).to_numpy()
    tss = TimeSeriesSplit(4)

    def fit(Zt, yt, wt, a):
        return sm.GLM(yt, Zt, family=sm.families.Binomial(), freq_weights=wt).fit_regularized(
            alpha=a, L1_wt=0.0, maxiter=200)
    melhor, a_best = np.inf, 1e-3
    for a in (1e-4, 1e-3, 1e-2, 3e-2, 1e-1):
        erros = []
        for tr, va in tss.split(Z):
            r = fit(Z[tr], y.iloc[tr].to_numpy(), ww[tr], a)
            p = 1 / (1 + np.exp(-Z[va] @ r.params))
            erros.append(np.average(np.abs(y.iloc[va] - p), weights=w.iloc[va]))
        if np.mean(erros) < melhor:
            melhor, a_best = np.mean(erros), a
    r = fit(Z, y.to_numpy(), ww, a_best)
    return lambda Xn: 1 / (1 + np.exp(-sm.add_constant(sc.transform(Xn), has_constant="add") @ r.params))


# =========================================================================== protocolos

def walk_forward(d: pd.DataFrame, fonte: str, sub: str) -> pd.DataFrame:
    datas = d.data.sort_values().unique()
    inicio = datas[0] + np.timedelta64(MIN_TREINO[fonte], "D")
    origens = pd.date_range(inicio, datas[-1], freq=f"{STEP}D")
    out = []
    for t0 in origens:
        fim_treino = t0 - pd.Timedelta(days=GAP + 1)          # último dia de treino = D−2
        tr = d[d.data <= fim_treino]
        te = d[(d.data >= t0) & (d.data < t0 + pd.Timedelta(days=HORIZONTE))]
        if len(te) == 0 or len(tr) < MIN_TREINO[fonte] * 0.8:
            continue
        assert te.data.min() - tr.data.max() >= pd.Timedelta(days=GAP + 1), "gap violado"
        cap_max = tr.cap_vre_mw.max()
        for nome in MODELOS:
            out.append(pd.DataFrame({"fonte": fonte, "sub": sub, "origem": t0, "data": te.data.values, "modelo": nome,
                                     "y": te.y_taxa_ene.values, "w": te.potencial_mwh.values,
                                     "yhat": ajustar(nome, tr, te, fonte),
                                     "dist_ood_mw": (te.cap_vre_mw - cap_max).clip(lower=0).values}))
    log.info("%s-%s walk-forward: %d origens (treino expansivo, step %d d, horizonte %d d, gap %d d)",
             fonte, sub, len(origens), STEP, HORIZONTE, GAP)
    return pd.concat(out, ignore_index=True)


def ood_estrutural(d: pd.DataFrame, fonte: str, sub: str, corte: str) -> pd.DataFrame:
    c = pd.Timestamp(corte)
    tr, te = d[d.data <= c], d[d.data > c + pd.Timedelta(days=GAP)]
    cap_max = tr.cap_vre_mw.max()
    out = [pd.DataFrame({"fonte": fonte, "sub": sub, "corte": corte, "data": te.data.values, "modelo": n,
                         "y": te.y_taxa_ene.values, "w": te.potencial_mwh.values, "yhat": ajustar(n, tr, te, fonte),
                         "dist_ood_mw": (te.cap_vre_mw - cap_max).clip(lower=0).values}) for n in MODELOS]
    log.info("%s-%s OOD corte %s: treino %d d, teste %d d congelado; %.0f%% dos dias de teste fora do suporte "
             "(cap VRE até +%.0f MW acima do máx. do treino)", fonte, sub, corte, len(tr), len(te),
             100 * (te.cap_vre_mw > cap_max).mean(), (te.cap_vre_mw - cap_max).max())
    return pd.concat(out, ignore_index=True)


# =========================================================================== estatística

def resumo(p: pd.DataFrame, chaves: list[str]) -> pd.DataFrame:
    def f(g):
        e_r, e_p = (g.y * g.w).sum(), (g.yhat * g.w).sum()
        return pd.Series({"mae_pond": np.average(np.abs(g.y - g.yhat), weights=g.w),
                          "vies_energia_pct": 100 * (e_p / e_r - 1), "n_dias": len(g)})
    return p.groupby(chaves + ["modelo"]).apply(f, include_groups=False).reset_index()


def hac_media(x: np.ndarray, lags: int) -> tuple[float, float]:
    n, m = len(x), x.mean()
    c = x - m
    g = [np.dot(c[k:], c[:n - k]) / n for k in range(lags + 1)]
    v = g[0] + 2 * sum((1 - k / (lags + 1)) * g[k] for k in range(1, lags + 1))
    t = m / np.sqrt(v / n)
    return t, 2 * (1 - stats.norm.cdf(abs(t)))


def diebold_mariano(p: pd.DataFrame, chaves: list[str], ref: str, lags: int) -> pd.DataFrame:
    p = p.assign(perda=np.abs(p.y - p.yhat) * p.w / p.w.mean())
    out = []
    for k, g in p.groupby(chaves):
        L = g.pivot_table(index="data", columns="modelo", values="perda")
        for c in L.columns:
            if c == ref:
                continue
            dd = (L[c] - L[ref]).dropna().to_numpy()
            t, pv = hac_media(dd, lags)
            out.append({**dict(zip(chaves, k if isinstance(k, tuple) else (k,))), "modelo": c, "referencia": ref,
                        "dif_perda": dd.mean(), "dm_stat": t, "p_valor": pv,
                        "leitura": "PIOR" if (t > 1.96) else ("MELHOR" if t < -1.96 else "indistinguível")})
    return pd.DataFrame(out)


def vies_vs_distancia_ood(p: pd.DataFrame, chaves: list[str], lags: int) -> pd.DataFrame:
    """Regressão do erro ASSINADO ponderado (ŷ−y)·w/w̄ em dist_ood (GW), com EP HAC. Inclinação
    negativa significativa = viés que cresce à medida que se sai do suporte (falha de extrapolação)."""
    out = []
    for k, g in p.groupby(chaves + ["modelo"]):
        g = g.sort_values("data")
        e = (g.yhat - g.y) * g.w / g.w.mean()
        X = sm.add_constant(g.dist_ood_mw / 1e3)
        r = sm.OLS(e.values, X.values).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
        out.append({**dict(zip(chaves + ["modelo"], k)), "inclinacao_por_GW": r.params[1], "t_hac": r.tvalues[1],
                    "p_valor": r.pvalues[1], "frac_dias_ood": (g.dist_ood_mw > 0).mean(),
                    "dist_ood_max_gw": g.dist_ood_mw.max() / 1e3})
    return pd.DataFrame(out)


def estabilidade_coeficientes(d: pd.DataFrame, reps: int = 300, bloco: int = 30) -> pd.DataFrame:
    """Auditoria do item 3: os pesos relativos do bloco estrutural são identificáveis? Bootstrap de
    blocos móveis (30 d): % de inversão de sinal dos coeficientes padronizados — OLS × Ridge."""
    rng = np.random.default_rng(42)
    X = StandardScaler().fit_transform(d[ESTRUTURAIS])
    y = d.y_taxa_ene.to_numpy()
    n, nb = len(y), int(np.ceil(len(y) / bloco))
    coefs = {"OLS": [], "Ridge": []}
    _, a_best, _ = ridge_cv(d[ESTRUTURAIS], d.y_taxa_ene, d.w_exposicao.clip(lower=1e-9))
    for _ in range(reps):
        idx = np.concatenate([np.arange(s, min(s + bloco, n)) for s in rng.integers(0, n - bloco, nb)])[:n]
        coefs["OLS"].append(np.linalg.lstsq(np.c_[np.ones(n), X[idx]], y[idx], rcond=None)[0][1:])
        coefs["Ridge"].append(Ridge(alpha=a_best).fit(X[idx], y[idx]).coef_)
    linhas = []
    for met, c in coefs.items():
        c = np.array(c)
        for j, nome in enumerate(ESTRUTURAIS):
            linhas.append({"metodo": met, "feature": nome, "coef_mediano": np.median(c[:, j]),
                           "ic90_inf": np.quantile(c[:, j], .05), "ic90_sup": np.quantile(c[:, j], .95),
                           "pct_sinal_invertido": 100 * np.mean(np.sign(c[:, j]) != np.sign(np.median(c[:, j])))})
    return pd.DataFrame(linhas).assign(alpha_ridge=a_best)


# =========================================================================== main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--series", default="EOL-NE,UFV-NE,EOL-N,EOL-S,UFV-SE")
    ap.add_argument("--modelos", default="todos", help="lista separada por ';' (prefixos, ex.: 'P0;M1;M3b')")
    ap.add_argument("--sufixo", default="")
    args = ap.parse_args()
    series = [tuple(s.split("-")) for s in args.series.split(",")]
    global MODELOS
    if args.modelos != "todos":
        pref = args.modelos.split(";")
        MODELOS = [m for m in MODELOS if any(m.startswith(p + " ") for p in pref)]
    log.info("modelos: %s", MODELOS)
    wf, ood = [], []
    for fonte, sub in series:
        d = carregar(fonte, sub)
        log.info("%s-%s: %d dias aptos (%s a %s)", fonte, sub, len(d), d.data.min().date(), d.data.max().date())
        wf.append(walk_forward(d, fonte, sub))
        for c in CORTES_OOD[fonte]:
            if d.data.min() < pd.Timestamp(c) - pd.Timedelta(days=MIN_TREINO[fonte]):
                ood.append(ood_estrutural(d, fonte, sub, c))
        if sub == "NE":
            est = estabilidade_coeficientes(d)
            est.assign(fonte=fonte).to_csv(EDA / f"estabilidade_coef_estrutural_{fonte}.csv", index=False)
            log.info("%s-NE estabilidade (bootstrap blocos 30 d): %% sinal invertido OLS=%s | Ridge=%s", fonte,
                     est[est.metodo == "OLS"].set_index("feature").pct_sinal_invertido.round(0).to_dict(),
                     est[est.metodo == "Ridge"].set_index("feature").pct_sinal_invertido.round(0).to_dict())
    wf, ood = pd.concat(wf, ignore_index=True), pd.concat(ood, ignore_index=True)
    sx = args.sufixo
    wf.to_parquet(EDA / f"wf_previsoes{sx}.parquet", index=False)
    ood.to_parquet(EDA / f"ood_previsoes{sx}.parquet", index=False)

    r_wf = resumo(wf, ["fonte", "sub"])
    r_wf_ood = resumo(wf[wf.dist_ood_mw > 0], ["fonte", "sub"]).rename(columns=lambda c: c + "_so_dias_ood" if c in ("mae_pond", "vies_energia_pct", "n_dias") else c)
    r_ood = resumo(ood, ["fonte", "sub", "corte"])
    dm_wf = pd.concat([diebold_mariano(wf, ["fonte", "sub"], ref, 7) for ref in ("M1 LightGBM puro", "P0 persistência")])
    dm_ood = pd.concat([diebold_mariano(ood, ["fonte", "sub", "corte"], ref, 14) for ref in ("M1 LightGBM puro", "P0 persistência")])
    sl_ood = vies_vs_distancia_ood(ood, ["fonte", "sub", "corte"], 14)
    for nome, t in [("wf_resumo", r_wf.merge(r_wf_ood, on=["fonte", "sub", "modelo"], how="left")), ("wf_diebold_mariano", dm_wf),
                    ("ood_resumo", r_ood), ("ood_diebold_mariano", dm_ood), ("ood_vies_vs_distancia", sl_ood)]:
        t.to_csv(EDA / f"{nome}{sx}.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("WALK-FORWARD (gap %d d):\n%s", GAP, r_wf.merge(r_wf_ood, on=["fonte", "sub", "modelo"], how="left").round(4).to_string(index=False))
    log.info("OOD ESTRUTURAL (modelo congelado):\n%s", r_ood.round(4).to_string(index=False))
    log.info("DM walk-forward:\n%s", dm_wf.round(3).to_string(index=False))
    log.info("DM OOD:\n%s", dm_ood.round(3).to_string(index=False))
    log.info("viés × distância OOD:\n%s", sl_ood.round(4).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
