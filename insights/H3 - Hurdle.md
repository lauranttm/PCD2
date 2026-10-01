---
tags: [hipotese, pre-registro, hurdle, zeros, prior-shift, walk-forward, rejeitada]
data: 2026-09-30
scripts: [src/h3_hurdle.py, src/modelagem_probabilistica.py]
---
# H3: modelo hurdle (ocorrência × magnitude)

> Anterior: [[H2 - Clima previsto]]. Baseline = **H0 + `carga_residual_sin_min_frac`** ([[H1 - Carga residual SIN]]).

## Pré-registro (confirmado pela usuária em 30/09)
- **Classificador:** LightGBM binário para 1{y > 0}, com as mesmas features e hiperparâmetros, peso `w_exposicao`.
  - **Sem decaimento temporal**, de propósito. O decaimento é a hipótese seguinte; misturá-lo aqui impediria atribuir o efeito.
  - Risco aceito conscientemente: o treino tem 74–87% de zeros antes de 2025, contra 24–30% na janela de teste.
- **Magnitude:** Ridge + LightGBM quantílico treinados só nos dias com y > 0, numa grade de 13 quantis.
- **Mistura:** P(Y ≤ y) = (1 − p) + p·G(y). O quantil vale 0 se τ ≤ 1 − p. CQR e ACI ficam idênticos.
- **Critérios:** K1–K3 idênticos aos da H1 e da H2, mesma janela e comparação pareada. As secundárias S1 a S4 não pesam na decisão.

## Resultado: ❌ H3 rejeitada nas duas séries
| | EOL NE (608 dias) | UFV NE (530 dias) |
|---|---|---|
| MAE da mediana, baseline → H3 | 0,0590 → 0,0616 (+4,5%), p = 0,14 ❌ | 0,1093 → 0,1194 (+9,3%), p = 0,13 ❌ |
| Winkler 90% | 0,2484 → 0,2574, p = 0,38 ❌ | 0,5080 → 0,5679, p = 0,19 ❌ |
| Cobertura 90% | 91,0% → 91,0% ✅ | 89,1% → 90,6% ✅ |
| S4: falso zero (mediana = 0 com corte) | 0,0% → 20,1% | 2,0% → 23,6% |
| S4: falso positivo (mediana > 0 sem corte) | **100% → 34,1%** | **94,5% → 50,4%** |
| S3: AUC / Brier do p̂ | 0,830 / 0,177 | 0,754 / 0,224 |
| S1: quantil de 5% = 0 em dia com corte | 0,0% → 55,6% | 6,2% → 51,9% |
| S2: AUC da mediana | 0,793 → 0,789 | 0,754 → 0,744 |

O H0 da H3 reproduziu exatamente a baseline oficial.

## Leitura
- **O hurdle resolve o V2 (o modelo nunca prevê zero), mas troca um erro por outro.**
  - A baseline **nunca** põe a mediana em zero: o falso positivo é 100% na EOL.
  - O hurdle corta os falsos positivos pela metade ou mais, mas cria 20–24% de falsos zeros. O saldo no MAE é pior, embora não significativo.
- **Viés do classificador por semestre** (p̂ médio − frequência real de corte, em pontos percentuais):

  | | 2025 S1 | 2025 S2 | 2026 S1 | 2026 S2 |
  |---|---|---|---|---|
  | EOL | −11,5 | −9,8 | +3,5 | −2,1 |
  | UFV | **−32,6** | −11,4 | +7,8 | −1,0 |

  - O risco declarado se confirmou: a mudança na proporção de zeros faz o classificador subestimar o corte em 2025. Em 2026 o viés some, quando o treino já tem o regime novo.
  - Isso é **diagnóstico, não critério**. Mas motiva diretamente a próxima hipótese (janela deslizante ou decaimento): o problema é de **ponderação temporal**, não de forma do modelo.
- **Autocrítica sobre o S1:** a piora do S1 era **estrutural** e eu deveria tê-la previsto no pré-registro, como fiz com o S2. Na mistura, o quantil de 5% é zero sempre que p ≤ 0,95. O S1 não serve para comparar o hurdle com a baseline.

## Decisão
O hurdle **não entra**. A baseline oficial continua H0 + H1.

## Reprodução
```bash
.venv/bin/python src/h3_hurdle.py   # H0 + H3 nas duas séries (~15 min)
```
Saídas: `data_clean/eda/h3_veredito.csv`, `data_clean/eda/prob_wf_aci_H3*` (com `p_corte`).
