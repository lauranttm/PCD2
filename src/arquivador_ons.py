"""Arquivador diário dos insumos do ONS (plano pós-auditoria: P2/P3 e a janela prospectiva).

Por quê: o ONS republica arquivos (A1: a paridade falhou por revisão de dados entre safras). Para avaliar a
janela prospectiva (2026-10-16 → 2027-04-15) com o que existia de fato na véspera, cada insumo é guardado com
a data e a hora da coleta. Uma cópia nova só é gravada quando o conteúdo muda (sha256); toda checagem vai para o
manifesto, inclusive "inalterado", "ausente" (404) e "erro".

Insumos (D = amanhã, no horário de Brasília):
  S3 público do ONS  previsão × programado (D e hoje), PDO programacao_diaria (D e hoje), balanço DESSEM detalhe (D),
                     restrição eólica e solar do mês corrente (e do anterior até o dia 3), EAR do ano corrente
  API de carga       carga programada de D e carga verificada de ontem e hoje (N, NE, S, SECO), em JSON

Saídas: <ARQUIVO>/<AAAA-MM-DD>/<HHMM>/<arquivo> e <ARQUIVO>/manifesto.csv (append-only).
Configuração: PCD2_ARQUIVO (padrão ./arquivo_ons, fora do git).

Uso (cron às 21h00, 23h35 e 08h00 de Brasília):
  .venv/bin/python src/arquivador_ons.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("America/Sao_Paulo")
ROOT = Path(__file__).resolve().parents[1]
ARQ = Path(os.environ.get("PCD2_ARQUIVO", ROOT / "arquivo_ons"))
S3 = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset"
API_PROG = "https://apicarga.ons.org.br/prd/cargaprogramada"
API_VERIF = "https://apicarga.ons.org.br/prd/cargaverificada"
AREAS = ("N", "NE", "S", "SECO")
CAMPOS = ["coletado_em", "chave", "url", "status", "sha256", "bytes", "last_modified", "caminho"]


def itens_s3(agora: datetime) -> list[tuple[str, str]]:
    hoje = agora.date()
    d = hoje + timedelta(days=1)
    meses = {hoje.strftime("%Y_%m")}
    if hoje.day <= 3:
        meses.add((hoje.replace(day=1) - timedelta(days=1)).strftime("%Y_%m"))
    it = []
    for dia in (d, hoje):
        it += [(f"PROGRAMACAO_X_PREVISAO_{dia:%Y_%m_%d}.parquet", f"{S3}/programacao_x_previsao/PROGRAMACAO_X_PREVISAO_{dia:%Y_%m_%d}.parquet"),
               (f"PROGRAMACAO_DIARIA_{dia:%Y_%m_%d}.parquet", f"{S3}/programacao_diaria/PROGRAMACAO_DIARIA_{dia:%Y_%m_%d}.parquet")]
    it.append((f"BALANCO_DESSEM_DETALHE_{d:%Y_%m_%d}.parquet", f"{S3}/balanco_dessem_detalhe/BALANCO_DESSEM_DETALHE_{d:%Y_%m_%d}.parquet"))
    for m in sorted(meses):
        it += [(f"RESTRICAO_COFF_EOLICA_{m}.parquet", f"{S3}/restricao_coff_eolica_tm/RESTRICAO_COFF_EOLICA_{m}.parquet"),
               (f"RESTRICAO_COFF_FOTOVOLTAICA_{m}.parquet", f"{S3}/restricao_coff_fotovoltaica_tm/RESTRICAO_COFF_FOTOVOLTAICA_{m}.parquet")]
    it.append((f"EAR_DIARIO_SUBSISTEMA_{hoje:%Y}.parquet", f"{S3}/ear_subsistema_di/EAR_DIARIO_SUBSISTEMA_{hoje:%Y}.parquet"))
    return it


def itens_api(agora: datetime) -> list[tuple[str, str, dict]]:
    hoje = agora.date()
    d = hoje + timedelta(days=1)
    it = [(f"CARGA_PROGRAMADA_{d:%Y_%m_%d}_{a}.json", API_PROG, {"dat_inicio": d, "dat_fim": d, "cod_areacarga": a}) for a in AREAS]
    for dia in (hoje - timedelta(days=1), hoje):
        it += [(f"CARGA_VERIFICADA_{dia:%Y_%m_%d}_{a}.json", API_VERIF, {"dat_inicio": dia, "dat_fim": dia, "cod_areacarga": a}) for a in AREAS]
    return it


def ultimo_sha(manifesto: list[dict], chave: str) -> str | None:
    for r in reversed(manifesto):
        if r["chave"] == chave and r["status"] == "novo":
            return r["sha256"]
    return None


def guardar(chave: str, conteudo: bytes, lm: str, url: str, pasta: Path, anteriores: list[dict], agora: datetime) -> dict:
    sha = hashlib.sha256(conteudo).hexdigest()
    reg = {"coletado_em": agora.isoformat(timespec="seconds"), "chave": chave, "url": url, "sha256": sha,
           "bytes": len(conteudo), "last_modified": lm, "caminho": ""}
    if ultimo_sha(anteriores, chave) == sha:
        return reg | {"status": "inalterado"}
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / chave
    tmp = destino.with_suffix(destino.suffix + ".part")
    tmp.write_bytes(conteudo)
    tmp.rename(destino)
    return reg | {"status": "novo", "caminho": str(destino.relative_to(ARQ))}


def main() -> int:
    agora = datetime.now(TZ)
    pasta = ARQ / f"{agora:%Y-%m-%d}" / f"{agora:%H%M}"
    man = ARQ / "manifesto.csv"
    anteriores = list(csv.DictReader(man.open())) if man.exists() else []
    s = requests.Session()
    regs = []
    for chave, url in itens_s3(agora):
        try:
            r = s.get(url, timeout=120)
            if r.status_code == 404:
                regs.append({"coletado_em": agora.isoformat(timespec="seconds"), "chave": chave, "url": url, "status": "ausente"})
                continue
            r.raise_for_status()
            regs.append(guardar(chave, r.content, r.headers.get("Last-Modified", ""), url, pasta, anteriores + regs, agora))
        except requests.RequestException as e:
            regs.append({"coletado_em": agora.isoformat(timespec="seconds"), "chave": chave, "url": url, "status": f"erro: {e}"[:200]})
    for chave, url, params in itens_api(agora):
        try:
            r = s.get(url, params=params, timeout=120)
            r.raise_for_status()
            dados = r.json()
            if not dados:
                regs.append({"coletado_em": agora.isoformat(timespec="seconds"), "chave": chave, "url": url, "status": "ausente"})
                continue
            conteudo = json.dumps(dados, ensure_ascii=False, sort_keys=True).encode()
            regs.append(guardar(chave, conteudo, "", url, pasta, anteriores + regs, agora))
        except (requests.RequestException, ValueError) as e:
            regs.append({"coletado_em": agora.isoformat(timespec="seconds"), "chave": chave, "url": url, "status": f"erro: {e}"[:200]})
    ARQ.mkdir(parents=True, exist_ok=True)
    novo_arquivo = not man.exists()
    with man.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        if novo_arquivo:
            w.writeheader()
        for r in regs:
            w.writerow({k: r.get(k, "") for k in CAMPOS})
    resumo = {}
    for r in regs:
        k = r["status"].split(":")[0]
        resumo[k] = resumo.get(k, 0) + 1
    print(f"{agora:%Y-%m-%d %H:%M} arquivador: {resumo}")
    return 0 if not any(r["status"].startswith("erro") for r in regs) else 1


if __name__ == "__main__":
    sys.exit(main())
