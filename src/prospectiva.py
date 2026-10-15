"""Janela prospectiva (16/10/2026 → 15/04/2027): definição CONGELADA de M0, P1–P4 e do adversário, e a avaliação.

Pré-registro: insights/Registro de testes.md, seções 9, 13, 14, 15 e 16. Este arquivo é o pré-registro em código:
o que for avaliado em abril/2027 é exatamente o que está aqui (sha256 registrado no congelamento).

Braços (todos com o protocolo do v2.0: preparar_exante, origem semanal, gap 1 d, CQR + ACI γ = 0,005):
  M0   v2.0 oficial (H0 + feature da H1)
  P1   M0 + taxa_ons_v2 (p1_taxa_ons.py)
  P2   M0 com a feature da H1 SUBSTITUÍDA pela folga sobre o mínimo hidráulico (f1_folga_hidro.py)
  P3   modelo AGRUPADO: um só modelo treinado com EOL NE e UFV NE empilhadas (+ indicador de fonte), mesmas
       features de M0 (união dos blocos de clima; o que não se aplica a uma fonte fica NaN); calibração CQR e ACI
       SEPARADAS por fonte (últimos 120 dias de cada fonte)
  P4   M0 com o estágio 1 trocado: regressão linear ponderada (MQ) numa única variável física, a feature da H1;
       sem feature (NaN), o estágio 1 vale a média ponderada do treino; LightGBM nos resíduos
  ADV  adversário: ONS escalado = taxa_ons_v2(D) × Σy/Σtaxa_ons_v2 em todos os dias ≤ D−2 (mín. 30 dias),
       faixa conformal pelos quantis dos resíduos dos últimos 120 dias ≤ D−2, com ACI diário

Critérios (por série, EOL NE e UFV NE; Holm sobre P1–P4, m = 4):
  K  contra M0: K1 MAE da mediana menor (DM HAC 7, p de Holm < 0,05); K2 Winkler sem piora (t ≤ 1,96);
     K3 cobertura de 90% ∈ [88%, 92%]
  V  contra ADV: MAE menor (p de Holm < 0,05) OU MAE empatado com Winkler menor (p de Holm < 0,05) e cobertura OK

Dados: a avaliação roda num estado NOVO (PCD2_RAW / PCD2_CLEAN, ETL completa na data da avaliação). Antes de montar
as features, `--safra` troca os arquivos de previsão × programado e do PDO pela versão do arquivador coletada até
23h30 de D−1 (arquivo_ons/); dias sem versão arquivada a tempo ficam marcados e entram numa sensibilidade.

Uso:
  .venv/bin/python src/prospectiva.py --integridade   # roda P3 e P4 numa origem do passado: só formas, sem métricas
  .venv/bin/python src/prospectiva.py --safra         # aplica a safra do arquivador ao RAW do estado de avaliação
  .venv/bin/python src/prospectiva.py --controle      # a partir de 2027-01-14: só a cobertura dos braços
  .venv/bin/python src/prospectiva.py --avaliar       # a partir de 2027-04-15: veredito único
"""
from __future__ import annotations

import csv
import shutil
import sys
from datetime import date
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from comum import CLEAN, EDA, RAW, setup_logging
from f1_folga_hidro import FEATURE_F1
from h1_carga_residual import FEATURE, dm
from modelagem_probabilistica import (LGBQ, N_CAL, N_ROUNDS, TAUS, PrevisorQuantis, ajustar_quantis, dados,
                                      intervalo, preparar_exante, walk_forward_aci, winkler)
from modelagem_walkforward import GAP, HORIZONTE
from p1_taxa_ons import FEATURE_P1

log = setup_logging("prospectiva")
ROOT = Path(__file__).resolve().parents[1]
INI = pd.Timestamp("2026-10-16")
FIM = pd.Timestamp("2027-04-15")
CONTROLE = pd.Timestamp("2027-01-14")
GAMMA, COB = 0.005, (0.88, 0.92)
FONTES = ("EOL", "UFV")


# =========================================================================== P4: estágio linear físico

class LinearFisico:
    """Estágio 1 da P4: a + b·x na feature da H1; x ausente → média ponderada do treino."""

    def __init__(self, a: float, b: float, media: float):
        self.a, self.b, self.media = a, b, media

    def __call__(self, X: pd.DataFrame) -> np.ndarray:
        x = X[FEATURE].to_numpy(dtype=float)
        return np.where(np.isnan(x), self.media, self.a + self.b * x)


