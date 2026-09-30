---
tags: [fase2, etl, proveniencia]
data: 2026-09-22
script: src/etl_ons.py
---
# Fase 2: Aquisição (ETL)

## Como rodar
```bash
.venv/bin/python src/etl_ons.py --workers 6            # tudo
.venv/bin/python src/etl_ons.py --datasets capacidade-geracao --no-wayback
```
O script é idempotente e pode ser rodado de novo sem risco. O log fica em `data_raw/_logs/` e o manifesto em `data_raw/_manifest.csv`.

## Decisões de engenharia (e por quê)
| Decisão | Justificativa |
|---|---|
| URLs obtidas via API CKAN (`package_show`), sem nada fixo no código | Resiste a recursos novos ou renomeados pelo ONS |
| Parquet como formato principal, CSV como fallback | Tipado e ~5× menor. O fallback não precisou ser usado nenhuma vez. |
| Pula o arquivo se o tamanho local for igual ao `Content-Length` remoto | Idempotência sem baixar de novo cerca de 1 GB |
| Escrita em `.part` com rename atômico | Um arquivo truncado nunca parece válido |
| Retry com backoff exponencial (6 tentativas; 429 e 5xx) | O S3 do ONS oscila |
| Validação pós-download (`pq.read_metadata`) | Detecta parquet corrompido antes das próximas fases |
| **Manifesto com sha256 e `Last-Modified` remoto** | O ONS **republica meses antigos**. Sem registrar a safra, a análise não é reprodutível. |
| Versões históricas dos dicionários via Wayback | Evidência documental de mudança metodológica, ver [[Quebras metodológicas ONS]] |

## Resultado (execução de 22/09/2026, 204 s, 0 falhas)
| Base (CKAN) | Pasta | Arquivos | Linhas | Cobertura | Safra (`Last-Modified`) |
|---|---|---|---|---|---|
| `restricao_coff_eolica_usi` | `restricao_coff_eolica/` | 60 | 13.081.584 | 2021-10 → 2026-09-21 | 60/60 em set/2026 |
| `restricao_coff_fotovoltaica` | `Dados_Restricao_…Fotovoltaicas/` | 30 | 2.938.320 | 2024-04 → 2026-09-21 | 22 em set/2026 · **8 em fev/2025** |
| `restricao_coff_eolica_detail` | `restricao_coff_eolica_detail/` | 60 | 79.811.334 | 2021-10 → 2026-09 | 60/60 em set/2026 |
| `restricao_coff_fotovoltaica_detail` | `restricao_coff_fotovoltaica_detail/` | 30 | 19.629.176 | 2024-04 → 2026-09 | 22 em set/2026 · **8 em fev/2025** |
| `capacidade-geracao` | `capacidade_geracao/` | 1 | 5.686 (unidades geradoras) | snapshot de 22/09/2026 | set/2026 |
| `balanco-energia-subsistema` | `balanco_energia_subsistema/` | 6 (anuais) | 250.800 | 2021-01 → 2026-09-21 23h, **horário** | 2024–2026 |
| `ear-diario-por-subsistema` | `ear_diario_subsistema/` | 6 (anuais) | 8.360 | 2021-01-01 → 2026-09-21 | 2024–2026 |

Mais os dicionários (JSON + PDF) de cada base. Volume total ≈ 950 MB.

## Controles de integridade das bases novas
- **Eólica:** 200 `id_ons` (188 conjuntos). Subsistemas NE, S, N e SE/CO. Razão ⇔ limitada vale em 100% das linhas. GNRa **nunca** está nulo onde há restrição e coincide com o proxy em 100% dos casos. Schema único de 24 colunas em todos os 60 meses.
- **Duplicatas eólicas:** 1.440 linhas são **cópias idênticas**, todas do conjunto `CJU_RNSDMA` (Serra do Mel A) em nov/2021. Impacto no GNRa: 0,14 GWh (desprezível). → deduplicar linhas exatas na Fase 3.
- **Anomalia a investigar:** há semi-horas com `val_geracao` > 0 e `val_geracaoreferencia` = 0 fora de restrição (ex.: Serra do Mel A). Não afeta o GNRa, porque este só é apurado sob restrição, mas afeta qualquer uso da referência como "geração potencial".
- **Capacidade:** o nível é a **unidade geradora**. Há 1.059 CEGs eólicos (33,8 GW) e 565 CEGs FV (22,4 GW). Existe o país `PY` (Itaipu/Paraguai), que será excluído. É um **snapshot atual**: há viés de sobrevivência (só 3 desativações registradas) e a potência é a vigente, não a da época (repotenciações). Isso será tratado na Fase 3.
- **Balanço:** frequência horária sem lacunas, inclui a linha `SIN` (total, que **não pode** ser somada aos subsistemas).
- **EAR:** não falta nenhum dia. A aparente lacuna era o `id_subsistema` com espaço à direita (`'N '` e `'N'`).

## Harmonização de subsistemas necessária (Fase 3)
| Base | Código / nome encontrado |
|---|---|
| Restrição | `NE` "Nordeste"/"NORDESTE", `SE` "Sudeste/Centro-Oeste", `S`, `N` |
| Balanço | `'NE '`, `'SE '`, `'N  '`, `'S  '` (com padding) e `SIN` |
| EAR | `SE` = "SUDESTE" (que é o SE/CO), `'N '` e `'N'` |
| Capacidade | nome com padding (`'NORDESTE       '`) e `PY` |
→ regra: `strip()` e mapeamento para {N, NE, S, SE}, excluindo `SIN` e `PY`.
