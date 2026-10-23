---
tags: [plano-pos-auditoria, horizonte-longo, baseline-externo, ons, pen, exploratorio]
data: 2026-10-15
tarefa: H6.1 e H6.2 (resolvem C4 e a pergunta 11)
documentos: [data_raw/ons_documentos/pen2026_apresentacao.pdf, data_raw/ons_documentos/RT_DGL-ONS_0189-2025_GT_Curtailment_rev1.pdf]
---
# H6: o que o ONS publica para horizontes longos, e quanto erra

> Plano: tarefas H6.1 (corrigir a afirmação de que o ONS não publica nada além de D+1) e H6.2 (baselines de longo prazo). Critério da H6.2: a H6 só segue se os baselines do ONS tiverem erro material.

## Resposta: há espaço. A única projeção do ONS que já pode ser conferida errou por um fator de 3 a 4 no primeiro ano

## 1. Inventário dos baselines de longo prazo do ONS
| Publicação | Data | Horizonte | O que traz | Pode ser conferido? |
|---|---|---|---|---|
| [RT DGL-ONS 0189/2025](https://www.ons.org.br/AcervoDigitalDocumentosEPublicacoes/RT%20DGL-ONS%200189-2025%20-%20GT%20Curtailment%20rev1.pdf) (GT de cortes) | 2025 | 2026–2029, anual | corte energético e elétrico por fonte (MWmed) e % de corte, bases PEN/PMO e CUST | **sim, 2026** |
| [PEN 2026, apresentação de resultados](https://www.ons.org.br/AcervoDigitalDocumentosEPublicacoes/Apresenta%C3%A7%C3%A3o%20resultados%20PEN%202026%20-%20Agentes.pdf) | 07/07/2026 | 2027–2030, mensal | corte médio mensal por tipo e por fonte (SIN); % de horas com corte; pico | só a partir de 2027 |
| Avisos do Plano de Gestão de Excedentes | 2026 | o próximo domingo ou feriado | probabilidade qualitativa ("média") e confirmação na véspera | amostra pequena demais |

As duas publicações se declaram **limite inferior**. O RT 0189 não inclui restrições locais, inequações nem vertimento turbinável; o PEN 2026 usa hidrelétrica mínima pelo histórico e térmicas na inflexibilidade.

## 2. RT 0189/2025 (base PEN/PMO) contra o realizado em 2026 (SIN, jan–set)
| SIN, 2026 | Projeção | Realizado (cálculo próprio) | Realizado ÷ projeção |
|---|---|---|---|
| Eólica, corte energético | 468 MWmed | 1.824 MWmed | **3,9×** |
| Eólica, corte elétrico (confiabilidade) | 96 MWmed | 789 MWmed | 8,2× |
| Solar, corte energético | 377 MWmed | 1.265 MWmed | **3,4×** |
| Solar, corte elétrico (confiabilidade) | 37 MWmed | 96 MWmed | 2,6× |
| % cortado, eólica (energético + confiabilidade) | 4,7% | 17,7% | 3,8× |
| % cortado, solar (energético + confiabilidade) | 9,3% | 23,9% | 2,6× |

- Valores projetados lidos da Figura 5-12 do RT. O realizado vem da restrição do ONS (safra de 13/10/2026), sem a indisponibilidade externa, que o RT não modela.
- **Nem a base pessimista do RT (todas as usinas com CUST) chega ao realizado na eólica:** ela projetava "mais de 10%"; o realizado foi 17,7%. Na solar, a base CUST ("acima de 20%") fica próxima do realizado (23,9%).
- **Ressalva de comparação:** a projeção é a média do ano inteiro e o realizado cobre jan–set. Outubro tende a ser alto e novembro–dezembro, moderados; a diferença de fator 3–4 não se explica por isso.

## 3. PEN 2026: o que ele prevê para 2027 (a conferir em 2028)
Corte médio mensal do SIN projetado para 2027 (MWmed, eólica + solar, energético + confiabilidade):

| jan | fev | mar | abr | mai | jun | jul | ago | set | out | nov | dez |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 550 | 350 | 212 | 329 | 1.133 | 1.383 | 1.657 | 2.651 | 3.233 | 3.466 | 1.485 | 914 |

- Para comparação, jan–abr/2026 teve cerca de 2.800 MWmed realizados. O PEN projeta uma **queda de ~8×** nos mesmos meses de 2027, atribuída a crescimento da demanda, expansão da transmissão e desaceleração da expansão eólica e solar.
- Picos de **~40 GW** em todos os anos; corte em **19% das horas em 2027** e 14% em 2030; confiabilidade de 7% para 4% das horas.
- **Previsão registrada hoje, antes de qualquer dado de 2027:** se o PEN 2026 repetir o viés do RT 0189, o realizado de 2027 ficará **acima** da projeção na maioria dos meses.

## 4. Avisos do Plano de Gestão de Excedentes (corte em usinas Tipo III)
| Data (domingo/feriado) | Aviso | Desfecho |
|---|---|---|
| 07/06/2026 | aviso na véspera | acionado (1.000 MW, 10h–14h) |
| 09/08/2026 | aviso prévio de possibilidade | **não acionado**; ~22 GW de corte em eólica e solar centralizadas |
| 23/08/2026 | alerta prévio, confirmado no sábado | acionado |
| 30/08/2026 | "pode ocorrer" | não confirmado nas fontes encontradas |
| 27/09/2026 | "probabilidade média" | não confirmado nas fontes encontradas |

Com no máximo cinco eventos e desfechos incompletos, **não dá para calcular o Brier**. O aviso entra como marcador de dias extremos (M6), não como baseline quantitativo.

## Decisão
1. **H6.1 concluída:** a nota da H5 foi corrigida (ela dizia que o ONS não publica nada além de D+1).
2. **H6.2 concluída: há espaço.** O baseline de longo prazo do ONS que já pode ser conferido subestimou o corte de 2026 por um fator de 3 a 4. As projeções são limites inferiores por construção, e não descrevem a distribuição provável.
3. **Próximo (H6.3):** um modelo de **corte mensal do SIN para 2027**, pré-registrado e **congelado antes de jan/2027**, comparado com o PEN 2026 mês a mês. A avaliação fica em jan/2028.

Fontes das notícias sobre os avisos: [Cenário Energia, 25/09/2026](https://cenarioenergia.com.br/2026/09/25/ons-aponta-probabilidade-media-para-acionamento-de-plano-de-gestao-de-excedentes-no-sin/), [Movimento Econômico, 27/08/2026](https://movimentoeconomico.com.br/economia/energia/2026/08/27/terceiro-corte-de-energia-em-2026-pode-ocorrer-no-domingo-indica-ons/), [TAG Advogados, ago/2026](https://tagdlaw.com.br/?p=14343), [Poder360](https://www.poder360.com.br/poder-energia/ons-aciona-pela-1a-vez-plano-emergencial-para-cortar-geracao-de-energia/), [InfoMoney](https://www.infomoney.com.br/brasil/ons-aciona-plano-emergencial-apos-excesso-de-energia-no-sistema-eletrico-entenda/).

## Adendo (22/10/2026): o PAR/PEL 2025 também projeta 2026, e erra bem menos que o RT 0189
Verificação de fontes pedida pela usuária. Documentos abertos: PEN 2025 (sumário executivo, jul/2025: só texto, sem número de corte), boletim PEN de avaliação conjuntural jan/2025–jun/2026 (sem corte), **PAR/PEL 2025** (`data_raw/ons_documentos/Revista_PARPEL_2025.pdf`, PDF de 15/12/2025, cap. 6 "Projeções futuras do curtailment"). Nenhum traz projeção **mensal** de corte para 2026; a primeira projeção mensal encontrada continua sendo a do PEN 2026 (para 2027–2030).

PAR/PEL 2025, Fig. 6.5 e 6.6 (base PEN/PMO, dados de out/2024 a set/2025, média anual de 2026, SIN):

| SIN, 2026 (MWmed) | PAR/PEL 2025 | RT 0189 | Realizado jan–set/2026 |
|---|---|---|---|
| Eólica, energético | 1.517,2 | 468 | 1.824 |
| Eólica, confiabilidade | 166,2 | 96 | 789 |
| Solar, energético | 1.377,5 | 377 | 1.265 |
| Solar, confiabilidade | ~45 (lido da barra, sem rótulo) | 37 | 96 |
| **Total** | **~3.100** | 978 | 3.974 |

- No **corte energético**, o PAR/PEL 2025 projetou 2.895 MWmed contra 3.089 realizados em jan–set (−6%). A subestimação do total (~−21%) vem quase toda da **confiabilidade** (~210 contra 885).
- O RT 0189 (dados de 2024) é a projeção mais antiga e a que mais erra; o PAR/PEL 2025 (dados até set/2025) é a referência justa para 2026, com informação comparável à do nosso retroteste.
- Para 2027, as duas publicações do ONS divergem muito: PAR/PEL 2025 ≈ 3.357 MWmed só de energético (total ~3.480), contra 1.447 de média do PEN 2026 (energético + confiabilidade).
- **Consequência:** a frase "o ONS subestimou 2026 por um fator de 3 a 4" vale para o RT 0189, não para a projeção mais recente do ONS. A motivação da H6 e a escolha do baseline do congelamento (PEN 2026 sozinho, ou também o PAR/PEL 2025) precisam ser revistas com a usuária.
