---
tags: [hipotese, pre-registro, decaimento, nao-estacionariedade, walk-forward, rejeitada]
data: 2026-10-01
scripts: [src/h4_decaimento.py]
---
# H4: decaimento exponencial dos pesos de treino

> Anterior: [[H3 - Hurdle]]. Baseline = **H0 + `carga_residual_sin_min_frac`** ([[H1 - Carga residual SIN]]).

## Pré-registro (confirmado pela usuária em 01/10)
- **Peso:** `w_exposicao × 0,5^(dias_de_atraso / 180)`, com meia-vida fixada em 180 dias, sem varrer valores.
- Aplica-se aos **dois estágios** (Ridge e LightGBM quantílico), inclusive na CV interna do α.
- O CQR e o ACI ficam intocados.
- Critérios: K1–K3 idênticos aos da H1 a H3, mesma janela, pareada. S5 (viés da mediana por semestre) é secundária.

## Resultado: ❌ H4 rejeitada nas duas séries
| | EOL NE (608 dias) | UFV NE (530 dias) |
|---|---|---|
| MAE da mediana, baseline → H4 | 0,0590 → 0,0615 (+4,3%), p = 0,09 ❌ | 0,1093 → 0,1093 (0,0%), p = 0,99 ❌ |
| Winkler 90% | 0,2484 → 0,2693 (**+8,4%, p < 0,001, piora significativa**) ❌ | 0,5080 → 0,4800 (**−5,5%, p = 0,009**) ✅ |
| Cobertura 90% | 91,0% → 90,0% ✅ | 89,1% → 89,2% ✅ |
| S2: AUC da mediana | 0,793 → 0,793 | 0,754 → 0,739 |

O H0 da H4 reproduziu exatamente a baseline oficial.

## S5: viés da mediana por semestre (mediana − y, ponderado)
| | 2025 S1 | 2025 S2 | 2026 S1 | 2026 S2 (jul–ago) |
|---|---|---|---|---|
| EOL baseline / H4 | −0,023 / −0,019 | −0,041 / −0,035 | **+0,039 / +0,057** | +0,014 / +0,036 |
| UFV baseline / H4 | −0,066 / −0,056 | −0,033 / −0,035 | +0,103 / +0,093 | +0,049 / +0,022 |
| Taxa ENE média, EOL | 0,061 | 0,127 | 0,102 | 0,161 |
| Taxa ENE média, UFV | 0,153 | 0,194 | 0,173 | 0,280 |

## Leitura
- **O viés da baseline troca de sinal:** ela subestima em 2025, quando o nível sobe, e superestima em 2026 S1, quando o nível recua. A mudança de regime não é monotônica, então o problema não é só a lentidão em esquecer.
- **O decaimento ajuda pouco em 2025** (o viés cai ~15%) e **atrapalha quando o nível recua.** Na EOL, ele pesa mais o pico de 2025 S2 e infla a superestimação de 2026 S1 (+0,039 → +0,057). Pesar o recente persegue o nível, e quando o nível oscila, perseguir custa caro.
- **Mecanismo plausível para a diferença entre as fontes** (hipótese, não testada): com meia-vida de 180 dias, a estação **oposta** recente pesa mais do que a **mesma** estação do ano anterior. A EOL tem sazonalidade forte, e isso piora o ajuste sazonal; na UFV, a sazonalidade é mais fraca, e o Winkler melhora.
- A UFV passou no K2, mas não no K1. Pelo pré-registro, a hipótese só entra se passar nos três critérios.

## Decisão
O decaimento **não entra**. A baseline oficial continua H0 + H1.

## Reprodução
```bash
.venv/bin/python src/h4_decaimento.py   # H0 + H4 nas duas séries (~10 min)
```
Saídas: `data_clean/eda/h4_veredito.csv`, `data_clean/eda/h4_vies_semestral.csv`, `data_clean/eda/prob_wf_aci_H4*`.
