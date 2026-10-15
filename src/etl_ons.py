"""ETL de aquisição — Dados Abertos ONS (projeto curtailment).

Baixa para data_raw/ as bases necessárias ao projeto, cobrindo out/2021–set/2026:
  - restricao_coff_eolica_usi          (restrição constrained-off eólica, semi-horária, por conjunto/usina)
  - restricao_coff_fotovoltaica        (idem FV — só existe a partir de 2024-04 na fonte)
  - restricao_coff_eolica_detail       (detalhamento por usina dentro dos conjuntos)
  - restricao_coff_fotovoltaica_detail (idem FV)
  - capacidade-geracao                 (cadastro de usinas, arquivo único)
  - balanco-energia-subsistema         (horário, arquivos anuais)
  - ear-diario-por-subsistema          (diário, arquivos anuais)

Decisões de projeto:
  * As URLs vêm da API CKAN (package_show), sem nada fixo no código: se o ONS
    adicionar ou renomear um recurso, o script acompanha.
  * Parquet é o formato preferido (tipado e compacto). Se o parquet de um período
    não existir ou vier corrompido, usa o CSV do mesmo período como fallback.
  * O download é idempotente: pula o arquivo se o tamanho local for igual ao
    Content-Length remoto. A escrita vai para um .part e depois recebe um rename
    atômico, para que um arquivo truncado nunca pareça válido.
  * O manifesto (data_raw/_manifest.csv) registra sha256, bytes, Last-Modified
    remoto e o schema de cada arquivo. O ONS republica meses antigos (vimos isso
    em set/2026), então é preciso saber de que "safra" é cada arquivo.
  * As versões históricas dos dicionários de dados vêm da Wayback Machine, como
    evidência de mudanças metodológicas (ex.: descrição do GNRa em set/2026).

Uso:  .venv/bin/python src/etl_ons.py [--datasets a,b] [--workers 4] [--no-wayback]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from comum import FIM_JANELA

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(os.environ.get("PCD2_RAW", ROOT / "data_raw"))  # produção: diretório próprio
LOG_DIR = RAW / "_logs"
MANIFEST = RAW / "_manifest.csv"
CKAN = "https://dados.ons.org.br/api/3/action/package_show?id={}"

_ULT = FIM_JANELA - pd.Timedelta(days=1)
INICIO, FIM = (2021, 10), (_ULT.year, _ULT.month)  # janela do projeto (inclusiva); acompanha comum.FIM_JANELA

# dataset CKAN -> pasta de destino. A pasta da FV reaproveita o diretório já existente.
DATASETS = {
    "restricao_coff_eolica_usi": "restricao_coff_eolica",
    "restricao_coff_fotovoltaica": "Dados_Restricao_Operação_ConstrainedOff_Usinas_Fotovoltaicas",
    "restricao_coff_eolica_detail": "restricao_coff_eolica_detail",
    "restricao_coff_fotovoltaica_detail": "restricao_coff_fotovoltaica_detail",
    "capacidade-geracao": "capacidade_geracao",
    "balanco-energia-subsistema": "balanco_energia_subsistema",
    "ear-diario-por-subsistema": "ear_diario_subsistema",
    "linha-transmissao": "linha_transmissao",  # topologia: capacidade de interligação (exógena)
    # sabatina causal (25/09/2026): hidrologia, custo térmico e preço-sombra
    "ena-diario-por-subsistema": "ena_diario_subsistema",
    "energia-vertida-turbinavel": "energia_vertida_turbinavel",
    "cvu-usitermica": "cvu_usitermica",
    "cmo-semi-horario": "cmo_semihorario",
    # H1 (30/09/2026): previsão ONS de geração eólica/solar por usina, feita em D−1 (usar SÓ val_previsao)
    "programacao_x_previsao": "programacao_x_previsao",
}

log = logging.getLogger("etl_ons")


def setup_logging() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"etl_ons_{datetime.now():%Y%m%d_%H%M%S}.log"
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%H:%M:%S")
    for h in (logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)
    return path


def make_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=6, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET", "HEAD"), raise_on_status=False)
    s.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    s.headers["User-Agent"] = "PCD2-USP-curtailment-etl/1.0 (pesquisa academica)"
    return s


# --------------------------------------------------------------------------- seleção

def periodo(nome: str) -> tuple[int, int | None] | None:
    """Extrai (ano, mês) de 'X_2024_05.parquet', (ano, None) de 'X_2024.parquet' ou (ano, mês, dia) de
    'X_2024_10_01.parquet' (bases diárias da programação)."""
    m = re.search(r"_(20\d{2})(?:_(\d{2}))?(?:_(\d{2}))?\.(?:parquet|csv|xlsx)$", nome, re.I)
    if not m:
        return None
    base = int(m.group(1)), (int(m.group(2)) if m.group(2) else None)
    return base + (int(m.group(3)),) if m.group(3) else base


def na_janela(p: tuple[int, int | None]) -> bool:
    ano, mes = p[:2]
    if mes is None:  # arquivo anual: basta interseção com a janela
        return INICIO[0] <= ano <= FIM[0]
    return INICIO <= (ano, mes) <= FIM


@dataclass
class Alvo:
    dataset: str
    url: str
    fallback: str | None
    destino: Path


def listar_alvos(sess: requests.Session, ds: str) -> list[Alvo]:
    r = sess.get(CKAN.format(ds), timeout=60)
    r.raise_for_status()
    res = r.json()["result"]["resources"]
    pasta = RAW / DATASETS[ds]
    urls = [x["url"] for x in res]
    alvos: list[Alvo] = []

    # dicionários de dados (json + pdf) — sempre
    for u in urls:
        if "dicionario" in u.lower():
            alvos.append(Alvo(ds, u, None, pasta / Path(u).name))

    dados = [u for u in urls if "dicionario" not in u.lower()]
    periodicos = {u: periodo(Path(u).name) for u in dados}
    if not any(periodicos.values()):  # base de arquivo único (capacidade-geracao)
        pq_ = [u for u in dados if u.endswith(".parquet")]
        csv_ = [u for u in dados if u.endswith(".csv")]
        if pq_:
            alvos.append(Alvo(ds, pq_[0], csv_[0] if csv_ else None, pasta / Path(pq_[0]).name))
        return alvos

    por_periodo: dict[tuple, dict[str, str]] = {}
    for u, p in periodicos.items():
        if p and na_janela(p):
            por_periodo.setdefault(p, {})[Path(u).suffix.lower()] = u
    for p in sorted(por_periodo):
        fmts = por_periodo[p]
        principal = fmts.get(".parquet") or fmts.get(".csv")
        if not principal:
            log.warning("%s %s: sem parquet/csv (formatos: %s)", ds, p, list(fmts))
            continue
        fb = fmts.get(".csv") if principal.endswith(".parquet") else None
        alvos.append(Alvo(ds, principal, fb, pasta / Path(principal).name))
    return alvos


# --------------------------------------------------------------------------- download

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def validar(path: Path) -> dict:
    """Confere se o arquivo abre e extrai o schema. Lança exceção se estiver corrompido."""
    if path.suffix == ".parquet":
        md = pq.read_metadata(path)
        return {"linhas": md.num_rows, "n_colunas": md.num_columns,
                "colunas": "|".join(md.schema.names)}
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", errors="replace") as f:
            head = f.readline()
            n = sum(1 for _ in f)
        cols = head.strip().split(";")
        if len(cols) < 2:
            raise ValueError(f"CSV com cabeçalho inesperado: {head[:120]!r}")
        return {"linhas": n, "n_colunas": len(cols), "colunas": "|".join(cols)}
    return {"linhas": None, "n_colunas": None, "colunas": None}


def baixar(sess: requests.Session, url: str, destino: Path) -> dict:
    destino.parent.mkdir(parents=True, exist_ok=True)
    head = sess.head(url, timeout=60, allow_redirects=True)
    if head.status_code != 200:
        raise FileNotFoundError(f"HTTP {head.status_code} em {url}")
    remoto = int(head.headers.get("Content-Length", -1))
    last_mod = head.headers.get("Last-Modified", "")

    if destino.exists() and destino.stat().st_size == remoto:
        status = "ja_existia"
    else:
        tmp = destino.with_suffix(destino.suffix + ".part")
        with sess.get(url, stream=True, timeout=(30, 300)) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        if remoto >= 0 and tmp.stat().st_size != remoto:
            tmp.unlink(missing_ok=True)
            raise IOError(f"tamanho divergente: {tmp.stat().st_size} != {remoto}")
        tmp.replace(destino)
        status = "baixado"
    return {"status": status, "bytes": destino.stat().st_size, "last_modified_remoto": last_mod}


def processar(sess: requests.Session, a: Alvo) -> dict:
    reg = {"dataset": a.dataset, "arquivo": str(a.destino.relative_to(RAW)), "url": a.url}
    for tentativa, url in enumerate(filter(None, (a.url, a.fallback))):
        destino = a.destino if tentativa == 0 else a.destino.with_suffix(Path(url).suffix)
        try:
            info = baixar(sess, url, destino)
            info.update(validar(destino))
            info.update(sha256=sha256(destino), arquivo=str(destino.relative_to(RAW)), url=url,
                        coletado_em=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        erro="", usou_fallback=tentativa > 0)
            reg.update(info)
            log.info("%-10s %-70s %9s B  %s linhas", info["status"], reg["arquivo"],
                     info["bytes"], info["linhas"])
            return reg
        except Exception as e:  # noqa: BLE001 — registrar e tentar fallback
            log.error("falha em %s: %s", url, e)
            reg["erro"] = f"{type(e).__name__}: {e}"
    reg["status"] = "FALHOU"
    return reg


# --------------------------------------------------------------------------- wayback

def versoes_dicionario(sess: requests.Session, url: str, destino_dir: Path) -> list[dict]:
    """Baixa todas as versões distintas (por digest) de um dicionário arquivadas na Wayback."""
    cdx = ("https://web.archive.org/cdx/search/cdx?url={}&output=json"
           "&fl=timestamp,digest,statuscode&filter=statuscode:200&collapse=digest").format(url)
    try:
        rows = sess.get(cdx, timeout=90).json()[1:]
    except Exception as e:  # noqa: BLE001
        log.warning("wayback indisponível p/ %s: %s", url, e)
        return []
    out = []
    destino_dir.mkdir(parents=True, exist_ok=True)
    for ts, digest, _ in rows:
        dst = destino_dir / f"{ts}_{Path(url).name}"
        if not dst.exists():
            r = sess.get(f"https://web.archive.org/web/{ts}id_/{url}", timeout=90)
            if r.status_code != 200:
                log.warning("wayback %s %s: HTTP %s", ts, url, r.status_code)
                continue
            dst.write_bytes(r.content)
        out.append({"timestamp": ts, "digest": digest, "arquivo": str(dst.relative_to(RAW))})
    log.info("wayback: %d versão(ões) distinta(s) de %s", len(out), Path(url).name)
    return out


# --------------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", default=",".join(DATASETS))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--no-wayback", action="store_true")
    ap.add_argument("--desde", help="AAAA-MM: só revalida arquivos desse mês em diante (atualização diária)")
    args = ap.parse_args()

    logpath = setup_logging()
    log.info("janela %s–%s | log em %s", INICIO, FIM, logpath)  # RAW pode ficar fora do repositório (produção)
    sess = make_session()

    alvos: list[Alvo] = []
    for ds in args.datasets.split(","):
        try:
            a = listar_alvos(sess, ds)
            log.info("%-36s %3d arquivos na janela", ds, len(a))
            alvos += a
        except Exception as e:  # noqa: BLE001
            log.error("CKAN falhou para %s: %s", ds, e)

    if args.desde:
        ano0, mes0 = map(int, args.desde.split("-"))

        def recente(a: Alvo) -> bool:
            p = periodo(Path(a.url).name)
            if p is None:  # dicionários e bases de arquivo único (capacidade-geracao)
                return True
            return p[0] > ano0 or (p[0] == ano0 and (p[1] is None or p[1] >= mes0))
        alvos = [a for a in alvos if recente(a)]
        log.info("--desde %s: %d arquivos a revalidar", args.desde, len(alvos))

    t0 = time.time()
    regs = []
    with ThreadPoolExecutor(args.workers) as ex:
        for fut in as_completed([ex.submit(processar, sess, a) for a in alvos]):
            regs.append(fut.result())

    campos = ["dataset", "arquivo", "status", "bytes", "linhas", "n_colunas", "sha256",
              "last_modified_remoto", "coletado_em", "usou_fallback", "erro", "url", "colunas"]
    # Upsert no manifesto: rodar um subconjunto de datasets NÃO pode apagar a proveniência dos
    # demais (bug da versão 1.0, que reescrevia o arquivo só com os datasets da execução).
    antigos: dict[str, dict] = {}
    if MANIFEST.exists():
        with MANIFEST.open(encoding="utf-8") as f:
            antigos = {r["arquivo"]: r for r in csv.DictReader(f)}
    antigos.update({r["arquivo"]: r for r in regs})
    todos = sorted(antigos.values(), key=lambda r: (r["dataset"], r["arquivo"]))
    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(todos)
    log.info("manifesto: %d arquivos (%d atualizados nesta execução)", len(todos), len(regs))

    if not args.no_wayback:
        wb = []
        for ds in ("restricao_coff_eolica_usi", "restricao_coff_fotovoltaica",
                   "restricao_coff_eolica_detail", "restricao_coff_fotovoltaica_detail"):
            for r in regs:
                if r["dataset"] == ds and r["arquivo"].endswith(".json"):
                    for v in versoes_dicionario(sess, r["url"], RAW / DATASETS[ds] / "_dicionario_versoes"):
                        wb.append({"dataset": ds, **v})
        with (RAW / "_dicionarios_wayback.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, ["dataset", "timestamp", "digest", "arquivo"])
            w.writeheader()
            w.writerows(wb)

    falhas = [r for r in regs if r["status"] == "FALHOU"]
    log.info("fim em %.0fs | %d arquivos | %d baixados | %d já existiam | %d FALHAS",
             time.time() - t0, len(regs), sum(r["status"] == "baixado" for r in regs),
             sum(r["status"] == "ja_existia" for r in regs), len(falhas))
    for r in falhas:
        log.error("FALHA: %s — %s", r["arquivo"], r["erro"])
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
