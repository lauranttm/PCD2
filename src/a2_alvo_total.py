"""A2 (plano pós-auditoria): alvo "corte total" contra alvo "só ENE" (C1, pergunta 51). EXPLORATÓRIO.

Regra (insights/Registro de testes.md, seção 10, escrita antes de rodar): o alvo total vira o alvo oficial se o
seu skill de CRPS contra a climatologia do próprio alvo for igual ou maior que o do alvo só ENE, na janela
2025-01 a 2026-08, em cada fonte (EOL NE, UFV NE) separadamente.

Mesmo protocolo do v2.0 (preparar_exante, CQR + ACI γ = 0,005, origem semanal, gap 1 d, feature da H1), num laço
próprio que guarda os 7 quantis para calcular o CRPS (o walk_forward_aci oficial só grava q05, q50 e o intervalo).
Alvos: ENE (referência), ENE + CNF e total = ENE + CNF + REL; todos como fração do potencial do dia.
Safra de dados: a do backtest (data_clean/), a mesma de H1–H5.

Uso:
  .venv/bin/python src/a2_alvo_total.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from comum import CLEAN, EDA, setup_logging
from h1_carga_residual import FEATURE
from modelagem_probabilistica import TAUS, climatologico, cqr, dados, intervalo, preparar_exante
from modelagem_walkforward import GAP, HORIZONTE, MIN_TREINO, STEP, hac_media

log = setup_logging("a2_alvo_total")
JANELA = (pd.Timestamp("2025-01-01"), pd.Timestamp("2026-08-31"))
ALVOS = {"ENE": ["gnra_ene_mwh"], "ENE+CNF": ["gnra_ene_mwh", "gnra_cnf_mwh"],
         "TOTAL": ["gnra_ene_mwh", "gnra_cnf_mwh", "gnra_rel_mwh"]}


def alvo(fonte: str, cols: list[str]) -> pd.DataFrame:
    c = pd.read_parquet(CLEAN / "curtailment_diario.parquet")
    c = c[(c.fonte == fonte) & (c.id_subsistema == "NE")]
    return pd.DataFrame({"data": c.data, "y_alt": (c[cols].sum(axis=1) / c.potencial_mwh).where(c.potencial_mwh > 0)})


def crps_q(y: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """CRPS aproximado pela média das perdas pinball nos 7 quantis (× 2)."""
    return 2 * np.mean([np.maximum(t * (y - Q[:, i]), (t - 1) * (y - Q[:, i])) for i, t in enumerate(TAUS)], axis=0)


def walk_forward_completo(d: pd.DataFrame, fonte: str) -> pd.DataFrame:
    d, s1, s2 = preparar_exante(d, fonte, (FEATURE,))
    alpha_t, regs = 0.10, []
    for t0 in pd.date_range(d.data.min() + pd.Timedelta(days=MIN_TREINO[fonte]), d.data.max(), freq=f"{STEP}D"):
        tr = d[d.data <= t0 - pd.Timedelta(days=GAP + 1)]
        te = d[(d.data >= t0) & (d.data < t0 + pd.Timedelta(days=HORIZONTE))]
        if len(te) == 0 or len(tr) < 120 + 200:
            continue
        for r in regs:
            if r["data"] <= t0 - pd.Timedelta(days=GAP + 1) and not r["usado"]:
                alpha_t += 0.005 * (0.10 - (0 if r["dentro"] else 1))
                r["usado"] = True
        prever, esc, _ = cqr(tr, s1, s2)
        Q = prever(te)
        L, U = intervalo(Q, esc, 0.05, 0.95, alpha=float(np.clip(alpha_t, 0.001, 0.999)))
        C = climatologico(tr, len(te))
        for i in range(len(te)):
            y = te.y_taxa_ene.iloc[i]
            regs.append({"data": te.data.iloc[i], "y": y, "w": te.potencial_mwh.iloc[i], "lo": L[i], "hi": U[i],
                         "dentro": bool(L[i] <= y <= U[i]), "usado": False,
                         **{f"q{int(t * 100):02d}": Q[i, j] for j, t in enumerate(TAUS)},
                         **{f"c{int(t * 100):02d}": C[i, j] for j, t in enumerate(TAUS)}})
    return pd.DataFrame(regs).drop(columns="usado")


def main() -> int:
    linhas = []
    for fonte in ("EOL", "UFV"):
        base = dados(fonte, "NE").merge(pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]],
                                        on="data", how="left")
        for nome, cols in ALVOS.items():
            d = base.merge(alvo(fonte, cols), on="data", how="left")
            d["y_taxa_ene"] = d.y_alt  # o protocolo lê o alvo desta coluna
            d = d.dropna(subset=["y_taxa_ene"]).drop(columns="y_alt")
            r = walk_forward_completo(d, fonte)
            r.assign(fonte=fonte, alvo=nome).to_parquet(EDA / f"a2_wf_{nome}_{fonte}.parquet", index=False)
            r = r[r.data.between(*JANELA)]
            qc = [f"q{int(t * 100):02d}" for t in TAUS]
            cc = [f"c{int(t * 100):02d}" for t in TAUS]
            cm, cl = crps_q(r.y.values, r[qc].values), crps_q(r.y.values, r[cc].values)
            w = r.w.values
            mae_m = np.average(np.abs(r.y - r.q50), weights=w)
            mae_c = np.average(np.abs(r.y - r.c50), weights=w)
            t, p = hac_media((cm - cl) * w / w.mean(), 7)
            linhas.append({"fonte": fonte, "alvo": nome, "n_dias": len(r), "media_alvo": float(np.average(r.y, weights=w)),
                           "crps_modelo": float(np.average(cm, weights=w)), "crps_clim": float(np.average(cl, weights=w)),
                           "skill_crps": float(1 - np.average(cm, weights=w) / np.average(cl, weights=w)),
                           "skill_mae": float(1 - mae_m / mae_c), "cobertura_90": float(r.dentro.mean()),
                           "dm_t_modelo_vs_clim": t, "dm_p": p})
            log.info("%s %s: skill CRPS %.3f, cobertura %.3f", fonte, nome, linhas[-1]["skill_crps"], linhas[-1]["cobertura_90"])
    R = pd.DataFrame(linhas)
    ref = R[R.alvo == "ENE"].set_index("fonte").skill_crps
    R["total_vira_oficial"] = [bool(s >= ref[f]) if a == "TOTAL" else None for f, a, s in zip(R.fonte, R.alvo, R.skill_crps)]
    R.to_csv(EDA / "a2_veredito.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("A2 VEREDITO (exploratório, janela %s–%s):\n%s", JANELA[0].date(), JANELA[1].date(), R.round(4).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
