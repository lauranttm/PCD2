"""A1 + B1 (plano pós-auditoria): v2.0 congelado no hold-out único de set–out/2026.

Pré-registro em insights/Registro de testes.md, seção 6 (escrito em 15/10/2026, antes de ler o hold-out).
Resumo:
  * modelo = tag v2.0-congelado, sem alteração: walk_forward_aci com a feature da H1, no estado isolado
    holdout_2026-10/ (ETL nova; nunca data_raw/ nem data_clean/ do projeto);
  * paridade: previsões até 2026-08-31 iguais a prob_wf_aci_H1_* (tolerância 1e-9), senão a A1 é inválida;
  * braços: v2.0, P0 (persistência: média ponderada dos 7 últimos dias disponíveis na origem), climatologia
    (quantis da taxa nos 365 dias finais do treino), B0 (taxa_ons bruta) e B1 (ONS calibrado da H5);
  * critérios de consistência (EOL e UFV): (1) mesma ordem de MAE entre v2.0, B0 e B1 que na janela de
    desenvolvimento; (2) EOL: v2.0 < B0; (3) cobertura de 90% do v2.0 em [81%, 99%]; (4) v2.0 < P0.
    Se (1) ou (2) falhar na EOL, o v2.0 perde o status de oficial até a janela prospectiva decidir.
    DM (HAC 7) e IC por block bootstrap são reportados, mas não decidem.

Uso (depois de atualizar o estado com a esteira, PCD2_DATA_ALVO = hoje):
  .venv/bin/python src/a1_holdout.py
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ESTADO = ROOT / "holdout_2026-10"
os.environ.update({"PCD2_RAW": str(ESTADO / "raw"), "PCD2_CLEAN": str(ESTADO / "clean"),
                   "PCD2_FIM_JANELA": "2026-10-16", "PCD2_FIM_BENCH": "2026-10-16"})

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from comum import CLEAN, EDA, setup_logging  # noqa: E402
from h1_carga_residual import FEATURE, montar_feature  # noqa: E402
from modelagem_probabilistica import TAUS, climatologico, dados, walk_forward_aci, winkler  # noqa: E402
from modelagem_walkforward import GAP, HORIZONTE, hac_media  # noqa: E402

log = setup_logging("a1_holdout")
INI_HOLDOUT = pd.Timestamp("2026-09-01")
OFICIAL = ROOT / "data_clean" / "eda"
SAIDA = ROOT / "data_clean" / "eda"  # resumo do hold-out junto dos outros vereditos
ORDEM_DEV = {"EOL": "v2.0 < B0 ≈ B1", "UFV": "B0 < B1 < v2.0"}
COB = (0.81, 0.99)


def baselines_origem(d: pd.DataFrame, emissoes: pd.DatetimeIndex) -> pd.DataFrame:
    """P0 e climatologia, reajustados em cada origem semanal com dados até t0 − 2 (mesmo gap do v2.0)."""
    linhas = []
    for t0 in emissoes:
        tr = d[d.data <= t0 - pd.Timedelta(days=GAP + 1)]
        te = d[(d.data >= t0) & (d.data < t0 + pd.Timedelta(days=HORIZONTE))]
        if len(te) == 0:
            continue
        u = tr.tail(7)
        p0 = np.average(u.y_taxa_ene, weights=u.w_exposicao.clip(lower=1e-9))
        clim = climatologico(tr, len(te))
        for i in range(len(te)):
            linhas.append({"data": te.data.iloc[i], "P0": p0, "CLIM": clim[i, TAUS.index(0.5)],
                           "CLIM_lo": clim[i, 0], "CLIM_hi": clim[i, -1]})
    return pd.DataFrame(linhas)


def bootstrap_dif(a: np.ndarray, b: np.ndarray, w: np.ndarray, bloco: int = 7, n: int = 2000) -> tuple[float, float]:
    """IC 95% da diferença de MAE ponderado (a − b) por block bootstrap circular."""
    rng = np.random.default_rng(0)
    m = len(a)
    k = int(np.ceil(m / bloco))
    out = []
    for _ in range(n):
        ini = rng.integers(0, m, k)
        idx = np.concatenate([(np.arange(s, s + bloco) % m) for s in ini])[:m]
        out.append(np.average(a[idx], weights=w[idx]) - np.average(b[idx], weights=w[idx]))
    return tuple(np.quantile(out, [0.025, 0.975]))


def main() -> int:
    from h5_baseline_ons import main as baseline_ons  # lê CLEAN do hold-out
    from h5_ons_vs_modelo import sinal_ons, walk_forward_b1

    (CLEAN / "modelagem").mkdir(parents=True, exist_ok=True)
    EDA.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "data_clean" / "modelagem" / "h5_mapa_usinas_pdp.parquet", CLEAN / "modelagem")
    baseline_ons()
    feat = montar_feature()
    linhas, paridade = [], []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(feat, on="data", how="left").merge(sinal_ons(fonte), on="data", how="left")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE,), tag="A1")
        v2 = pd.read_parquet(EDA / f"prob_wf_aci_A1_{fonte}_NE.parquet")

        # paridade com o walk-forward oficial até 2026-08-31
        of = pd.read_parquet(OFICIAL / f"prob_wf_aci_H1_{fonte}_NE.parquet")
        p = of.merge(v2, on="data", suffixes=("_of", "_a1"))
        dif = float(np.max(np.abs(p[["q50_of", "lo_of", "hi_of"]].values - p[["q50_a1", "lo_a1", "hi_a1"]].values)))
        paridade.append({"fonte": fonte, "dias_oficiais": len(of), "dias_pareados": len(p), "max_dif_abs": dif,
                         "paridade_ok": bool(len(p) == len(of) and dif < 1e-9)})
        log.info("%s paridade: %d/%d dias, máx |dif| = %.3g", fonte, len(p), len(of), dif)

        emissoes = pd.DatetimeIndex(v2.data[(v2.data - v2.data.iloc[0]).dt.days % 7 == 0])
        b1 = walk_forward_b1(d, emissoes)
        bl = baselines_origem(d, emissoes)
        h = (v2[v2.data >= INI_HOLDOUT][["data", "y", "w", "q50", "lo", "hi", "dentro"]]
             .merge(b1[["data", "q50", "lo", "hi", "dentro"]].rename(columns=lambda c: c if c == "data" else f"B1_{c}"), on="data", how="left")
             .merge(d[["data", "taxa_ons"]].rename(columns={"taxa_ons": "B0"}), on="data", how="left")
             .merge(bl, on="data", how="left"))
        h.assign(fonte=fonte).to_parquet(EDA / f"a1_holdout_{fonte}.parquet", index=False)
        h = h.dropna(subset=["B0", "B1_q50", "P0"])
        w = h.w.values
        ae = {k: np.abs(h.y - h[c]).values for k, c in
              {"v2.0": "q50", "B0": "B0", "B1": "B1_q50", "P0": "P0", "CLIM": "CLIM"}.items()}
        mae = {k: float(np.average(v, weights=w)) for k, v in ae.items()}
        r = {"fonte": fonte, "n_dias": len(h), "inicio": h.data.min().date(), "fim": h.data.max().date(),
             **{f"mae_{k}": v for k, v in mae.items()},
             "winkler_v2.0": float(np.average(winkler(h.y, h.lo, h.hi, 0.1), weights=w)),
             "winkler_B1": float(np.average(winkler(h.y, h.B1_lo, h.B1_hi, 0.1), weights=w)),
             "winkler_CLIM": float(np.average(winkler(h.y, h.CLIM_lo, h.CLIM_hi, 0.1), weights=w)),
             "cob_v2.0": float(h.dentro.mean()), "cob_B1": float(h.B1_dentro.astype(float).mean()),
             "ordem_mae": " < ".join(sorted(["v2.0", "B0", "B1"], key=mae.get)), "ordem_dev": ORDEM_DEV[fonte]}
        for ref in ("B0", "B1", "P0", "CLIM"):
            t, pv = hac_media((ae["v2.0"] - ae[ref]) * w / w.mean(), 7)
            lo, hi = bootstrap_dif(ae["v2.0"], ae[ref], w)
            r |= {f"dm_t_vs_{ref}": t, f"dm_p_vs_{ref}": pv, f"ic95_dif_vs_{ref}": f"[{lo:+.4f}; {hi:+.4f}]"}
        if fonte == "EOL":
            c1 = mae["v2.0"] < min(mae["B0"], mae["B1"])
        else:
            c1 = mae["B0"] < mae["B1"] < mae["v2.0"]
        r |= {"C1_ordem": bool(c1), "C2_eol_v2_menor_B0": bool(mae["v2.0"] < mae["B0"]) if fonte == "EOL" else None,
              "C3_cobertura": bool(COB[0] <= r["cob_v2.0"] <= COB[1]), "C4_v2_menor_P0": bool(mae["v2.0"] < mae["P0"])}
        linhas.append(r)
    R, P = pd.DataFrame(linhas), pd.DataFrame(paridade)
    R.to_csv(SAIDA / "a1_holdout_veredito.csv", index=False)
    P.to_csv(SAIDA / "a1_holdout_paridade.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("PARIDADE:\n%s", P.to_string())
    log.info("A1 VEREDITO (hold-out, critérios pré-registrados):\n%s", R.set_index("fonte").T.to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
