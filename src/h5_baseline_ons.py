"""H5, preparação: o corte que o ONS já programa na véspera, por fonte, no NE.

  corte_ons_mwh(D) = Σ_{usina, patamar} max(val_previsao − val_programado, 0) × 0,5
  taxa_ons(D)      = corte_ons_mwh(D) / Σ val_previsao × 0,5

As duas parcelas vêm do arquivo de D, publicado na véspera (h5_publicacao_programado.py). O denominador é a
previsão do ONS, não o potencial realizado: a taxa é inteiramente ex-ante. A taxa inclui todo o corte
programado (não só ENE); se isso for um viés, o baseline calibrado (passo 2) o absorve.

Saída: data_clean/modelagem/h5_baseline_ons.parquet (data, fonte, prev_mwh, prog_mwh, corte_ons_mwh,
taxa_ons, frac_energia_mapeada, n_patamares).

Uso:
  .venv/bin/python src/h5_baseline_ons.py
"""
from __future__ import annotations

import pandas as pd

from comum import CLEAN, RAW, setup_logging

log = setup_logging("h5_baseline_ons")
COLS = ["dat_programacao", "num_patamar", "cod_usinapdp", "val_previsao", "val_programado"]


def main() -> int:
    mapa = pd.read_parquet(CLEAN / "modelagem" / "h5_mapa_usinas_pdp.parquet")[["cod_usinapdp", "fonte", "id_subsistema"]]
    arqs = sorted((RAW / "programacao_x_previsao").glob("PROGRAMACAO_X_PREVISAO_*.parquet"))
    p = pd.concat([pd.read_parquet(f, columns=COLS) for f in arqs], ignore_index=True)
    p["cod_usinapdp"] = p.cod_usinapdp.str.strip()
    for c in ("val_previsao", "val_programado"):
        p[c] = pd.to_numeric(p[c], errors="coerce")
    p["data"] = pd.to_datetime(p.dat_programacao.astype(str), format="%Y%m%d")
    p["corte"] = (p.val_previsao - p.val_programado).clip(lower=0)
    p = p.merge(mapa, on="cod_usinapdp", how="left")

    tot = p.groupby("data").val_previsao.sum()
    ne = p[p.id_subsistema == "NE"]
    g = ne.groupby(["data", "fonte"]).agg(prev_mwh=("val_previsao", "sum"), prog_mwh=("val_programado", "sum"),
                                          corte_ons_mwh=("corte", "sum"), n_patamares=("num_patamar", "nunique"))
    g[["prev_mwh", "prog_mwh", "corte_ons_mwh"]] *= 0.5
    g = g.reset_index()
    g["taxa_ons"] = (g.corte_ons_mwh / g.prev_mwh).where(g.n_patamares == 48)
    g["frac_energia_mapeada"] = g.data.map(p[p.fonte.notna()].groupby("data").val_previsao.sum() / tot)

    alvo = pd.read_parquet(CLEAN / "modelagem" / "alvo_diario.parquet").query("id_subsistema == 'NE'")
    chk = g.merge(alvo[["data", "fonte", "potencial_mwh"]], on=["data", "fonte"], how="left")
    chk["razao_prev_pot"] = chk.prev_mwh / chk.potencial_mwh
    log.info("checagens por fonte e ano (previsão ONS / potencial realizado; energia mapeada):\n%s",
             chk.groupby(["fonte", chk.data.dt.year]).agg(
                 dias=("data", "size"), razao_prev_pot=("razao_prev_pot", "median"),
                 frac_mapeada_min=("frac_energia_mapeada", "min"), taxa_ons_nan=("taxa_ons", lambda s: s.isna().sum()),
                 dias_corte_ons=("taxa_ons", lambda s: (s > 0.001).mean())).round(3).to_string())
    g.to_parquet(CLEAN / "modelagem" / "h5_baseline_ons.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
