"""P1 (janela prospectiva): v2.0 + sinal do ONS (taxa_ons com o mapeamento v2) como feature do estágio 2.

PRÉ-REGISTRO (insights/Registro de testes.md, seção 15; congelado antes de qualquer dado prospectivo):
  taxa_ons_v2(D) = Σ max(val_previsao − val_programado, 0) / Σ val_previsao
                   sobre as usinas do arquivo previsão × programado de D mapeadas no NE, por fonte,
                   com o mapeamento v2 (h5_mapa_usinas_pdp_v2.parquet, sha256 registrado no congelamento)
  - É a feature M1 da H5, agora com o subsistema corrigido (B3).
  - Códigos de usina sem mapeamento (usinas novas depois de 2026-10-15) são ignorados; a cobertura de energia
    mapeada é monitorada e reportada na avaliação.
  - Dias sem as 48 meias horas no arquivo de D: NaN (ramo padrão do LightGBM).
  - Modelo: v2.0 idêntico (inclusive a feature da H1), com taxa_ons_v2 como feature EXTRA do estágio 2.

Uso:
  .venv/bin/python src/p1_taxa_ons.py     # monta CLEAN/feature_taxa_ons_v2.parquet
"""
from __future__ import annotations

import hashlib
import sys

import pandas as pd

from comum import CLEAN, RAW, setup_logging

log = setup_logging("p1_taxa_ons")
FEATURE_P1 = "taxa_ons_v2"
MAPA = "h5_mapa_usinas_pdp_v2.parquet"


def montar() -> pd.DataFrame:
    caminho = CLEAN / "modelagem" / MAPA
    mapa = pd.read_parquet(caminho)[["cod_usinapdp", "fonte", "id_subsistema"]]
    arqs = sorted((RAW / "programacao_x_previsao").glob("PROGRAMACAO_X_PREVISAO_*.parquet"))
    p = pd.concat([pd.read_parquet(f, columns=["dat_programacao", "num_patamar", "cod_usinapdp", "val_previsao", "val_programado"])
                   for f in arqs], ignore_index=True)
    p["cod_usinapdp"] = p.cod_usinapdp.str.strip()
    for c in ("val_previsao", "val_programado"):
        p[c] = pd.to_numeric(p[c], errors="coerce")
    p["data"] = pd.to_datetime(p.dat_programacao.astype(str), format="%Y%m%d")
    tot = p.groupby("data").val_previsao.sum()
    p = p.merge(mapa, on="cod_usinapdp", how="left")
    cob = (p[p.fonte.notna()].groupby("data").val_previsao.sum() / tot).rename("frac_energia_mapeada")
    p["corte"] = (p.val_previsao - p.val_programado).clip(lower=0)
    ne = p[p.id_subsistema == "NE"]
    g = ne.groupby(["data", "fonte"]).agg(prev=("val_previsao", "sum"), corte=("corte", "sum"),
                                          n_pat=("num_patamar", "nunique")).reset_index()
    g[FEATURE_P1] = (g.corte / g.prev).where(g.n_pat == 48)
    g = g.merge(cob.reset_index(), on="data", how="left")
    g.to_parquet(CLEAN / "feature_taxa_ons_v2.parquet", index=False)
    log.info("P1: %d dias × fonte (%s a %s); energia mapeada mín. %.3f; sha256 do mapa v2 = %s",
             int(g[FEATURE_P1].notna().sum()), g.data.min().date(), g.data.max().date(), float(g.frac_energia_mapeada.min()),
             hashlib.sha256(caminho.read_bytes()).hexdigest())
    return g[["data", "fonte", FEATURE_P1]]


if __name__ == "__main__":
    sys.exit(montar() is None)
