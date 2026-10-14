"""H5, preparação: fonte e subsistema de cada usina do arquivo programacao_x_previsao (código PDP).

O arquivo do ONS não traz fonte nem subsistema, e os nomes do PDP ("CJRIACHAO") não batem com os do
dataset de restrição ("Conj. Riachão"). Associo cada código PDP à unidade (id_ons) do dataset de restrição
com a maior correlação entre val_previsao do PDP e val_geracaoreferencia, em meias horas, nos meses de
amostra. Só a fonte e o subsistema da unidade associada são usados, então um erro entre vizinhos
geográficos não muda o resultado. Checagens: correlação mínima, fração de previsão noturna (UFV ≈ 0) e
fechamento da soma de previsão por fonte×subsistema contra a referência.

Saída: data_clean/modelagem/h5_mapa_usinas_pdp.parquet (cod_usinapdp, fonte, id_subsistema, corr, ...).

Uso:
  .venv/bin/python src/h5_mapa_usinas_pdp.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from comum import CLEAN, RAW, setup_logging

log = setup_logging("h5_mapa_usinas_pdp")
MESES = ("2024-12", "2025-04", "2025-08", "2025-12", "2026-04", "2026-08")
CORR_MIN = 0.5


def pdp_mes(mes: str) -> pd.DataFrame:
    ini = pd.Timestamp(mes)
    dias = pd.date_range(ini, ini + pd.offsets.MonthEnd(0))
    partes = []
    for d in dias:
        f = RAW / "programacao_x_previsao" / f"PROGRAMACAO_X_PREVISAO_{d:%Y_%m_%d}.parquet"
        if f.exists():
            partes.append(pd.read_parquet(f, columns=["dat_programacao", "num_patamar", "cod_usinapdp", "val_previsao"]))
    p = pd.concat(partes, ignore_index=True)
    p["cod_usinapdp"] = p.cod_usinapdp.str.strip()
    p["val_previsao"] = pd.to_numeric(p.val_previsao, errors="coerce")
    p["din_instante"] = (pd.to_datetime(p.dat_programacao.astype(str), format="%Y%m%d")
                         + pd.to_timedelta((p.num_patamar - 1) * 30, unit="min"))
    return p.pivot_table(index="din_instante", columns="cod_usinapdp", values="val_previsao", aggfunc="sum")


def ref_mes(mes: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    ini = pd.Timestamp(mes)
    r = pd.read_parquet(CLEAN / "restricao_semihoraria.parquet",
                        columns=["fonte", "id_subsistema", "id_ons", "din_instante", "val_geracaoreferencia"],
                        filters=[("din_instante", ">=", ini), ("din_instante", "<", ini + pd.offsets.MonthBegin(1))])
    meta = r.drop_duplicates("id_ons")[["id_ons", "fonte", "id_subsistema"]]
    return r.pivot_table(index="din_instante", columns="id_ons", values="val_geracaoreferencia", aggfunc="sum"), meta


def corr_cruzada(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """Correlação de Pearson entre todas as colunas de a e de b, nos instantes comuns (NaN → média da coluna)."""
    idx = a.index.intersection(b.index)
    A, B = a.loc[idx], b.loc[idx]
    A = (A - A.mean()) / A.std(ddof=0)
    B = (B - B.mean()) / B.std(ddof=0)
    A, B = A.fillna(0.0), B.fillna(0.0)
    return pd.DataFrame(A.values.T @ B.values / len(idx), index=A.columns, columns=B.columns)


def main() -> int:
    linhas, metas = [], []
    for mes in MESES:
        p, (r, meta) = pdp_mes(mes), ref_mes(mes)
        metas.append(meta)
        c = corr_cruzada(p, r)
        melhor = c.idxmax(axis=1)
        noite = p.between_time("21:00", "04:30")
        linhas.append(pd.DataFrame({
            "cod_usinapdp": c.index, "mes": mes, "id_ons": melhor.values, "corr": c.max(axis=1).values,
            "frac_noturna": (noite.sum() / p.sum()).reindex(c.index).values,
            "prev_mwh": (p.sum() * 0.5).reindex(c.index).values}))
        log.info("%s: %d códigos PDP × %d unidades; correlação mediana %.3f", mes, p.shape[1], r.shape[1],
                 float(np.nanmedian(c.max(axis=1))))
    m = pd.concat(linhas, ignore_index=True)
    meta = pd.concat(metas).drop_duplicates("id_ons")
    m = m.merge(meta, on="id_ons", how="left")
    # um código → a (fonte, subsistema) com maior correlação somada entre os meses
    voto = (m[m["corr"] >= CORR_MIN].groupby(["cod_usinapdp", "fonte", "id_subsistema"])
            .agg(corr=("corr", "mean"), n_meses=("mes", "size"), frac_noturna=("frac_noturna", "mean"),
                 prev_mwh=("prev_mwh", "sum")).reset_index()
            .assign(score=lambda x: x["corr"] * x.n_meses)
            .sort_values("score", ascending=False).drop_duplicates("cod_usinapdp"))
    todos = m.cod_usinapdp.unique()
    log.info("códigos PDP nos meses de amostra: %d; mapeados (corr ≥ %.1f): %d", len(todos), CORR_MIN, len(voto))
    sem = m[~m.cod_usinapdp.isin(voto.cod_usinapdp)]
    log.info("previsão sem mapeamento: %.2f%% da energia", 100 * sem.prev_mwh.sum() / m.prev_mwh.sum())
    incoer = voto[((voto.fonte == "UFV") & (voto.frac_noturna > 0.02)) | ((voto.fonte == "EOL") & (voto.frac_noturna < 0.05))]
    log.info("incoerências fonte × perfil noturno: %d códigos (%.2f%% da energia)\n%s", len(incoer),
             100 * incoer.prev_mwh.sum() / voto.prev_mwh.sum(), incoer.head(15).to_string())
    log.info("energia prevista por fonte × subsistema (meses de amostra):\n%s",
             voto.groupby(["fonte", "id_subsistema"]).prev_mwh.sum().div(1e3).round(0).to_string())
    voto.drop(columns="score").to_parquet(CLEAN / "modelagem" / "h5_mapa_usinas_pdp.parquet", index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
