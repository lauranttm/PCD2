---
tags: [hipotese, pre-registro, carga-residual, sin, walk-forward, aceita]
data: 2026-09-30
scripts: [src/h1_carga_residual.py, src/etl_ons.py, src/modelagem_probabilistica.py]
---
# H1: carga residual prevista do SIN

> Anterior: [[Baseline operacional limpa]]. É o primeiro teste do novo ciclo, com critérios escritos no código **antes** de baixar os dados.

## Pré-registro (confirmado pela usuária em 30/09, antes de rodar)
- **Hipótese:** o balanço do SIN (carga residual prevista) melhora a previsão da taxa ENE, porque traduz a sobreoferta sistêmica.
- **Feature (especificação única, fixada antes do teste):** `carga_residual_sin_min_frac(D)` = mínimo, entre as 48 meias horas, de (carga global programada do SIN − MMGD estimada − previsão EOL+UFV do SIN) ÷ carga programada.
  - **Previsão:** `val_previsao` de [programacao_x_previsao](https://dados.ons.org.br/dataset/programacao_x_previsao) (ONS), por usina, feita em D−1, disponível desde 01/10/2024.
  - **MMGD estimada:** FC horário de D−2 × capacidade de GD de D (ex-ante).
  - **`val_programado` é proibido:** já desconta o corte programado pelo DESSEM. O código nunca lê essa coluna.
  - Dias sem as 48 meias horas ficam como NaN. A feature entra só no LightGBM.
- **Protocolo:** o walk-forward ex-ante da baseline limpa, H0 contra H0 + feature, com comparação pareada entre **01/01/2025 e 31/08/2026**. Decisão separada por série.
- **K1:** MAE da mediana menor, com Diebold-Mariano p < 0,05.
- **K2:** Winkler 90% com queda pontual, sem piora significativa.
- **K3:** cobertura de 90% entre 88% e 92%.
- **Métricas secundárias S1 e S2:** o quantil de 5% prevendo zero em dia com corte, e a AUC da mediana para dia com corte.

## Resultado: ✅ H1 aceita nas duas séries
| | EOL NE (608 dias) | UFV NE (530 dias) |
|---|---|---|
| MAE da mediana, H0 → H1 | 0,0713 → **0,0590** (−17%) | 0,1207 → **0,1093** (−9%) |
| DM MAE | t = −5,6, p < 0,001 ✅ | t = −3,5, p < 0,001 ✅ |
| Winkler 90% | 0,2693 → **0,2484** (−8%) | 0,5512 → **0,5080** (−8%) |
| DM Winkler | t = −2,1, p = 0,03 ✅ | t = −2,8, p = 0,006 ✅ |
| Cobertura 90% | 90,3% → 91,0% ✅ | 88,9% → 89,1% ✅ |
| S1: quantil de 5% = 0 em dia com corte | 3,1% → **0,0%** | 7,4% → 6,2% |
| S2: AUC da mediana | 0,739 → **0,793** | 0,695 → **0,754** |

- No período inteiro, a EOL NE cai de 0,0455 para 0,0392 no MAE e de 0,1964 para 0,1858 no Winkler.
- Na mediana, o mínimo intradiário cai na meia hora das **11h00–11h30**, a mesma hora do centróide do ENE. É uma checagem física feita antes de ver o resultado.

## Auditoria de vazamento (depois do veredito; não altera os critérios)
1. **A previsão não embute o corte.**
   - Ela é explicada pelo potencial (R² = 0,90) muito melhor do que pela geração realizada (0,73).
   - A diferença previsão − programado acompanha o ENE realizado com inclinação de 0,54 (t = 26). O corte decidido em D−1 fica **entre** a previsão e o programado, e o DESSEM programa cerca de metade do ENE em D−1.
   - A razão previsão/potencial é menor nos dias de corte, mas o efeito aparece em todas as razões (ENE, REL e CNF). A explicação compatível é a previsão encolhendo nos dias de recurso extremo.
2. **Republicações.** 81 dos 719 arquivos foram modificados mais de 7 dias depois da data, em lotes. **Com a feature anulada nesses dias, H1 continua aceita:**
   - EOL: MAE −13% (p < 0,001); Winkler −3% (p = 0,20, sem piora);
   - UFV: MAE −7% (p = 0,004); Winkler −5% (p = 0,008).
   - Saída: `data_clean/eda/h1_sensibilidade_revisao.csv`.
3. **Carga global programada inclui a MMGD:** a razão programada/global verificada é 0,986, contra 1,089 com a carga sem MMGD. A fórmula não conta a MMGD em dobro.
4. **Horário de publicação:** o arquivo de D sai por volta das **20h30 de D−1** (mediana; 95% antes da meia-noite, pela última modificação). Em produção, a previsão de D tem de ser emitida no fim da noite de D−1.

## Limitações
- Avaliação curta: 20 meses, porque a previsão do ONS só existe desde out/2024.
- **Só testa o operacional (D+1).** A feature não existe para horizontes de planejamento, onde a incerteza de cenário continua dominando ([[Sabatina do Advogado do Diabo]]).
- Em produção, depende da publicação diária do ONS. Dia sem arquivo = NaN, e o modelo segue pelo ramo padrão do LightGBM.

## Reprodução
```bash
.venv/bin/python src/etl_ons.py --datasets programacao_x_previsao --no-wayback
.venv/bin/python src/h1_carga_residual.py                  # feature + H0/H1 + veredito (~7 min)
.venv/bin/python src/h1_carga_residual.py --sens-revisao   # sensibilidade às republicações (~3 min)
```
Saídas: `data_clean/feature_carga_residual_sin.parquet`, `data_clean/eda/h1_veredito.csv`, `data_clean/eda/prob_wf_aci_H{0,1,1sens}_*`.