def ajustar_p4(tr: pd.DataFrame, s1: list[str], s2: list[str], alpha_fixo: float | None = None):
    y, w = tr.y_taxa_ene.to_numpy(), tr.w_exposicao.clip(lower=1e-9).to_numpy()
    x = tr[FEATURE].to_numpy(dtype=float)
    ok = ~np.isnan(x)
    b, a = np.polyfit(x[ok], y[ok], 1, w=np.sqrt(w[ok])) if ok.sum() > 30 else (0.0, float(np.average(y, weights=w)))
    f1 = LinearFisico(float(a), float(b), float(np.average(y, weights=w)))
    off = f1(tr)
    mods = {t: lgb.train(dict(LGBQ, alpha=t), lgb.Dataset(tr[s2], y, weight=w, init_score=off), N_ROUNDS) for t in TAUS}
    return PrevisorQuantis(f1, mods, [FEATURE], list(s2)), None


# =========================================================================== P3: modelo agrupado

def walk_forward_p3(base: dict[str, pd.DataFrame], ate: pd.Timestamp | None = None) -> dict[str, pd.DataFrame]:
    prep, s2_todas = {}, []
    for f, d in base.items():
        dd, s1, s2 = preparar_exante(d, f, (FEATURE,))
        prep[f] = dd.assign(fonte=f, fonte_ufv=int(f == "UFV"))
        s2_todas += s2
    s2 = list(dict.fromkeys(s2_todas)) + ["fonte_ufv"]
    for f in prep:  # colunas de clima que não se aplicam à fonte ficam NaN (ramo padrão do LightGBM)
        for c in s2:
            if c not in prep[f]:
                prep[f][c] = np.nan
    pool = pd.concat(prep.values(), ignore_index=True).sort_values("data").reset_index(drop=True)
    alpha = {f: 0.10 for f in prep}
    regs: dict[str, list] = {f: [] for f in prep}
    fim = ate or pool.data.max()
    for t0 in pd.date_range(pool.data.min() + pd.Timedelta(days=365), fim, freq="7D"):
        tr = pool[pool.data <= t0 - pd.Timedelta(days=GAP + 1)]
        if tr.data.nunique() < N_CAL + 200:
            continue
        corte_cal = tr.data.max() - pd.Timedelta(days=N_CAL)
        prever, _ = ajustar_quantis(tr[tr.data <= corte_cal], s1, s2)
        for f, dd in prep.items():
            te = dd[(dd.data >= t0) & (dd.data < t0 + pd.Timedelta(days=HORIZONTE))]
            cal = tr[(tr.fonte == f) & (tr.data > corte_cal)]
            if len(te) == 0 or len(cal) < 30:
                continue
            for r in regs[f]:
                if r["data"] <= t0 - pd.Timedelta(days=GAP + 1) and not r["usado"]:
                    alpha[f] += GAMMA * (0.10 - (0 if r["dentro"] else 1))
                    r["usado"] = True
            Qc = prever(cal)
            esc = {(0.05, 0.95): np.maximum(Qc[:, 0] - cal.y_taxa_ene.values, cal.y_taxa_ene.values - Qc[:, -1])}
            Q = prever(te)
            L, U = intervalo(Q, esc, 0.05, 0.95, alpha=float(np.clip(alpha[f], 0.001, 0.999)))
            for i in range(len(te)):
                y = te.y_taxa_ene.iloc[i]
                regs[f].append({"data": te.data.iloc[i], "y": y, "lo": L[i], "hi": U[i], "q50": Q[i, TAUS.index(0.5)],
                                "dentro": bool(L[i] <= y <= U[i]), "usado": False, "w": te.potencial_mwh.iloc[i]})
    return {f: pd.DataFrame(r).drop(columns="usado") for f, r in regs.items() if r}


# =========================================================================== adversário

