"""Teste de paridade: a esteira de produção, rodada no passado, reproduz o walk-forward validado?

Para cada série, escolhe origens do walk-forward e prevê, dia a dia, os 7 dias da semana seguinte só com
as funções de producao_modelo (conjunto de informação de D−1, retreino na origem, ACI reconstruído a partir
das previsões anteriores). Compara quantis, intervalo e α_t com prob_wf_aci_H1_* (modelo v2.0 oficial).

Uso: .venv/bin/python src/teste_producao_paridade.py
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from comum import CLEAN, EDA, setup_logging
from h1_carga_residual import FEATURE
from modelagem_probabilistica import dados
from producao_modelo import montar_d, origens, prever_dia, preparar, reconstruir_aci, treinar

log = setup_logging("teste_producao_paridade")
ORIGENS_TESTE = {"EOL": ["2025-03-01", "2026-08-01"], "UFV": ["2025-06-01", "2026-08-01"]}  # perto destas datas


def main() -> int:
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]]
    falhas = 0
    for fonte, alvos in ORIGENS_TESTE.items():
        hist = dados(fonte, "NE").merge(h1, on="data", how="left")
        ref = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet").set_index("data")
        realizado = hist.set_index("data").y_taxa_ene
        dprep_full, _, _ = preparar(hist, fonte)
        grade_full = origens(dprep_full, fonte, hist.data.max())
        for alvo in alvos:
            t0 = grade_full[grade_full >= pd.Timestamp(alvo)][0]
            modelo, alpha_t = None, None
            for D in pd.date_range(t0, t0 + pd.Timedelta(days=6)):
                if D not in ref.index:
                    continue
                d = montar_d(hist, hist.drop(columns=["y_taxa_ene"]), D)
                dprep, s1, s2 = preparar(d, fonte)
                t0v = origens(dprep, fonte, D).max()
                if modelo is None or modelo["origem"] != t0v:
                    prev = ref[ref.index < t0v].reset_index()[["data", "lo", "hi"]]
                    alpha_t, _ = reconstruir_aci(prev, realizado, origens(dprep, fonte, t0v))
                    modelo = treinar(dprep, s1, s2, t0v)
                out = prever_dia(modelo, alpha_t, dprep[dprep.data == D])
                r = ref.loc[D]
                ok = all(np.isclose(out[k], r[k], rtol=0, atol=1e-12) for k in ("q50", "lo", "hi", "alpha_t")) \
                    and np.isclose(out["q05"], r["q05"], rtol=0, atol=1e-12)
                falhas += not ok
                log.info("%s %s (origem %s): q50 %.6f/%.6f lo %.6f/%.6f hi %.6f/%.6f α %.4f/%.4f -> %s", fonte, D.date(),
                         t0v.date(), out["q50"], r.q50, out["lo"], r.lo, out["hi"], r.hi, out["alpha_t"], r.alpha_t,
                         "OK" if ok else "DIVERGE")
    log.info("PARIDADE PRODUÇÃO × WALK-FORWARD: %s", "OK" if falhas == 0 else f"{falhas} DIVERGÊNCIAS")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
