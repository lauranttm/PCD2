"""H5, passo 1: quando o ONS publica o arquivo programacao_x_previsao de D, e se ele é revisado depois.

Motivação (08/10/2026): o arquivo de D traz `val_previsao` (usado na H1) e `val_programado` (proibido até
aqui). Se `val_programado` estiver disponível antes do limite de emissão (23h30 de D−1), ele é informação
ex-ante legítima e vira o baseline a bater ("corte previsto = previsão − programado").

Limitação: o bucket do ONS não tem versionamento (VersionId = null). O S3 só informa a ÚLTIMA gravação de
cada arquivo. A hora da primeira publicação só é observável nos arquivos nunca reescritos. As revisões são
detectadas cruzando com o manifesto da coleta de 30/09 (data_raw/_manifest.csv) e comparando o conteúdo.

Saídas (data_clean/eda/):
  h5_publicacao_s3.csv         um arquivo por D: last_modified (BRT), horas relativas à 0h de D, flags
  h5_publicacao_resumo.csv     distribuição da hora de publicação por ano
  h5_revisoes_conteudo.csv     arquivos reescritos depois de 30/09: diferença de previsão/programado

Uso:
  .venv/bin/python src/h5_publicacao_programado.py
"""
from __future__ import annotations

import io
import re
import urllib.parse
import urllib.request

import numpy as np
import pandas as pd

from comum import EDA, RAW, setup_logging

log = setup_logging("h5_publicacao_programado")
BUCKET = "https://ons-aws-prod-opendata.s3.amazonaws.com"
PREFIXO = "dataset/programacao_x_previsao/PROGRAMACAO_X_PREVISAO_"
LIMITE_EMISSAO_H = -0.5  # 23h30 de D−1, em horas relativas à 0h de D
JANELA_ORIGINAL_H = 24.0  # gravação até a 0h de D+1 conta como "publicação original"
TZ = "America/Sao_Paulo"


def listar_s3() -> pd.DataFrame:
    linhas, token = [], None
    while True:
        url = f"{BUCKET}/?list-type=2&prefix={PREFIXO}"
        if token:
            url += "&continuation-token=" + urllib.parse.quote(token)
        xml = urllib.request.urlopen(url, timeout=60).read().decode()
        for chave, lm, tam in re.findall(
                r"<Key>([^<]+)</Key><LastModified>([^<]+)</LastModified>.*?<Size>(\d+)</Size>", xml):
            if chave.endswith(".parquet"):
                linhas.append((chave.rsplit("/", 1)[-1], lm, int(tam)))
        m = re.search(r"<NextContinuationToken>([^<]+)<", xml)
        if not m:
            break
        token = m.group(1)
    df = pd.DataFrame(linhas, columns=["arquivo", "lm_utc", "bytes_s3"])
    df["data"] = pd.to_datetime(df.arquivo.str.extract(r"(\d{4}_\d{2}_\d{2})")[0], format="%Y_%m_%d")
    df["lm_brt"] = pd.to_datetime(df.lm_utc).dt.tz_convert(TZ).dt.tz_localize(None)
    df["h_rel_D"] = (df.lm_brt - df.data).dt.total_seconds() / 3600
    return df.sort_values("data").reset_index(drop=True)


def cruzar_manifesto(df: pd.DataFrame) -> pd.DataFrame:
    m = pd.read_csv(RAW / "_manifest.csv")
    m = m[(m.dataset == "programacao_x_previsao") & m.arquivo.str.endswith(".parquet")].copy()
    m["arquivo"] = m.arquivo.str.rsplit("/", n=1).str[-1]
    m["lm_manifesto_brt"] = (pd.to_datetime(m.last_modified_remoto, format="%a, %d %b %Y %H:%M:%S GMT")
                             .dt.tz_localize("UTC").dt.tz_convert(TZ).dt.tz_localize(None))
    df = df.merge(m[["arquivo", "lm_manifesto_brt", "sha256"]], on="arquivo", how="left")
    df["reescrito_desde_30_09"] = df.lm_manifesto_brt.notna() & (df.lm_brt > df.lm_manifesto_brt)
    df["original"] = df.h_rel_D <= JANELA_ORIGINAL_H
    df["ate_limite"] = df.h_rel_D <= LIMITE_EMISSAO_H
    return df


