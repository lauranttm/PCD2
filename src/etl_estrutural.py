"""ETL de CENÁRIOS ESTRUTURAIS (sabatina do Advogado do Diabo, 25/09/2026).

Fontes (todas com a DATA DE PUBLICAÇÃO registrada — só podem condicionar cortes posteriores a ela):
  PDE 2034 (EPE)   Painel de Consolidação, dados abertos (xlsx): capacidade instalada por fonte, SIN,
                   2024–2034, centralizada × GD. Painel lançado em abr/2025 -> vale para cortes ≥ 2025-05-01.
  PAR/PEL 2024 (ONS, ciclo 2025–2029)  FNESE (recebimento SE/CO a partir de N/NE) na PONTA:
                   15.600 MW (jan/2025) -> 20.500 MW (dez/2029). Divulgado em jan/2025 -> cortes ≥ 2025-02-01.
  PAR/PEL 2025 (ONS, ciclo 2026–2030)  N/NE -> SE/CO: 18.500 MW (jan/2026) -> 23.000 MW (jan/2030).
                   Posterior a TODOS os cortes OOD: registrado só para projeção prospectiva.
Os limites do PAR/PEL são de PONTA/NOTURNO, não do meio-dia (quando o ENE acontece) — por isso o
modelo usa o TETO EMPÍRICO (p99 da exportação passada) e o PAR/PEL entra como TAXA DE CRESCIMENTO.

Saídas: data_raw/estrutural/pde2034_capacidade.parquet, parpel_fnese.parquet, fontes.json
"""
from __future__ import annotations

import json
import sys

import pandas as pd
import requests

from comum import RAW, setup_logging

log = setup_logging("etl_estrutural")
DEST = RAW / "estrutural"
URL_PDE = ("https://www.epe.gov.br/sites-pt/publicacoes-dados-abertos/dados-abertos/Documents/"
           "Painel%20de%20Consolidacao%20PDE2034_Dados%20Abertos.xlsx")
PARPEL = [  # (ciclo, publicado_em, data de referência, MW, período, fonte)
    ("PAR/PEL 2024", "2025-01-15", "2025-01-01", 15600, "ponta",
     "https://www.ons.org.br/paginas/energia-no-futuro/suprimento-eletrico/parpel2024/sumario-executivo/index.html"),
    ("PAR/PEL 2024", "2025-01-15", "2029-12-01", 20500, "ponta",
     "https://www.ons.org.br/paginas/energia-no-futuro/suprimento-eletrico/parpel2024/sumario-executivo/index.html"),
    ("PAR/PEL 2025", "2026-01-15", "2026-01-01", 18500, "noturno/ponta",
     "https://www.ons.org.br/Paginas/energia-no-futuro/suprimento-eletrico/parpel2025/sumario-executivo/index.aspx"),
    ("PAR/PEL 2025", "2026-01-15", "2030-01-01", 23000, "noturno/ponta",
     "https://www.ons.org.br/Paginas/energia-no-futuro/suprimento-eletrico/parpel2025/sumario-executivo/index.aspx"),
]


def pde() -> pd.DataFrame:
    dst = DEST / "PDE2034_painel_dados_abertos.xlsx"
    if not dst.exists():
        r = requests.get(URL_PDE, timeout=120, headers={"User-Agent": "Mozilla/5.0 PCD2-USP"})
        r.raise_for_status()
        dst.write_bytes(r.content)
    c = pd.read_excel(dst, sheet_name="Capacidade instalada total")
    c.columns = ["ano", "fonte", "segmento", "capacidade_gw"]
    c = c.dropna(subset=["ano"]).assign(ano=lambda x: x.ano.astype(int), fonte=lambda x: x.fonte.str.strip().str.upper(),
                                        segmento=lambda x: x.segmento.str.strip())
    c["versao"], c["publicado_em"] = "PDE 2034", "2025-04-25"
    log.info("PDE 2034: %d linhas; fontes %s; segmentos %s", len(c), sorted(c.fonte.unique()), sorted(c.segmento.unique()))
    return c


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    p = pde()
    p.to_parquet(DEST / "pde2034_capacidade.parquet", index=False)
    f = pd.DataFrame(PARPEL, columns=["ciclo", "publicado_em", "data_ref", "fnese_mw", "periodo", "url"])
    f.to_parquet(DEST / "parpel_fnese.parquet", index=False)
    (DEST / "fontes.json").write_text(json.dumps({"PDE 2034": URL_PDE, "PAR/PEL": sorted({x[-1] for x in PARPEL})}, indent=2))
    sel = p[p.fonte.isin(["EÓLICA", "SOLAR", "SOLAR FOTOVOLTAICA"]) | p.fonte.str.contains("SOLAR|EÓLICA")]
    log.info("PDE 2034 — eólica/solar (GW):\n%s", sel.pivot_table(index="ano", columns=["fonte", "segmento"], values="capacidade_gw").round(1).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