def adversario(d: pd.DataFrame) -> pd.DataFrame:
    d = d[["data", "y_taxa_ene", "potencial_mwh", FEATURE_P1]].dropna(subset=[FEATURE_P1]).sort_values("data").reset_index(drop=True)
    alpha, regs = 0.10, []
    for i, D in enumerate(d.data):
        hist = d[d.data <= D - pd.Timedelta(days=GAP + 1)]
        if len(hist) < 30 or hist[FEATURE_P1].sum() <= 0:
            continue
        for r in regs:
            if r["data"] <= D - pd.Timedelta(days=GAP + 1) and not r["usado"]:
                alpha += GAMMA * (0.10 - (0 if r["dentro"] else 1))
                r["usado"] = True
        esc = hist.y_taxa_ene.sum() / hist[FEATURE_P1].sum()
        rec = hist.tail(N_CAL)
        res = rec.y_taxa_ene - esc * rec[FEATURE_P1]
        a = float(np.clip(alpha, 0.001, 0.999))
        q50 = float(np.clip(esc * d[FEATURE_P1].iloc[i], 0, 1))
        lo, hi = (float(np.clip(q50 + np.quantile(res, q), 0, 1)) for q in (a / 2, 1 - a / 2))
        y = d.y_taxa_ene.iloc[i]
        regs.append({"data": D, "y": y, "q50": q50, "lo": lo, "hi": hi, "dentro": bool(lo <= y <= hi), "usado": False,
                     "w": d.potencial_mwh.iloc[i]})
    return pd.DataFrame(regs).drop(columns="usado")


# =========================================================================== braços

def bracos(ate: pd.Timestamp | None = None) -> dict[str, dict[str, pd.DataFrame]]:
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]]
    f1 = pd.read_parquet(CLEAN / "feature_folga_minhidro.parquet")[["data", FEATURE_F1]]
    p1 = pd.read_parquet(CLEAN / "feature_taxa_ons_v2.parquet")[["data", "fonte", FEATURE_P1]]
    base = {f: dados(f, "NE").merge(h1, on="data", how="left").merge(f1, on="data", how="left")
            .merge(p1[p1.fonte == f].drop(columns="fonte"), on="data", how="left") for f in FONTES}
    out: dict[str, dict[str, pd.DataFrame]] = {f: {} for f in FONTES}
    for f, d in base.items():
        for nome, extra, ajuste in (("M0", (FEATURE,), None), ("P1", (FEATURE, FEATURE_P1), None),
                                    ("P2", (FEATURE_F1,), None), ("P4", (FEATURE,), ajustar_p4)):
            walk_forward_aci(d, f, "NE", extra=extra, tag=f"PROSP_{nome}", ajuste=ajuste)
            out[f][nome] = pd.read_parquet(EDA / f"prob_wf_aci_PROSP_{nome}_{f}_NE.parquet")
        out[f]["ADV"] = adversario(d)
    for f, r in walk_forward_p3(base, ate).items():
        out[f]["P3"] = r
    return out


def holm(p: list[float]) -> list[float]:
    o = np.argsort(p)
    adj, acc = np.empty(len(p)), 0.0
    for k, i in enumerate(o):
        acc = max(acc, min(1.0, (len(p) - k) * p[i]))
        adj[i] = acc
    return adj.tolist()


def avaliar(out: dict, ini: pd.Timestamp, fim: pd.Timestamp, so_cobertura: bool) -> pd.DataFrame:
    linhas = []
    for f, br in out.items():
        jan = {k: v[v.data.between(ini, fim)] for k, v in br.items()}
        comuns = set.intersection(*(set(v.data) for v in jan.values()))
        jan = {k: v[v.data.isin(comuns)].sort_values("data").reset_index(drop=True) for k, v in jan.items()}
        w = jan["M0"].w.to_numpy()
        perda = {k: (np.abs(v.y - v.q50).to_numpy() * w, winkler(v.y, v.lo, v.hi, 0.1).to_numpy() * w) for k, v in jan.items()}
        for k, v in jan.items():
            linhas.append({"fonte": f, "braco": k, "n_dias": len(v), "cobertura_90": float(v.dentro.mean()),
                           **({} if so_cobertura else {"mae": float(perda[k][0].sum() / w.sum()),
                                                        "winkler": float(perda[k][1].sum() / w.sum())})})
        if so_cobertura:
            continue
        for ref in ("M0", "ADV"):
            ps_mae, ps_wk, ts = [], [], []
            for p in ("P1", "P2", "P3", "P4"):
                _, t_m, p_m = dm(perda[p][0], perda[ref][0], w.mean())
                _, t_w, p_w = dm(perda[p][1], perda[ref][1], w.mean())
                ps_mae.append(p_m if t_m < 0 else 1.0)
                ps_wk.append(p_w if t_w < 0 else 1.0)
                ts.append((t_m, t_w))
            h_m, h_w = holm(ps_mae), holm(ps_wk)
            for j, p in enumerate(("P1", "P2", "P3", "P4")):
                cob = COB[0] <= jan[p].dentro.mean() <= COB[1]
                lin = next(x for x in linhas if x["fonte"] == f and x["braco"] == p)
                if ref == "M0":
                    lin |= {"K_p_holm": h_m[j], "K_t_winkler": ts[j][1],
                            "K_passa": bool(h_m[j] < 0.05 and ts[j][1] <= 1.96 and cob)}
                else:
                    empata = h_m[j] >= 0.05
                    lin |= {"V_p_holm_mae": h_m[j], "V_p_holm_winkler": h_w[j],
                            "V_passa": bool(h_m[j] < 0.05 or (empata and h_w[j] < 0.05 and cob))}
    return pd.DataFrame(linhas)


