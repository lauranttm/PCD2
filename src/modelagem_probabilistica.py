"""Modelagem PROBABILÍSTICA e condicionada a CENÁRIOS (sabatina do Advogado do Diabo, 25/09/2026).

CRITÉRIOS PRÉ-REGISTRADOS (definidos ANTES de rodar; não alterar depois de ver resultados):
  C1  OOD congelado: cobertura do intervalo de 90% da taxa diária ∈ [85%, 95%] em ≥ 6 dos 8 testes
  C2  OOD congelado: energia ENE MENSAL real dentro da banda de 90% em ≥ 80% dos meses (todos os testes)
  C3  OOD congelado: Winkler(90%) melhor que o intervalo CLIMATOLÓGICO ingênuo em ≥ 6 dos 8 testes
  C4  Walk-forward NE (ex-ante estrito + ACI): cobertura de longo prazo = 90% ± 2 p.p.
  C5  Cenário PDE/PAR (versão vigente no corte, jun/2025): C1–C3 avaliados com estrutura PROJETADA
Modos no OOD:
  oraculo       estrutura REALIZADA + clima REALIZADO (limite superior, não é previsão)
  planejamento  estrutura REALIZADA + clima por ANÁLOGOS (mesmo dia do ano em anos anteriores ao corte)
  cenario_pde   estrutura PROJETADA (PDE 2034 + PAR/PEL 2024, ambos publicados antes de jun/2025) + análogos
Modelo: quantis τ ∈ {.05,.10,.25,.50,.75,.90,.95} por LightGBM (objetivo quantil) com init_score = estágio
linear (Ridge, grade de α ESTENDIDA até 1e7 — a grade antiga parava em 1e3, solução de canto) e
Conformalized Quantile Regression (CQR, Romano et al. 2019) com calibração nos últimos 120 dias do treino.
No walk-forward: CQR + Adaptive Conformal Inference (ACI, Gibbs & Candès 2021), γ = 0,005, com atraso de
2 dias na realimentação (gap).
Baseline: CLIMATOLÓGICO — quantis empíricos da taxa nos 365 dias finais do treino.
"""
from __future__ import annotations

import sys
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler

from alvo_features import CALENDARIO, CURTO_EOL, CURTO_UFV, ESTRUTURAIS
from comum import CLEAN, EDA, RAW, setup_logging
from modelagem_walkforward import CORTES_OOD, GAP, HORIZONTE, MIN_TREINO, STEP, carregar

warnings.filterwarnings("ignore")
log = setup_logging("modelagem_probabilistica")
TAUS = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
ALPHAS_EST = np.logspace(-3, 7, 21)
EAR_D2 = {"ear_pct_lag1": "ear_pct_lag2", "ear_se_pct_lag1": "ear_se_pct_lag2"}  # só no walk-forward ex-ante
N_CAL = 120
LGBQ = dict(objective="quantile", learning_rate=0.05, num_leaves=15, min_data_in_leaf=20, feature_fraction=0.9,
            bagging_fraction=0.9, bagging_freq=1, lambda_l2=1.0, verbose=-1, seed=42, num_threads=4)
N_ROUNDS = 300
SERIES = [("EOL", "NE"), ("EOL", "N"), ("EOL", "S"), ("UFV", "NE"), ("UFV", "SE")]
CRIT = {"C1_faixa": (0.85, 0.95), "C1_min_testes": 6, "C2_min_frac_meses": 0.80, "C3_min_testes": 6, "C4_tol": 0.02}


# =========================================================================== dados

def dados(fonte: str, sub: str) -> pd.DataFrame:
    d = carregar(fonte, sub)
    m = pd.read_parquet(CLEAN / "macro_diario.parquet")
    m["id_subsistema"] = m.id_subsistema.astype(str)
    d = d.merge(m[["id_subsistema", "data", "teto_export_mw_lag2", "carga_prog_mwh"]], how="left", on=["id_subsistema", "data"])
    d["teto_export_mw_lag2"] = d.teto_export_mw_lag2.ffill()
    d = d.sort_values("data").reset_index(drop=True)
    return d


def cols(fonte: str) -> tuple[list[str], list[str], list[str]]:
    curto = CURTO_EOL if fonte == "EOL" else CURTO_UFV
    s1 = ESTRUTURAIS + ["teto_export_mw_lag2"]
    return s1, s1 + curto + CALENDARIO, curto


# =========================================================================== estágio linear (grade estendida)