def resumo(df: pd.DataFrame) -> pd.DataFrame:
    o = df[df.original]
    q = lambda s, p: s.quantile(p)  # noqa: E731
    r = o.groupby(o.data.dt.year).h_rel_D.agg(
        n="size", p10=lambda s: q(s, .1), mediana="median", p90=lambda s: q(s, .9), max="max",
        frac_ate_20h=lambda s: (s <= -4).mean(), frac_ate_22h=lambda s: (s <= -2).mean(),
        frac_ate_23h30=lambda s: (s <= LIMITE_EMISSAO_H).mean(), frac_apos_0h_D=lambda s: (s > 0).mean())
    r.loc["total"] = [len(o), q(o.h_rel_D, .1), o.h_rel_D.median(), q(o.h_rel_D, .9), o.h_rel_D.max(),
                      (o.h_rel_D <= -4).mean(), (o.h_rel_D <= -2).mean(),
                      (o.h_rel_D <= LIMITE_EMISSAO_H).mean(), (o.h_rel_D > 0).mean()]
    r["n_reescritos_>24h"] = df[~df.original].groupby(df.data.dt.year).size().reindex(r.index[:-1]).tolist() \
        + [int((~df.original).sum())]
    return r


def comparar_conteudo(df: pd.DataFrame) -> pd.DataFrame:
    """Baixa a versão atual dos arquivos reescritos desde 30/09 e compara com a cópia local."""
    rees = df[df.reescrito_desde_30_09]
    log.info("arquivos reescritos desde a coleta de 30/09: %d", len(rees))
    linhas = []
    for _, r in rees.iterrows():
        novo = pd.read_parquet(io.BytesIO(urllib.request.urlopen(
            f"{BUCKET}/{PREFIXO.rsplit('/', 1)[0]}/{r.arquivo}", timeout=120).read()))
        velho = pd.read_parquet(RAW / "programacao_x_previsao" / r.arquivo)
        chave = ["num_patamar", "cod_usinapdp"]
        j = velho.merge(novo, on=chave, how="outer", suffixes=("_v", "_n"), indicator=True)
        lin = {"data": r.data, "lm_antes": r.lm_manifesto_brt, "lm_agora": r.lm_brt,
               "linhas_so_antes": int((j._merge == "left_only").sum()),
               "linhas_so_agora": int((j._merge == "right_only").sum())}
        for c in ("val_previsao", "val_programado"):
            a, b = j[f"{c}_v"].astype(float), j[f"{c}_n"].astype(float)
            # MW médios em meia hora → MWh = soma × 0,5
            lin[f"{c}_mwh_antes"] = a.sum() * 0.5
            lin[f"{c}_mwh_agora"] = b.sum() * 0.5
            lin[f"{c}_celulas_alteradas"] = int((~np.isclose(a.fillna(-1), b.fillna(-1))).sum())
        linhas.append(lin)
    return pd.DataFrame(linhas)


def main() -> int:
    df = cruzar_manifesto(listar_s3())
    log.info("arquivos no S3: %d (%s a %s)", len(df), df.data.min().date(), df.data.max().date())
    df.to_csv(EDA / "h5_publicacao_s3.csv", index=False)
    r = resumo(df)
    r.to_csv(EDA / "h5_publicacao_resumo.csv")
    log.info("hora da publicação ORIGINAL (h relativas à 0h de D; −0,5 = 23h30 de D−1):\n%s",
             r.round(2).to_string())
    rev = comparar_conteudo(df)
    rev.to_csv(EDA / "h5_revisoes_conteudo.csv", index=False)
    if len(rev):
        log.info("revisões de conteúdo:\n%s", rev.round(1).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
