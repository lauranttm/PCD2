"""Utilidades compartilhadas do pipeline PCD2 (curtailment ONS).

Centraliza o que antes estava duplicado entre scripts: caminhos, logging, janela de
análise, harmonização de subsistemas, leitura colunar tolerante a schema e o
mapeamento CEG -> conjunto (lido uma única vez e cacheado em data_clean/).
"""
from __future__ import annotations

import glob
import logging
import os
import sys
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Final

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT: Final = Path(__file__).resolve().parents[1]
# A produção usa diretórios próprios (PCD2_RAW, PCD2_CLEAN) e nunca toca no retrato de dados do backtest.
RAW: Final = Path(os.environ.get("PCD2_RAW", ROOT / "data_raw"))
CLEAN: Final = Path(os.environ.get("PCD2_CLEAN", ROOT / "data_clean"))
EDA: Final = CLEAN / "eda"
LOGS: Final = RAW / "_logs"
FIG: Final = ROOT / "insights" / "figuras"

INI_JANELA: Final = pd.Timestamp("2021-10-01")
# Aquecimento (burn-in) de 12 meses para janelas móveis passadas (carga_ref_365, anomalias 28 d,
# EAR d−1): sem ele, os primeiros 176 dias da janela ficavam NaN e eram descartados (sabatina 2).
INI_BURNIN: Final = pd.Timestamp("2020-10-01")
# Na produção, a janela avança todo dia (PCD2_FIM_JANELA = D + 1, PCD2_FIM_BENCH = D + 1); sem as variáveis,
# valem os valores do backtest e todos os resultados do vault continuam reprodutíveis.
FIM_JANELA: Final = pd.Timestamp(os.environ.get("PCD2_FIM_JANELA", "2026-10-01"))  # exclusivo
FIM_BENCH: Final = pd.Timestamp(os.environ.get("PCD2_FIM_BENCH", "2026-09-01"))   # benchmark Volt: out/21–ago/26
SUBS: Final = ("N", "NE", "S", "SE")

PASTA_FV: Final = "Dados_Restricao_Operação_ConstrainedOff_Usinas_Fotovoltaicas"
PADROES_RESTRICAO: Final = {
    "EOL": f"restricao_coff_eolica/RESTRICAO_COFF_EOLICA_*.parquet",
    "UFV": f"{PASTA_FV}/RESTRICAO_COFF_FOTOVOLTAICA_*.parquet",
}
PADROES_DETAIL: Final = {
    "EOL": "restricao_coff_eolica_detail/RESTRICAO_COFF_EOLICA_DETAIL_*.parquet",
    "UFV": "restricao_coff_fotovoltaica_detail/RESTRICAO_COFF_FOTOVOLTAICA_DETAIL_*.parquet",
}

_MAPA_SUB = {"SUDESTE": "SE", "SUDESTE/CENTRO-OESTE": "SE", "NORDESTE": "NE", "NORTE": "N", "SUL": "S"}