class RidgePadronizada:
    """Ridge sobre X padronizado. Classe (não lambda) para o modelo poder ser serializado na produção."""

    def __init__(self, sc: StandardScaler, m: Ridge):
        self.sc, self.m = sc, m

    def __call__(self, Xn: pd.DataFrame) -> np.ndarray:
        return self.m.predict(self.sc.transform(Xn))


def ridge_ext(X: pd.DataFrame, y: pd.Series, w: pd.Series, alpha_fixo: float | None = None):
    sc = StandardScaler().fit(X)
    Z = sc.transform(X)
    if alpha_fixo is not None:
        m = Ridge(alpha=alpha_fixo).fit(Z, y, sample_weight=w)
        return RidgePadronizada(sc, m), alpha_fixo
    tss, melhor, a_best = TimeSeriesSplit(4), np.inf, ALPHAS_EST[-1]
    for a in ALPHAS_EST:
        e = [np.average(np.abs(y.iloc[v] - Ridge(alpha=a).fit(Z[t], y.iloc[t], sample_weight=w.iloc[t]).predict(Z[v])),
                        weights=w.iloc[v]) for t, v in tss.split(Z)]
        if np.mean(e) < melhor:
            melhor, a_best = np.mean(e), a
    m = Ridge(alpha=a_best).fit(Z, y, sample_weight=w)
    return RidgePadronizada(sc, m), a_best


# =========================================================================== quantis + CQR

def ajustar_quantis(tr: pd.DataFrame, s1: list[str], s2: list[str], alpha_fixo: float | None = None):
    """Estágio 1 (Ridge) como offset; um LightGBM quantílico por τ. Retorna função de previsão."""
    y, w = tr.y_taxa_ene, tr.w_exposicao.clip(lower=1e-9)
    f1, a = ridge_ext(tr[s1], y, w, alpha_fixo)
    b = f1(tr[s1])
    mods = {t: lgb.train(dict(LGBQ, alpha=t), lgb.Dataset(tr[s2], y, weight=w, init_score=b), N_ROUNDS) for t in TAUS}
    return PrevisorQuantis(f1, mods, list(s1), list(s2)), a


class PrevisorQuantis:
    """Estágio 1 + LightGBM quantílico. Classe (não closure) para o modelo poder ser serializado."""

    def __init__(self, f1: RidgePadronizada, mods: dict, s1: list[str], s2: list[str]):
        self.f1, self.mods, self.s1, self.s2 = f1, mods, s1, s2

    def __call__(self, X: pd.DataFrame) -> np.ndarray:
        off = self.f1(X[self.s1])
        Q = np.column_stack([self.mods[t].predict(X[self.s2], raw_score=True) + off for t in TAUS])
        return np.clip(np.sort(Q, axis=1), 0, 1)  # sort: remove cruzamento de quantis


def cqr(tr: pd.DataFrame, s1, s2, ajuste=None):
    """Split-CQR: ajusta em treino-próprio, calibra nos últimos N_CAL dias; devolve prever e escores."""
    prop, cal = tr.iloc[:-N_CAL], tr.iloc[-N_CAL:]
    prever, a = (ajuste or ajustar_quantis)(prop, s1, s2)
    Qc = prever(cal)
    esc = {}
    for lo, hi in ((0.05, 0.95), (0.10, 0.90)):
        il, ih = TAUS.index(lo), TAUS.index(hi)
        esc[(lo, hi)] = np.maximum(Qc[:, il] - cal.y_taxa_ene.values, cal.y_taxa_ene.values - Qc[:, ih])
    return prever, esc, a


