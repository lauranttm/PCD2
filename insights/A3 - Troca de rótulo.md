---
tags: [plano-pos-auditoria, rotulo, quebra-estrutural, bai-perron, cusum, sgi, exploratorio]
data: 2026-10-15
scripts: [src/a3_troca_rotulo.py]
tarefa: A3 (resolve C1 e as perguntas 52, 68, 69, 75 e 80 da auditoria)
---
# A3: a quebra de 2025 é física, de rótulo ou mista?

> Plano: [Plano de ação pós-auditoria](https://claude.ai/code/artifact/c753883a-a1e1-4cd8-b9f2-42954ec53960). Análise **exploratória** (não decide modelo), na safra de dados mais recente (`holdout_2026-10/`, até 13/10/2026).

## Resposta: **mista, em duas fases**
- **2024 → 2025: física.** Na mesma estação, o corte **total** dobrou (EOL S2: 11,9% → 23,8% do potencial). O ENE ficou com a maior parte do aumento, mas a confiabilidade também cresceu.
- **2025 → 2026: substituição de motivo.** O corte total **ficou estável**, enquanto o ENE subiu e a confiabilidade (CNF) caiu quase na mesma medida. Isso é compatível com troca de rótulo **ou** com alívio real da transmissão coincidindo com mais sobreoferta. Estes dados sozinhos não separam as duas coisas; os limites de exportação (F2) separam.

## Evidência principal: mesma estação, anos diferentes (NE, % do potencial)
| Fonte | Semestre | Total | ENE | CNF | REL | ENE / total |
|---|---|---|---|---|---|---|
| EOL | 2024 S2 | 11,9 | 3,3 | 7,4 | 1,2 | 28% |
| EOL | 2025 S2 | 23,8 | 12,7 | 10,3 | 0,7 | 54% |
| EOL | 2026 S2 (jul a 13/out) | 24,6 | 16,1 | 7,6 | 0,9 | 66% |
| EOL | 2025 S1 | 14,7 | 6,1 | 3,4 | 5,3 | 41% |
| EOL | 2026 S1 | 17,5 | 10,2 | 4,1 | 3,2 | 58% |
| UFV | 2024 S2 | 18,9 | 7,2 | 10,0 | 1,7 | 38% |
| UFV | 2025 S2 | 29,8 | 19,4 | 9,6 | 0,8 | 65% |
| UFV | 2026 S2 (jul a 13/out) | 32,1 | 28,7 | 1,6 | 1,7 | 90% |
| UFV | 2025 S1 | 19,7 | 11,2 | 2,9 | 5,6 | 57% |
| UFV | 2026 S1 | 22,9 | 17,3 | 3,3 | 2,3 | 76% |

- **De 2025 S2 para 2026 S2:** total EOL +0,8 p.p. (ENE +3,4; CNF −2,7); total UFV +2,3 p.p. (ENE +9,3; CNF −8,0). Quase toda a variação do ENE vem da troca com a CNF.
- **De 2024 S2 para 2025 S2:** total EOL +11,9 p.p.; total UFV +10,9 p.p. A física domina.

## Bai-Perron e CUSUM (semanal)
- O **CUSUM rejeita a estabilidade** em todas as séries (p < 0,001): total, ENE e fração ENE/total, nas duas fontes.
- O Bai-Perron escolheu o **máximo de 5 quebras** em quase todas as séries. A fração ENE/total oscila com a estação (alta de mar–mai, baixa no período de ventos fortes até 2024), e um modelo de média por partes confunde sazonalidade com quebra. Por isso a comparação na mesma estação é a evidência principal; as datas do Bai-Perron ficam como apoio. Tabela completa em `data_clean/eda/a3_quebras.csv`.
- **Datas coincidentes com marcos:**
  - a quebra de agosto/2023 aparece no total e na fração da EOL ao mesmo tempo, no apagão de 15/08/2023 (limites de exportação cortados) → **mista**: mais corte e mais confiabilidade;
  - a última quebra da fração ENE na EOL (mar/2025, IC até fev/2026) cobre o anúncio dos SEPs, a NT 0022/2025 e a Lei 15.269/2025, e não separa os três.

## SGI (intervenções programadas), desde set/2025
| Fonte | Motivo | Energia cortada (GWh) | Cita SGI |
|---|---|---|---|
| EOL | ENE | 19.034 | 0% |
| EOL | CNF | 11.048 | 0% |
| EOL | REL | 2.290 | 99,6% |
| UFV | ENE | 6.256 | 0% |
| UFV | CNF | 1.311 | 0% |
| UFV | REL | 490 | 99,7% |

O SGI explica só a indisponibilidade externa (REL), que é **7% (EOL) e 6% (UFV)** de todo o corte no NE desde set/2025. Para um alvo de corte total, o SGI ajuda pouco; o peso está na **confiabilidade (CNF)**, que depende de limites de fluxo e inequações (F2).

## Consequências para o plano
1. **C1 confirmado em parte:** um alvo só ENE mistura, a partir de 2025 S2, a variação física com uma substituição de motivo de 3 a 8 p.p. por semestre. O **corte total é mais estável** na mesma estação de um ano para o outro.
2. **A2 (próxima):** compara o alvo total com o alvo só ENE. A A3 reforça o caso do total; a decisão continua sendo pelo CRPS, como pré-registrado.
3. **F2 sobe de prioridade:** os limites de exportação vigentes são a única forma de separar alívio de transmissão de troca de rótulo.
4. **Pergunta 75 respondida:** o SGI explica 0% do ENE por definição de classificação; ele só aparece na REL.

## Reprodução
```bash
.venv/bin/python src/a3_troca_rotulo.py   # ~1 min; requer o estado holdout_2026-10/
```
Saídas: `data_clean/eda/a3_quebras.csv`, `a3_cusum.csv`, `a3_sgi.csv`, `a3_series_semanais.csv`, `a3_semestres.csv`.

## Atualização (15/10/2026, F2)
A dúvida "rótulo ou alívio da rede" foi resolvida em [[F2 - Exportação do NE e a troca de motivo]]: **alívio real**. O teto de exportação do NE subiu ~16% de 2025 para 2026 (mesmos meses), e nas horas de ENE a exportação quase nunca está no teto.