# =========================================================================== safra do arquivador

def aplicar_safra(arquivo: Path = ROOT / "arquivo_ons") -> int:
    man = list(csv.DictReader((arquivo / "manifesto.csv").open()))
    destino = {"PROGRAMACAO_X_PREVISAO_": RAW / "programacao_x_previsao", "PROGRAMACAO_DIARIA_": RAW / "programacao_diaria"}
    marc = []
    for prefixo, pasta in destino.items():
        for D in pd.date_range(INI, min(FIM, pd.Timestamp.today().normalize())):
            chave = f"{prefixo}{D:%Y_%m_%d}.parquet"
            limite = (D - pd.Timedelta(days=1)).strftime("%Y-%m-%dT23:30")
            vers = [r for r in man if r["chave"] == chave and r["status"] == "novo" and r["coletado_em"][:16] <= limite]
            if vers:
                shutil.copy(arquivo / vers[-1]["caminho"], pasta / chave)
            marc.append({"data": D.date(), "arquivo": prefixo.strip("_"), "safra_da_vespera": bool(vers)})
    pd.DataFrame(marc).to_csv(EDA / "prospectiva_safra.csv", index=False)
    log.info("safra aplicada: %d de %d dias × arquivo com versão arquivada até 23h30 de D−1",
             sum(m["safra_da_vespera"] for m in marc), len(marc))
    return 0


def main() -> int:
    hoje = pd.Timestamp(date.today())
    if "--integridade" in sys.argv:
        corte = pd.Timestamp("2025-06-30")
        h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]]
        base = {f: dados(f, "NE").merge(h1, on="data", how="left") for f in FONTES}
        base = {f: d[d.data <= corte + pd.Timedelta(days=6)] for f, d in base.items()}
        r3 = walk_forward_p3(base, corte)
        tr = base["EOL"]
        dd, s1, s2 = preparar_exante(tr, "EOL", (FEATURE,))
        prever, _ = ajustar_p4(dd[dd.data < corte], s1, s2)
        Q = prever(dd[dd.data >= corte])
        log.info("integridade (sem métricas): P3 → %s; P4 → %d dias × %d quantis, finitos = %s, monótonos = %s",
                 {f: len(v) for f, v in r3.items()}, *Q.shape, bool(np.isfinite(Q).all()),
                 bool((np.diff(Q, axis=1) >= 0).all()))
        return 0
    if "--safra" in sys.argv:
        return aplicar_safra()
    if "--controle" in sys.argv:
        if hoje < CONTROLE:
            log.error("controle de cobertura só a partir de %s", CONTROLE.date())
            return 2
        R = avaliar(bracos(), INI, hoje, so_cobertura=True)
        R.to_csv(EDA / "prospectiva_controle.csv", index=False)
        log.info("CONTROLE DE COBERTURA (sem decisão):\n%s", R.to_string(index=False))
        return 0
    if "--avaliar" in sys.argv:
        if hoje < FIM:
            log.error("a avaliação única só pode rodar a partir de %s (pré-registro)", FIM.date())
            return 2
        R = avaliar(bracos(), INI, FIM, so_cobertura=False)
        R.to_csv(EDA / "prospectiva_veredito.csv", index=False)
        log.info("VEREDITO DA JANELA PROSPECTIVA:\n%s", R.to_string(index=False))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