def intervalo(Q: np.ndarray, esc: dict, lo: float, hi: float, alpha: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    e = esc[(lo, hi)]
    a = (lo + (1 - hi)) if alpha is None else alpha
    n = len(e)
    nivel = min(1.0, max(0.0, np.ceil((1 - a) * (n + 1)) / n))
    qhat = np.quantile(e, nivel)
    il, ih = TAUS.index(lo), TAUS.index(hi)
    return np.clip(Q[:, il] - qhat, 0, 1), np.clip(Q[:, ih] + qhat, 0, 1)


def climatologico(tr: pd.DataFrame, n: int) -> np.ndarray:
    u = tr.tail(365).y_taxa_ene.values
    return np.tile(np.quantile(u, TAUS), (n, 1))


# =========================================================================== cenários

def analogos(d: pd.DataFrame, te: pd.DataFrame, corte: pd.Timestamp, curto: list[str], k_max: int = 3) -> list[pd.DataFrame]:
    """Membros de clima: para cada dia de teste, o MESMO dia do ano em anos anteriores (só datas ≤ corte)."""
    idx = d.set_index("data")
    membros = []
    for k in range(1, k_max + 4):
        alvo = te.data - pd.DateOffset(years=k)
        ok = (alvo <= corte) & alvo.isin(idx.index)
        if ok.mean() < 0.95:
            continue
        m = te.copy()
        m.loc[ok.values, curto] = idx.loc[alvo[ok], curto].values
        membros.append(m)
        if len(membros) == k_max:
            break
    if not membros:  # série curta (UFV): usa ano anterior quando possível, senão o dia equivalente mais recente
        m = te.copy()
        for i, t in enumerate(te.data):
            c = [t - pd.DateOffset(years=k) for k in range(1, 4)]
            c = [x for x in c if x <= corte and x in idx.index]
            if c:
                m.iloc[i, [m.columns.get_loc(x) for x in curto]] = idx.loc[c[0], curto].values
        membros.append(m)
    return membros


def cenario_pde(te: pd.DataFrame, tr: pd.DataFrame, corte: pd.Timestamp) -> pd.DataFrame:
    """Estrutura PROJETADA com as versões vigentes no corte: PDE 2034 (abr/2025) e PAR/PEL 2024 (jan/2025).
    O PDE é usado como TAXA DE CRESCIMENTO sobre o nível observado no corte (nível absoluto do PDE diverge
    do cadastro: MMGD 2025 PDE 35,0 GW × ANEEL 49,2 GW)."""
    pde = pd.read_parquet(RAW / "estrutural/pde2034_capacidade.parquet")
    par = pd.read_parquet(RAW / "estrutural/parpel_fnese.parquet")
    assert pd.Timestamp("2025-04-25") <= corte, "PDE 2034 posterior ao corte: vazamento de versão"
    par = par[pd.to_datetime(par.publicado_em) <= corte]
    serie = lambda fonte, seg: pde[(pde.fonte == fonte) & (pde.segmento == seg)].set_index("ano").capacidade_gw
    def crescimento(s: pd.Series, datas: pd.Series) -> np.ndarray:
        # capacidade de fim de ano, interpolada linearmente no dia
        pts = pd.Series(s.values, index=pd.to_datetime([f"{a}-12-31" for a in s.index]))
        f = lambda t: np.interp(pd.Timestamp(t).value, pts.index.astype("int64"), pts.values)
        return np.array([f(t) for t in datas]) / f(corte)
    x = te.copy()
    last = tr.iloc[-1]
    x["cap_eol_mw"] = last.cap_eol_mw * crescimento(serie("EÓLICA", "Centralizado"), te.data)
    x["cap_ufv_mw"] = last.cap_ufv_mw * crescimento(serie("SOLAR CENTRALIZADA", "Centralizado"), te.data)
    x["gd_ufv_cap_mw"] = last.gd_ufv_cap_mw * crescimento(serie("RENOVÁVEIS (APE + GD)", "MMGD"), te.data)
    fn = par.assign(t=pd.to_datetime(par.data_ref)).sort_values("t")
    fnf = lambda t: np.interp(pd.Timestamp(t).value, fn.t.astype("int64"), fn.fnese_mw)
    r = np.array([fnf(t) for t in te.data]) / fnf(corte)
    x["interlig_total_mva"] = last.interlig_total_mva * r
    x["teto_export_mw_lag2"] = last.teto_export_mw_lag2 * r
    g = tr.carga_ref_365_mwh.iloc[-1] / tr.carga_ref_365_mwh.iloc[-366] - 1  # crescimento observado no último ano
    x["carga_ref_365_mwh"] = last.carga_ref_365_mwh * (1 + g) ** ((te.data - corte).dt.days / 365)
    return x


# =========================================================================== métricas probabilísticas

def mistura(Qs: list[np.ndarray], n_amostras: int = 400, seed: int = 0) -> np.ndarray:
    """Quantis da MISTURA dos membros de clima (amostragem da função quantil linear por partes)."""
    rng = np.random.default_rng(seed)
    u = rng.uniform(0.05, 0.95, n_amostras)
    amostras = np.concatenate([np.array([np.interp(u, TAUS, q) for q in Q]) for Q in Qs], axis=1)
    return np.quantile(amostras, TAUS, axis=1).T


def winkler(y, lo, hi, alpha):
    return (hi - lo) + (2 / alpha) * np.where(y < lo, lo - y, 0) + (2 / alpha) * np.where(y > hi, y - hi, 0)


def pinball(y, Q):
    return np.mean([np.mean(np.maximum(t * (y - Q[:, i]), (t - 1) * (y - Q[:, i]))) for i, t in enumerate(TAUS)])


def avaliar(y, w, Q, esc, datas, potencial, rotulo) -> tuple[dict, pd.DataFrame]:
    out = {"modo": rotulo}
    for lo, hi in ((0.05, 0.95), (0.10, 0.90)):
        L, U = intervalo(Q, esc, lo, hi) if esc else (Q[:, TAUS.index(lo)], Q[:, TAUS.index(hi)])
        nom = int(round((hi - lo) * 100))
        out[f"cobertura_{nom}"] = float(np.mean((y >= L) & (y <= U)))
        out[f"largura_media_{nom}"] = float(np.mean(U - L))
        out[f"winkler_{nom}"] = float(np.average(winkler(y, L, U, lo + 1 - hi), weights=w))
        if nom == 90:
            L90, U90 = L, U
    out["pinball"] = pinball(y, Q)
    out["cobertura_90_dias_zero"] = float(np.mean((L90 <= 1e-9)[y == 0])) if (y == 0).any() else np.nan
    # C2: energia mensal — bandas por reamostragem comonotônica por semana (dependência intra-semana)
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"data": datas, "y": y, "pot": potencial, "semana": pd.to_datetime(datas).to_period("W")})
    sims = []
    semanas = df.semana.unique()
    for _ in range(300):
        us = dict(zip(semanas, rng.uniform(0.05, 0.95, len(semanas))))
        u = df.semana.map(us).to_numpy()
        sims.append(np.array([np.interp(u[i], TAUS, Q[i]) for i in range(len(df))]) * df.pot.values)
    S = pd.DataFrame(np.array(sims).T, index=df.data)
    mes = pd.to_datetime(df.data).dt.to_period("M").values
    Em = S.groupby(mes).sum()
    real = (df.y * df.pot).groupby(mes).sum()
    lo_m, hi_m = Em.quantile(0.05, axis=1), Em.quantile(0.95, axis=1)
    dentro = (real >= lo_m) & (real <= hi_m)
    mens = pd.DataFrame({"real_gwh": real / 1e3, "p05_gwh": lo_m / 1e3, "p50_gwh": Em.median(axis=1) / 1e3, "p95_gwh": hi_m / 1e3, "dentro": dentro})
    out["frac_meses_energia_dentro_90"] = float(dentro.mean())
    return out, mens


