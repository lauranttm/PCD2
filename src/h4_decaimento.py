"""H4: decaimento exponencial dos pesos de treino (esquecimento do regime antigo), 01/10/2026.

PRÉ-REGISTRO (escrito e confirmado pela usuária ANTES de rodar; não alterar depois):
  Hipótese: o decaimento exponencial dos pesos aproxima o modelo do regime recente (corte frequente),
  reduzindo o erro e calibrando a incerteza, sem a perda abrupta de uma janela deslizante. Motivação:
  na H3, o classificador subestimou o corte em 2025 (−11 a −33 p.p.) por causa da mudança na proporção de zeros.

  Especificação única:
    peso = w_exposicao × 0,5^(dias_de_atraso / 180)
      dias_de_atraso = último dia do conjunto ajustado − data da observação (no CQR, o conjunto ajustado
      é o treino sem os 120 dias de calibração; a referência só altera os pesos por uma constante).
    Aplica-se aos DOIS estágios (Ridge com grade estendida e LightGBM quantílico), em todo lugar onde a
    baseline usa w_exposicao no ajuste (inclusive a CV interna do α). Mesmas features da baseline oficial.
    CQR + ACI intocados (escores de calibração sem peso). Meia-vida fixada em 180 dias (sem varrer valores).

  Protocolo: o mesmo walk-forward ex-ante. H0 = baseline oficial (tem de reproduzir prob_wf_aci_H1_*);
  H4 = baseline com o peso acima. Pareada em 2025-01-01..2026-08-31.
  Critérios (idênticos à H1–H3, por série):
    K1  MAE da mediana menor, Diebold–Mariano (HAC, 7 defasagens) p < 0,05
    K2  Winkler 90% com queda pontual e sem piora significativa (não t > 1,96)
    K3  cobertura de 90% ∈ [88%, 92%]
  Secundárias (sem peso): S1, S2 como na H1; S5 viés da mediana por semestre (mediana − y, ponderado), para
  ver se o esquecimento reduz o viés de 2025 diagnosticado na H3.

Uso:
  .venv/bin/python src/h4_decaimento.py
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from comum import CLEAN, EDA, setup_logging
from h1_carga_residual import FEATURE as FEATURE_H1, comparar
from modelagem_probabilistica import ajustar_quantis, dados, walk_forward_aci

log = setup_logging("h4_decaimento")
MEIA_VIDA = 180


def ajustar_decaimento(tr: pd.DataFrame, s1: list[str], s2: list[str]):
    atraso = (tr.data.max() - tr.data).dt.days
    return ajustar_quantis(tr.assign(w_exposicao=tr.w_exposicao * 0.5 ** (atraso / MEIA_VIDA)), s1, s2)


def vies_semestral(fonte: str, r0: pd.DataFrame, r1: pd.DataFrame) -> pd.DataFrame:
    out = []
    for k, r in (("H0", r0), ("H4", r1)):
        r = r[r.data.between("2025-01-01", "2026-08-31")]
        sem = r.data.dt.year.astype(str) + "S" + ((r.data.dt.month > 6) + 1).astype(str)
        g = r.assign(e=(r.q50 - r.y) * r.w).groupby(sem)
        out.append((g.e.sum() / g.w.sum()).rename(k))
    return pd.concat(out, axis=1).assign(fonte=fonte)


def main() -> int:
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE_H1]]
    res, vies = [], []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(h1, on="data", how="left")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE_H1,), tag="H4_0")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE_H1,), tag="H4", ajuste=ajustar_decaimento)
        r0 = pd.read_parquet(EDA / f"prob_wf_aci_H4_0_{fonte}_NE.parquet")
        r1 = pd.read_parquet(EDA / f"prob_wf_aci_H4_{fonte}_NE.parquet")
        base = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet")  # baseline oficial (H0 + H1)
        assert len(base) == len(r0) and np.allclose(base[["q50", "lo", "hi"]], r0[["q50", "lo", "hi"]]), \
            "H0 da H4 não reproduz a baseline oficial"
        r0["feat"] = r0.data.map(h1.set_index("data")[FEATURE_H1])
        r1["feat"] = r0.feat
        res.append(comparar(fonte, r0, r1))
        vies.append(vies_semestral(fonte, r0, r1))
    R = pd.DataFrame(res)
    R.to_csv(EDA / "h4_veredito.csv", index=False)
    V = pd.concat(vies)
    V.to_csv(EDA / "h4_vies_semestral.csv")
    pd.set_option("display.width", 250)
    log.info("H4 VEREDITO (critérios pré-registrados, idênticos à H1–H3):\n%s", R.T.to_string())
    log.info("S5 viés ponderado da mediana por semestre (mediana − y):\n%s", V.round(4).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
