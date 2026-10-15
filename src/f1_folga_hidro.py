"""F1 / P2 (plano pós-auditoria): H1 completa — folga sobre o mínimo hidráulico, como no balanço do ONS.

PRÉ-REGISTRO (insights/Registro de testes.md, seção 14; escrito antes de qualquer avaliação de desempenho):
  folga_minhidro_min_frac(D) = min_{p=1..48} [ carga_prog(D,p) − MMGD_est(D,p) − prev_EOL+UFV(D,p)
                                               − inflex_term_SIN(D,p) ] / carga_prog(D,p)  −  0,296
    carga_prog, MMGD_est, prev_EOL+UFV  idênticos à feature da H1 (h1_carga_residual.py)
    inflex_term_SIN(D,p)  Σ val_inflexibilidade das térmicas do PDO público de D (programacao_diaria),
                          publicado em D−1 (mediana ~20h20 em 2026; 90% até 23h30)
    0,296                 mínimo hidráulico do RT DGL-ONS 0189/2025 (fração da carga global); constante, logo
                          irrelevante para o LightGBM: a informação nova é só a inflexibilidade térmica
  Reserva, fixada antes: se o PDO de D não existir na emissão, usa a inflexibilidade do PDO disponível mais
  recente, no mesmo patamar. Dias sem as 48 meias horas: NaN.
  Uso no modelo: SUBSTITUI a feature da H1 no estágio 2 (parcimônia; folga = H1 − inflex/carga − 0,296).
  Versão B do mínimo hidráulico (número mínimo de máquinas no SE/CO) e proxy do CAG: sem dado público →
  descarte formal (seção 14 do registro).

Uso:
  .venv/bin/python src/f1_folga_hidro.py --baixar   # baixa o histórico do PDO para RAW/programacao_diaria
  .venv/bin/python src/f1_folga_hidro.py            # monta a feature em CLEAN/feature_folga_minhidro.parquet
"""
from __future__ import annotations

import sys
import urllib.request

import numpy as np
import pandas as pd

from comum import CLEAN, RAW, setup_logging
from h1_carga_residual import carga_prog_sin, mmgd_estimada, previsao_sin

log = setup_logging("f1_folga_hidro")
FEATURE_F1 = "folga_minhidro_min_frac"
MIN_HIDRO = 0.296
URL = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset/programacao_diaria/PROGRAMACAO_DIARIA_{:%Y_%m_%d}.parquet"
PASTA = RAW / "programacao_diaria"


def baixar(ini: str = "2024-10-01", fim: str | None = None) -> int:
    PASTA.mkdir(parents=True, exist_ok=True)
    fim = fim or (pd.Timestamp.now(tz="America/Sao_Paulo").normalize().tz_localize(None) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    n = 0
    for d in pd.date_range(ini, fim):
        f = PASTA / f"PROGRAMACAO_DIARIA_{d:%Y_%m_%d}.parquet"
        if f.exists():
            continue
        try:
            f.write_bytes(urllib.request.urlopen(URL.format(d), timeout=60).read())
            n += 1
        except Exception as e:  # noqa: BLE001
            log.warning("PDO %s indisponível: %s", d.date(), e)
    log.info("PDO: %d arquivos novos em %s", n, PASTA)
    return 0


def inflex_termica() -> pd.DataFrame:
    partes = []
    for f in sorted(PASTA.glob("PROGRAMACAO_DIARIA_*.parquet")):
        p = pd.read_parquet(f, columns=["din_programacaodia", "num_patamar", "tip_geracao", "val_inflexibilidade"])
        p = p[p.tip_geracao == "TÉRMICA"]
        p["v"] = pd.to_numeric(p.val_inflexibilidade, errors="coerce")
        g = p.groupby("num_patamar").v.sum().reset_index()
        g["data"] = pd.Timestamp(f.stem[-10:].replace("_", "-"))
        partes.append(g)
    i = pd.concat(partes, ignore_index=True).rename(columns={"v": "inflex_mw"})
    # reserva: dias sem PDO herdam o mais recente disponível, no mesmo patamar
    grade = pd.MultiIndex.from_product([pd.date_range(i.data.min(), i.data.max()), range(1, 49)], names=["data", "num_patamar"])
    i = i.set_index(["data", "num_patamar"]).reindex(grade)
    i["reserva"] = i.inflex_mw.isna()
    i["inflex_mw"] = i.groupby(level="num_patamar").inflex_mw.ffill()
    return i.reset_index()


def montar() -> pd.DataFrame:
    x = (previsao_sin().merge(carga_prog_sin(), on=["data", "num_patamar"], how="inner")
         .merge(mmgd_estimada(), on=["data", "num_patamar"], how="inner")
         .merge(inflex_termica(), on=["data", "num_patamar"], how="left"))
    x["f"] = (x.carga_mw - x.mmgd_est_mw - x.prev_mw - x.inflex_mw) / x.carga_mw - MIN_HIDRO
    d = x.groupby("data").agg(n=("f", "count"), feat=("f", "min"), inflex_med_mw=("inflex_mw", "mean"),
                              dias_reserva=("reserva", "max")).reset_index()
    d[FEATURE_F1] = d.feat.where(d.n == 48)
    d = d.drop(columns="feat")
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", "carga_residual_sin_min_frac"]]
    chk = d.merge(h1, on="data").dropna()
    log.info("F1: %d dias com a feature (%s a %s); %d dias usaram a reserva do PDO; inflexibilidade média %.0f MW; "
             "correlação com a feature da H1 = %.3f (integridade, não desempenho)",
             int(d[FEATURE_F1].notna().sum()), d.data.min().date(), d.data.max().date(), int(d.dias_reserva.fillna(False).sum()),
             float(d.inflex_med_mw.mean()), float(np.corrcoef(chk[FEATURE_F1], chk.carga_residual_sin_min_frac)[0, 1]))
    d.to_parquet(CLEAN / "feature_folga_minhidro.parquet", index=False)
    return d[["data", FEATURE_F1]]


if __name__ == "__main__":
    sys.exit(baixar() if "--baixar" in sys.argv else (montar() is None))