# =========================================================================== protocolos

def ood(d, fonte, sub, corte) -> tuple[list[dict], list[pd.DataFrame]]:
    c = pd.Timestamp(corte)
    tr, te = d[d.data <= c], d[d.data > c + pd.Timedelta(days=GAP)].reset_index(drop=True)
    s1, s2, curto = cols(fonte)
    prever, esc, a = cqr(tr, s1, s2)
    y, w, pot = te.y_taxa_ene.values, te.potencial_mwh.values, te.potencial_mwh.values
    res, mensais = [], []
    base = {"fonte": fonte, "sub": sub, "corte": corte, "alpha_ridge": a, "n_teste": len(te),
            "frac_fora_suporte": float((te.cap_vre_mw > tr.cap_vre_mw.max()).mean())}
    modos = {"oraculo": [te], "planejamento": analogos(d, te, c, curto)}
    if c >= pd.Timestamp("2025-04-25"):
        modos["cenario_pde"] = [cenario_pde(m, tr, c) for m in analogos(d, te, c, curto)]
    for modo, membros in modos.items():
        Q = mistura([prever(m) for m in membros]) if len(membros) > 1 else prever(membros[0])
        r, mm = avaliar(y, w, Q, esc, te.data.values, pot, modo)
        res.append({**base, **r, "n_membros_clima": len(membros)})
        mensais.append(mm.assign(fonte=fonte, sub=sub, corte=corte, modo=modo))
    Qc = climatologico(tr, len(te))
    r, mm = avaliar(y, w, Qc, None, te.data.values, pot, "climatologico")
    res.append({**base, **r, "n_membros_clima": 0})
    mensais.append(mm.assign(fonte=fonte, sub=sub, corte=corte, modo="climatologico"))
    log.info("%s-%s OOD %s | α=%.0e | cobertura 90%%: %s", fonte, sub, corte, a,
             {x["modo"]: round(x["cobertura_90"], 3) for x in res})
    return res, mensais


