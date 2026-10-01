---
tags: [hipotese, pre-registro, clima, ecmwf, open-meteo, walk-forward, rejeitada]
data: 2026-09-30
scripts: [src/h2_clima_previsto.py]
---
# H2: previsão meteorológica numérica contra a persistência de D−2

> Anterior: [[H1 - Carga residual SIN]]. Baseline = **H0 + `carga_residual_sin_min_frac`** (oficial desde a D10).

## Pré-registro (confirmado pela usuária em 30/09, antes de chamar a API)
- **Fonte:** [Open-Meteo, Previous Runs API](https://open-meteo.com/en/docs/previous-runs-api), modelo `ecmwf_ifs025`, com vento a 100 m e radiação global no sufixo **`_previous_day2`**.
  - `_previous_day2` é a previsão emitida ≥ 48 h antes da hora válida. Todas as horas de D vêm de rodadas disponíveis na madrugada de D−1, antes das 20h30.
  - Histórico desde abr/2024.
  - `previous_day1` foi rejeitado: para as horas finais de D, a rodada só sai na madrugada de D.
- **Agregação espacial:**
  - **Usinas:** SIGA/ANEEL, NE, em operação até 31/12/2024, coordenadas válidas, em células de 0,25°; o menor conjunto que soma ≥ 80% da potência. Ficaram **51 células EOL** (80,5% de 30,1 GW) e **25 UFV** (80,3% de 9,0 GW).
  - **GD:** 8 capitais do NE, com peso pela GD solar da UF.
- **Features acrescentadas** (a persistência continua no modelo):
  - `prev_vento100_ne_ms`, na EOL e na UFV;
  - `prev_ghi_ufv_ne_wm2`, na UFV;
  - `prev_ghi_gd_ne_wm2`, na EOL e na UFV.
- **Critérios:** K1–K3 idênticos aos da H1, mesma janela (2025-01 a 2026-08), pareada.

## Resultado: ❌ H2 rejeitada nas duas séries
| | EOL NE (608 dias) | UFV NE (530 dias) |
|---|---|---|
| MAE da mediana, baseline → H2 | 0,0590 → 0,0597 (+1,2%) | 0,1093 → 0,1080 (−1,1%) |
| DM MAE (K1) | t = +1,17, p = 0,24 ❌ | t = −1,46, p = 0,14 ❌ |
| Winkler 90% (K2) | 0,2484 → 0,2521 ❌ (subiu) | 0,5080 → 0,5133 ❌ (subiu) |
| Cobertura 90% (K3) | 91,0% → 91,0% ✅ | 89,1% → 88,7% ✅ |
| S1: quantil de 5% = 0 em dia com corte | 0,0% → 0,2% | 6,2% → 6,7% |
| S2: AUC da mediana | 0,793 → 0,796 | 0,754 → 0,753 |

O H0 da H2 reproduziu exatamente a baseline oficial (`prob_wf_aci_H1_*`).

## Leitura
- **A previsão é muito melhor que a persistência como previsão do clima** (descritivo, fora dos critérios). A correlação com o observado em D fica em:
  - vento: **0,96** contra 0,69;
  - irradiância: **0,80** contra 0,55;
  - proxy da MMGD: **0,90** contra 0,76.
- **Mas melhorar o clima não melhora a previsão do corte.** Depois da carga residual do SIN, o clima regional do NE não acrescenta informação útil à taxa ENE.
- A feature da H1 **não é só clima**: as três previsões do ECMWF explicam apenas 38% dela (R²). O que prevê o ENE é o **balanço sistêmico**, e a H1 já o captura. É coerente com o achado de que o ENE é sobreoferta do SIN inteiro, não do NE.
- Uma explicação alternativa não descartada: com 20 meses de avaliação, três features a mais podem só acrescentar variância. O efeito pontual é pequeno e sem sinal consistente entre as séries (EOL piora, UFV melhora).

## Decisão
As features da H2 **não entram**. A baseline oficial continua H0 + H1.

## Reprodução
```bash
.venv/bin/python src/h2_clima_previsto.py --baixar   # 81 pontos na API (~13 min, com pausas)
.venv/bin/python src/h2_clima_previsto.py            # features + H0/H2 + veredito (~5 min)
```
Saídas: `data_clean/feature_clima_previsto_ne.parquet`, `data_clean/eda/h2_veredito.csv`, `data_clean/eda/prob_wf_aci_H2*`, `data_raw/openmeteo_previous_runs/`.