def setup_logging(nome: str) -> logging.Logger:
    """Logger com saída em arquivo (data_raw/_logs/<nome>_<ts>.log) e stdout, formato único."""
    LOGS.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger(nome)
    if log.handlers:
        return log
    fmt = logging.Formatter("%(asctime)s | %(name)s | %(levelname)-7s | %(message)s", "%H:%M:%S")
    for h in (logging.FileHandler(LOGS / f"{nome}_{datetime.now():%Y%m%d_%H%M%S}.log", encoding="utf-8"),
              logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False
    return log


def sub_norm(s: pd.Series) -> pd.Series:
    """Harmoniza subsistema das várias bases ONS para {N, NE, S, SE}; demais valores intactos."""
    return s.astype("string").str.strip().str.upper().replace(_MAPA_SUB)


def arquivos(padrao: str) -> list[Path]:
    return [Path(p) for p in sorted(glob.glob(str(RAW / padrao)))]


def ler_parquet(f: Path, colunas: Iterable[str], faltantes: str = "null") -> pa.Table:
    """Lê só as colunas pedidas; as ausentes no schema viram coluna nula (schema drift do ONS).

    Strings são dicionário-codificadas na leitura (o maior ganho de memória: id_ons, razão,
    subsistema repetem-se milhões de vezes).
    """
    colunas = list(colunas)
    nomes = set(pq.read_schema(f).names)
    presentes = [c for c in colunas if c in nomes]
    t = pq.read_table(f, columns=presentes, read_dictionary=[c for c in presentes
                                                              if c.startswith(("id_", "nom_", "cod_", "ceg"))])
    for c in colunas:
        if c not in nomes:
            t = t.append_column(c, pa.nulls(t.num_rows, pa.float64() if c.startswith(("val_", "num_")) else pa.string()))
    return t.select(colunas)


def mapa_ceg_conjunto(recalcular: bool = False) -> pd.DataFrame:
    """CEG -> id_ons_conjuntousina, do mês mais recente em que o CEG aparece no _detail.

    Lido de 90 arquivos (~100 M linhas) — por isso é cacheado em data_clean/mapa_ceg_conjunto.parquet.
    Arquivos FV antigos (mai–dez/2024) não têm id_ons_conjuntousina e são ignorados aqui.
    Retorna também n_conjuntos (quantos conjuntos distintos o CEG já teve: Q-09).
    """
    cache = CLEAN / "mapa_ceg_conjunto.parquet"
    if cache.exists() and not recalcular:
        return pd.read_parquet(cache)
    partes = []
    for fonte, pad in PADROES_DETAIL.items():
        for f in arquivos(pad):
            if "id_ons_conjuntousina" not in pq.read_schema(f).names:
                continue
            t = pq.read_table(f, columns=["ceg", "id_ons", "id_ons_conjuntousina"])
            df = t.group_by(["ceg", "id_ons", "id_ons_conjuntousina"]).aggregate([]).to_pandas()
            partes.append(df.assign(fonte=fonte, mes=f.stem[-7:]))
    m = pd.concat(partes, ignore_index=True).dropna(subset=["ceg"])
    m["ceg"] = m.ceg.str.strip().str.upper()
    n = m.dropna(subset=["id_ons_conjuntousina"]).groupby("ceg").id_ons_conjuntousina.nunique().rename("n_conjuntos")
    ult = m.sort_values("mes").groupby("ceg").tail(1).set_index("ceg")[["fonte", "id_ons", "id_ons_conjuntousina", "mes"]]
    out = ult.join(n).fillna({"n_conjuntos": 0}).reset_index()
    out["grupo_apuracao"] = out.id_ons_conjuntousina.fillna(out.id_ons)
    CLEAN.mkdir(exist_ok=True)
    out.to_parquet(cache, index=False)
    return out


def mapa_uf_subsistema() -> pd.Series:
    """UF -> subsistema, DERIVADO do cadastro de capacidade do ONS (não codificado à mão).

    Checa unicidade: uma UF em dois subsistemas levantaria exceção. UFs sem usina no cadastro
    (se houver) são reportadas pelo chamador.
    """
    c = pd.read_parquet(RAW / "capacidade_geracao/CAPACIDADE_GERACAO.parquet", columns=["id_estado", "id_subsistema"])
    c = c.assign(uf=c.id_estado.str.strip().str.upper(), sub=sub_norm(c.id_subsistema))
    c = c[c["sub"].isin(SUBS)]
    # Ambiguidade real: usinas conectadas eletricamente a outro subsistema (BA: CJU_BASDA1 -> SE;
    # PA: parte de Belo Monte -> SE; PR: Itaipu 60 Hz -> SE). Para variáveis do LADO DO CONSUMO
    # (carga, GD, feriados) vale a maioria das unidades: BA->NE, PA->N, PR->S.
    return c.groupby("uf")["sub"].agg(lambda s: s.value_counts().idxmax()).rename("id_subsistema")


def salvar_parquet(df: pd.DataFrame, nome: str, log: logging.Logger) -> None:
    CLEAN.mkdir(exist_ok=True)
    df.to_parquet(CLEAN / f"{nome}.parquet", index=False, compression="zstd")
    log.info("salvo %-38s %11s linhas × %3d colunas", nome, f"{len(df):,}", df.shape[1])