def preparar_exante(d: pd.DataFrame, fonte: str, extra: tuple[str, ...] = ()) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Conjunto de informação de D−1 (usado igual no walk-forward e na produção): clima e EAR de D−2 e anomalia
    da carga PROGRAMADA no lugar da observada. Remove linhas com feature-base ausente; as `extra` podem ser NaN."""
    d = d.copy()
    s1, s2, curto = cols(fonte)
    # EAR de D−1 ainda não está apurado na programação de D feita em D−1 → usa D−2 (correção da sabatina causal)
    s2 = [EAR_D2.get(c, c) for c in s2]
    for c in ("vento_ms", "irradiancia_wm2", "vento_ne_ms", "fc_mmgd"):
        if c in d:
            d[c] = d.set_index("data")[c].reindex(d.data - pd.Timedelta(days=2)).to_numpy()
    if "anom_carga_sem_mmgd_mwh" in d and "carga_prog_mwh" in d:
        # a anomalia observada é substituída pela anomalia da carga PROGRAMADA (conhecida em D−1)
        d["anom_carga_sem_mmgd_mwh"] = d.carga_prog_mwh / d.carga_prog_mwh.shift(7).rolling(28, min_periods=21).mean() - 1
    d = d.dropna(subset=s2).reset_index(drop=True)
    s2 = s2 + list(extra)  # features de hipótese: podem ter NaN (só no GBM); não entram no dropna
    return d, s1, s2


def walk_forward_aci(d, fonte, sub, gamma: float = 0.005, extra: tuple[str, ...] = (), tag: str = "", ajuste=None) -> dict:
    """Ex-ante estrito (clima e EAR de D−2, carga programada no lugar da anomalia observada) + CQR + ACI."""
    d, s1, s2 = preparar_exante(d, fonte, extra)
    alvo_alpha, alpha_t = 0.10, 0.10
    registros = []
    inicio = d.data.min() + pd.Timedelta(days=MIN_TREINO[fonte])
    for t0 in pd.date_range(inicio, d.data.max(), freq=f"{STEP}D"):
        tr = d[d.data <= t0 - pd.Timedelta(days=GAP + 1)]
        te = d[(d.data >= t0) & (d.data < t0 + pd.Timedelta(days=HORIZONTE))]
        if len(te) == 0 or len(tr) < N_CAL + 200:
            continue
        # ACI com atraso: realimenta com os dias de teste anteriores cujo resultado já é conhecido (≤ t0 − 2)
        conhecidos = [r for r in registros if r["data"] <= t0 - pd.Timedelta(days=GAP + 1) and not r["usado"]]
        for r in conhecidos:
            alpha_t = alpha_t + gamma * (alvo_alpha - (0 if r["dentro"] else 1))
            r["usado"] = True
        prever, esc, _ = cqr(tr, s1, s2, ajuste)
        Q = prever(te)
        L, U = intervalo(Q, esc, 0.05, 0.95, alpha=float(np.clip(alpha_t, 0.001, 0.999)))
        for i in range(len(te)):
            yv = te.y_taxa_ene.iloc[i]
            registros.append({"data": te.data.iloc[i], "y": yv, "lo": L[i], "hi": U[i], "q50": Q[i, TAUS.index(0.5)], "q05": Q[i, 0],
                              "p_corte": float(prever.p[i]) if hasattr(prever, "p") else np.nan,
                              "dentro": bool(L[i] <= yv <= U[i]), "alpha_t": alpha_t, "usado": False,
                              "w": te.potencial_mwh.iloc[i]})
    r = pd.DataFrame(registros)
    r.assign(fonte=fonte, sub=sub).drop(columns="usado").to_parquet(EDA / f"prob_wf_aci{'_' + tag if tag else ''}_{fonte}_{sub}.parquet", index=False)
    return {"fonte": fonte, "sub": sub, "n_dias": len(r), "cobertura_90_aci": r.dentro.mean(),
            "cobertura_90_ult_12m": r[r.data >= r.data.max() - pd.Timedelta(days=365)].dentro.mean(),
            "largura_media": (r.hi - r.lo).mean(), "winkler_90": np.average(winkler(r.y, r.lo, r.hi, 0.1), weights=r.w),
            "mae_q50": np.average(np.abs(r.y - r.q50), weights=r.w), "alpha_final": r.alpha_t.iloc[-1]}


# =========================================================================== iteração 2: conformal por horizonte

FAIXAS_H = [(0, 90), (90, 180), (180, 365), (365, 10_000)]


def faixa(h: np.ndarray) -> np.ndarray:
    return np.select([(h >= a) & (h < b) for a, b in FAIXAS_H], list(range(len(FAIXAS_H))), len(FAIXAS_H) - 1)


def cqr_retrospectivo(tr: pd.DataFrame, s1, s2, alpha_fixo=None, passo_meses: int = 3, min_treino: int = 365):
    """Calibração por HORIZONTE a partir de previsões CONGELADAS retrospectivas dentro do treino:
    para cada corte interno ci (a cada 3 meses, com ≥ 365 d de treino), ajusta o modelo em ≤ ci e mede os
    escores CQR nos dias (ci, fim do treino], indexados pelo horizonte h = dia − ci. Nenhum dado do teste é
    usado. Ao prever o teste, cada dia recebe o q̂ da faixa de horizonte correspondente (dias desde o corte).
    Faixas sem escore herdam a faixa mais longa disponível (registrado)."""
    fim = tr.data.max()
    cortes = pd.date_range(tr.data.min() + pd.Timedelta(days=min_treino), fim - pd.Timedelta(days=60), freq=f"{passo_meses}MS")
    esc = {(lo, hi): {k: [] for k in range(len(FAIXAS_H))} for lo, hi in ((0.05, 0.95), (0.10, 0.90))}
    for ci in cortes:
        a, b = tr[tr.data <= ci], tr[tr.data > ci]
        prever_i, _ = ajustar_quantis(a, s1, s2, alpha_fixo)
        Q = prever_i(b)
        h = faixa((b.data - ci).dt.days.values)
        yv = b.y_taxa_ene.values
        for (lo, hi), dd in esc.items():
            e = np.maximum(Q[:, TAUS.index(lo)] - yv, yv - Q[:, TAUS.index(hi)])
            for k in range(len(FAIXAS_H)):
                dd[k].extend(e[h == k].tolist())
    prever, a_sel = ajustar_quantis(tr, s1, s2, alpha_fixo)
    return prever, esc, a_sel, len(cortes)


def intervalo_h(Q, esc_h, lo, hi, h_dias):
    fx = faixa(h_dias)
    disp = [k for k in range(len(FAIXAS_H)) if len(esc_h[(lo, hi)][k]) >= 30]
    a = lo + (1 - hi)
    qhat = {}
    for k in range(len(FAIXAS_H)):
        kk = k if k in disp else max(disp)
        e = np.array(esc_h[(lo, hi)][kk])
        n = len(e)
        qhat[k] = np.quantile(e, min(1.0, np.ceil((1 - a) * (n + 1)) / n))
    q = np.array([qhat[k] for k in fx])
    return np.clip(Q[:, TAUS.index(lo)] - q, 0, 1), np.clip(Q[:, TAUS.index(hi)] + q, 0, 1)


def energia_mensal(y, pot, datas, L90, U90, Q):
    """Bandas de energia mensal: (a) 'comonotônica mensal' = soma dos limites diários (banda MAIS LARGA
    possível para aquele intervalo diário) e (b) reamostragem comonotônica por semana."""
    df = pd.DataFrame({"mes": pd.to_datetime(datas).to_period("M"), "real": y * pot, "lo": L90 * pot, "hi": U90 * pot})
    g = df.groupby("mes").sum()
    return float(((g.real >= g.lo) & (g.real <= g.hi)).mean())


def ood_it2(d, fonte, sub, corte, alpha_fixo) -> list[dict]:
    c = pd.Timestamp(corte)
    tr, te = d[d.data <= c], d[d.data > c + pd.Timedelta(days=GAP)].reset_index(drop=True)
    s1, s2, curto = cols(fonte)
    prever, esc_h, a, n_cortes = cqr_retrospectivo(tr, s1, s2, alpha_fixo)
    h = (te.data - c).dt.days.values
    y, w, pot = te.y_taxa_ene.values, te.potencial_mwh.values, te.potencial_mwh.values
    modos = {"oraculo": [te], "planejamento": analogos(d, te, c, curto)}
    if c >= pd.Timestamp("2025-04-25"):
        modos["cenario_pde"] = [cenario_pde(m, tr, c) for m in analogos(d, te, c, curto)]
    out = []
    for modo, membros in modos.items():
        Q = mistura([prever(m) for m in membros]) if len(membros) > 1 else prever(membros[0])
        L90, U90 = intervalo_h(Q, esc_h, 0.05, 0.95, h)
        L80, U80 = intervalo_h(Q, esc_h, 0.10, 0.90, h)
        _, mm = avaliar(y, w, Q, None, te.data.values, pot, modo)  # bandas mensais com reamostragem semanal
        out.append({"fonte": fonte, "sub": sub, "corte": corte, "modo": modo, "estagio1": "alpha_fixo_1e3" if alpha_fixo else "alpha_CV",
                    "alpha_ridge": a, "n_cortes_internos": n_cortes,
                    "cobertura_80": float(np.mean((y >= L80) & (y <= U80))), "cobertura_90": float(np.mean((y >= L90) & (y <= U90))),
                    "largura_media_90": float(np.mean(U90 - L90)), "winkler_90": float(np.average(winkler(y, L90, U90, 0.1), weights=w)),
                    "pinball": pinball(y, Q), "frac_meses_dentro_90_comonotonico": energia_mensal(y, pot, te.data.values, L90, U90, Q),
                    "cobertura_90_por_faixa_h": {k: round(float(np.mean(((y >= L90) & (y <= U90))[faixa(h) == k])), 3)
                                                 for k in range(len(FAIXAS_H)) if (faixa(h) == k).any()}})
    # baseline climatológico com o MESMO tratamento mensal comonotônico (comparação justa em C2/C3)
    Qc = climatologico(tr, len(te))
    Lc, Uc = Qc[:, TAUS.index(0.05)], Qc[:, TAUS.index(0.95)]
    out.append({"fonte": fonte, "sub": sub, "corte": corte, "modo": "climatologico", "estagio1": "—",
                "cobertura_90": float(np.mean((y >= Lc) & (y <= Uc))), "winkler_90": float(np.average(winkler(y, Lc, Uc, 0.1), weights=w)),
                "largura_media_90": float(np.mean(Uc - Lc)), "frac_meses_dentro_90_comonotonico": energia_mensal(y, pot, te.data.values, Lc, Uc, Qc)})
    log.info("IT2 %s-%s %s [%s]: cobertura 90%% %s", fonte, sub, corte, out[0]["estagio1"],
             {x["modo"]: round(x["cobertura_90"], 3) for x in out})
    return out


def main_it2() -> int:
    linhas = []
    for alpha_fixo in (None, 1e3):
        for fonte, sub in SERIES:
            d = dados(fonte, sub)
            for c in CORTES_OOD[fonte]:
                if d.data.min() < pd.Timestamp(c) - pd.Timedelta(days=MIN_TREINO[fonte]):
                    linhas += ood_it2(d, fonte, sub, c, alpha_fixo)
    R = pd.DataFrame(linhas)
    R.to_csv(EDA / "prob_ood_metricas_it2.csv", index=False)
    ver = []
    for est in ("alpha_CV", "alpha_fixo_1e3"):
        for modo in ("oraculo", "planejamento", "cenario_pde"):
            x = R[(R.estagio1 == est) & (R.modo == modo)].set_index(["fonte", "sub", "corte"])
            if x.empty:
                continue
            cl = R[(R.modo == "climatologico")].drop_duplicates(["fonte", "sub", "corte"]).set_index(["fonte", "sub", "corte"])
            n = len(x)
            c1 = int(x.cobertura_90.between(*CRIT["C1_faixa"]).sum())
            c3 = int((x.winkler_90 < cl.winkler_90.reindex(x.index)).sum())
            ver.append({"estagio1": est, "modo": modo, "n_testes": n, "C1_ok": c1, "C1_passa": c1 >= (CRIT["C1_min_testes"] if n == 8 else n),
                        "C2_frac_meses_comonotonico": x.frac_meses_dentro_90_comonotonico.mean(),
                        "C2_passa": x.frac_meses_dentro_90_comonotonico.mean() >= CRIT["C2_min_frac_meses"],
                        "C3_ok": c3, "C3_passa": c3 >= (CRIT["C3_min_testes"] if n == 8 else n),
                        "cobertura_90_media": x.cobertura_90.mean(), "winkler_90_medio": x.winkler_90.mean(),
                        "winkler_climatologico_medio": cl.winkler_90.reindex(x.index).mean()})
    V = pd.DataFrame(ver)
    V.to_csv(EDA / "prob_veredito_criterios_it2.csv", index=False)
    pd.set_option("display.width", 260); pd.set_option("display.max_colwidth", 60)
    log.info("IT2 métricas:\n%s", R.drop(columns=["cobertura_90_por_faixa_h"]).round(4).to_string(index=False))
    log.info("IT2 cobertura 90%% por faixa de horizonte (0:<3m, 1:3–6m, 2:6–12m, 3:>12m):\n%s",
             R[R.modo != "climatologico"][["fonte", "sub", "corte", "modo", "estagio1", "cobertura_90_por_faixa_h"]].to_string(index=False))
    log.info("IT2 VEREDITO (mesmos critérios pré-registrados):\n%s", V.round(3).to_string(index=False))
    return 0


# =========================================================================== main

def main() -> int:
    res, mens, wf = [], [], []
    for fonte, sub in SERIES:
        d = dados(fonte, sub)
        for c in CORTES_OOD[fonte]:
            if d.data.min() < pd.Timestamp(c) - pd.Timedelta(days=MIN_TREINO[fonte]):
                r, m = ood(d, fonte, sub, c)
                res += r; mens += m
        if sub == "NE":
            wf.append(walk_forward_aci(d, fonte, sub))
            log.info("WF-ACI %s-NE: %s", fonte, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in wf[-1].items()})
    R = pd.DataFrame(res)
    R.to_csv(EDA / "prob_ood_metricas.csv", index=False)
    pd.concat(mens).to_csv(EDA / "prob_ood_energia_mensal.csv")
    W = pd.DataFrame(wf)
    W.to_csv(EDA / "prob_wf_aci.csv", index=False)

    # ---- critérios pré-registrados ---------------------------------------------------------------------
    veredito = []
    for modo in ("oraculo", "planejamento", "cenario_pde"):
        x = R[R.modo == modo]
        if x.empty:
            continue
        clim = R[R.modo == "climatologico"].set_index(["fonte", "sub", "corte"]).winkler_90
        xm = x.set_index(["fonte", "sub", "corte"])
        c1 = int(x.cobertura_90.between(*CRIT["C1_faixa"]).sum())
        mm = pd.concat(mens)
        mm = mm[mm.modo == modo]
        c2 = float(mm.dentro.mean())
        c3 = int((xm.winkler_90 < clim.reindex(xm.index)).sum())
        n = len(x)
        veredito.append({"modo": modo, "n_testes": n,
                         "C1_testes_cobertura_ok": c1, "C1_passa": c1 >= min(CRIT["C1_min_testes"], n) if n == 8 else c1 == n,
                         "C2_frac_meses_dentro": c2, "C2_passa": c2 >= CRIT["C2_min_frac_meses"],
                         "C3_testes_winkler_melhor": c3, "C3_passa": c3 >= min(CRIT["C3_min_testes"], n) if n == 8 else c3 == n})
    for _, w in W.iterrows():
        veredito.append({"modo": f"WF-ACI {w.fonte}-NE", "C4_cobertura": w.cobertura_90_aci,
                         "C4_passa": abs(w.cobertura_90_aci - 0.90) <= CRIT["C4_tol"]})
    V = pd.DataFrame(veredito)
    V.to_csv(EDA / "prob_veredito_criterios.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("MÉTRICAS OOD:\n%s", R[["fonte", "sub", "corte", "modo", "cobertura_80", "cobertura_90", "largura_media_90", "winkler_90",
                                      "pinball", "frac_meses_energia_dentro_90", "cobertura_90_dias_zero"]].round(4).to_string(index=False))
    log.info("VEREDITO (critérios pré-registrados):\n%s", V.round(3).to_string(index=False))
    return 0


def main_wf() -> int:
    """Só o walk-forward operacional (C4) — baseline ex-ante, sem refazer o OOD."""
    W = pd.DataFrame([walk_forward_aci(dados(fonte, "NE"), fonte, "NE") for fonte in ("EOL", "UFV")])
    W.to_csv(EDA / "prob_wf_aci.csv", index=False)
    W["C4_passa"] = (W.cobertura_90_aci - 0.90).abs() <= CRIT["C4_tol"]
    log.info("WF-ACI (ex-ante estrito, EAR D−2):\n%s", W.round(4).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main_it2() if "--it2" in sys.argv else main_wf() if "--wf" in sys.argv else main())
