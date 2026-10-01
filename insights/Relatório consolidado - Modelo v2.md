---
tags: [relatorio, consolidado, modelo-v2, pre-registro, fechamento-de-ciclo]
data: 2026-10-01
versao_modelo: "2.0 (H0 + H1)"
---
# Relatório consolidado: modelo v2.0 (ciclo de hipóteses H1–H4)

> Fecha o ciclo aberto depois da [[Sabatina do Advogado do Diabo]]. Antecedentes: [[Relatório consolidado - Fases 1 a 4]].
> Este documento **sela a versão 2.0** do modelo operacional: **H0 + `carga_residual_sin_min_frac`**.

## 1. Resumo executivo
- **O que o modelo faz:** prevê, na noite de D−1, a distribuição da **taxa diária de curtailment ENE** (energia cortada por sobreoferta ÷ energia potencial) de D, para EOL NE e UFV NE. A saída são 7 quantis e um intervalo de 90% calibrado.
- **O que mudou na v2.0:** entrou uma única feature, a **carga residual prevista do SIN** (H1). O MAE da mediana caiu **17% na EOL** e **9% na UFV**, com p < 0,001 nas duas séries, e o resultado sobrevive à correção de Bonferroni do ciclo inteiro.
- **O que foi testado e ficou de fora:**
  - previsão meteorológica numérica (H2);
  - modelo hurdle (H3);
  - decaimento temporal dos pesos (H4).

  Todas foram testadas com critérios **pré-registrados** e rejeitadas.
- **Para que o modelo serve:**
  - ✅ previsão **operacional de D+1**, com intervalos de cobertura válida;
  - ❌ **planejamento de longo prazo**, que continua reprovado ([[Sabatina do Advogado do Diabo#5. Veredito (critérios pré-registrados)]]).

## 2. O modelo v2.0
| Componente | Especificação |
|---|---|
| Alvo | `y_taxa_ene` diário, peso `w_exposicao` (energia potencial × fração com referência válida) → [[Sabatina e Revisão (pré-modelagem)#8. Vetor alvo definitivo]] |
| Estágio 1 | Ridge, grade de α até 1e7, CV temporal interna. Na prática escolhe α ≈ 1e6–1e7, ou seja, um **nível médio** (achado V1) |
| Estágio 2 | LightGBM quantílico (τ = 0,05 … 0,95), com o estágio 1 como `init_score` |
| Calibração | CQR (últimos 120 dias do treino) + ACI online (γ = 0,005, realimentação com atraso de 2 dias) |
| Retreino | semanal, com janela expansiva; cada dia é previsto com a informação disponível em D−1 |

**Features do estágio 2** (todas disponíveis até ~20h30 de D−1):
- **estruturais:** capacidades EOL, UFV e GD, interligação, carga média de 365 dias e teto empírico de exportação (D−2);
- **clima, por persistência:** vento, irradiância e FC da MMGD de **D−2**;
- **carga:** anomalia da carga **programada** de D;
- **hidrologia:** EAR do subsistema e do SE em **D−2** (corrigido em [[Baseline operacional limpa]]);
- **calendário:** 10 variáveis;
- **H1:** `carga_residual_sin_min_frac` = mínimo, entre as 48 meias horas de D, de (carga programada do SIN − MMGD estimada − previsão EOL+UFV do ONS) ÷ carga programada.

### Desempenho oficial (walk-forward ex-ante, NE)
| Série | Janela | MAE da mediana | Winkler 90% | Cobertura 90% |
|---|---|---|---|---|
| EOL NE | período inteiro (1.403 dias) | 0,0392 | 0,1858 | 89,6% |
| EOL NE | 2025-01 a 2026-08 (608 dias) | 0,0590 | 0,2484 | 91,0% |
| UFV NE | 2025-01 a 2026-08 (530 dias) | 0,1093 | 0,5080 | 89,1% |

Saídas de referência: `data_clean/eda/prob_wf_aci_H1_{EOL,UFV}_NE.parquet`.

## 3. Método do ciclo
- **Baseline limpa antes de qualquer hipótese.** O EAR foi para D−2 também no walk-forward probabilístico. O impacto foi nulo (DM p ≥ 0,40), mas o look-ahead foi eliminado.
- **Pré-registro escrito no código** (docstring e constantes) e confirmado pela usuária **antes** de baixar os dados ou rodar. Para cada hipótese, valia **uma única especificação**, sem varrer variantes.
- **Critérios iguais em todas as hipóteses**, avaliados por série:
  - **K1:** MAE da mediana menor, com Diebold-Mariano (HAC, 7 defasagens) p < 0,05;
  - **K2:** Winkler 90% com queda pontual, sem piora significativa;
  - **K3:** cobertura de 90% entre 88% e 92%.
- **Comparação pareada** em 01/01/2025 a 31/08/2026. A janela é limitada pela previsão do ONS, que só existe desde out/2024.
- **Reprodutibilidade:** o H0 de cada hipótese tinha de reproduzir **exatamente** a baseline vigente, com verificação no código. Passou nas quatro.
- **Fim deliberado do ciclo** quando a fila acabou, sem inventar hipóteses até alguma passar.

## 4. Resultados
| Hipótese | Ideia | EOL NE | UFV NE | Decisão |
|---|---|---|---|---|
| [[H1 - Carga residual SIN]] | balanço previsto do SIN | MAE −17%, Winkler −8% | MAE −9%, Winkler −8% | ✅ **entra (v2.0)** |
| [[H2 - Clima previsto]] | ECMWF `previous_day2` acrescentado | MAE +1,2% (p = 0,24) | MAE −1,1% (p = 0,14) | ❌ |
| [[H3 - Hurdle]] | P(corte) × magnitude, em mistura | MAE +4,5% (p = 0,14) | MAE +9,3% (p = 0,13) | ❌ |
| [[H4 - Decaimento temporal]] | meia-vida de 180 dias nos pesos | Winkler +8,4% (piora significativa) | Winkler −5,5%, MAE igual | ❌ |

**Correção por múltiplos testes:** 4 hipóteses × 2 séries = 8 testes. Com Bonferroni (p < 0,05/8 = 0,006), a H1 passa nas duas séries (EOL t = −5,6; UFV p = 0,0005).

## 5. Auditorias de vazamento da H1
1. **`val_programado` é proibido** e nunca é lido como feature: ele já desconta o corte decidido pelo DESSEM. Na amostra de 10/08/2025, previsão − programado = 110 GWh, contra ~146 GWh de ENE realizado.
2. **A previsão do ONS é anterior ao corte:**
   - ela é explicada pelo potencial (R² = 0,90), não pela geração realizada (0,73);
   - a diferença previsão − programado acompanha o ENE realizado com inclinação de 0,54 (t = 26).
3. **Republicações:** 81 de 719 arquivos foram modificados mais de 7 dias depois da data. Sem esses dias, **a H1 continua aceita**.
4. **Carga programada inclui a MMGD** (razão de 0,986 com a carga global verificada), então a fórmula não conta a MMGD em dobro.
5. **Horário:** o arquivo de D sai por volta das 20h30 de D−1 (mediana; 95% antes da meia-noite).

## 6. Perguntas frequentes
- **"Por que o modelo não usa previsão do tempo?"** Testamos (H2). A previsão do ECMWF prevê o clima muito melhor que a persistência (vento: correlação 0,96 contra 0,69), mas **não melhora a previsão do ENE** depois da carga residual do SIN. O corte é sobreoferta **sistêmica**, e o balanço do SIN já carrega a informação relevante.
- **"Por que o modelo quase nunca prevê zero?"** A baseline tem 100% de falso positivo na mediana em dias sem corte na EOL. O hurdle (H3) resolve isso, mas cria 20–24% de **falsos zeros**, e o saldo é pior. Para quem decide com base no risco de corte, o falso zero é o erro mais caro. O intervalo de 90% continua cobrindo o zero quando cabe.
- **"Por que não dar mais peso aos dados recentes?"** Testamos (H4). O regime **oscila** (2025 sobe, 2026 S1 recua), e pesar o recente persegue o nível. Com meia-vida de 180 dias, a estação oposta pesa mais que a mesma estação do ano anterior, o que prejudica a EOL.
- **"O modelo serve para planejar a expansão?"** Não. Com a estrutura projetada pelo PDE/PAR, as bandas não passam na calibração e não superam a climatologia: a incerteza de cenário domina (solar −21% em 14 meses).
- **"Por que o ganho do modelo é medido só desde 2025?"** A previsão do ONS só existe desde 01/10/2024. Antes disso, a feature é NaN, e o LightGBM segue pelo ramo padrão.

## 7. Limitações conhecidas
- **Avaliação curta:** 20 meses (608 e 530 dias).
- **Erro residual dominado pelo nível do regime:** a mediana subestima em 2025 e superestima em 2026 S1, nas duas séries ([[H4 - Decaimento temporal#S5: viés da mediana por semestre (mediana − y, ponderado)]]).
- **Dependências operacionais:**
  - publicação diária do ONS (programação × previsão e carga programada);
  - MMGD verificada até D−2;
  - EAR até D−2.
- **Leve look-ahead de cadastro:** GD ANEEL e mapa de conjuntos (V8), já documentados.
- **Erro meu de pré-registro na H3:** não previ que o S1 piora estruturalmente com a mistura (o quantil de 5% é zero sempre que p ≤ 0,95). A métrica era secundária e não afetou a decisão.

## 8. Próximos passos
1. **Esteira de produção** da v2.0: download diário da previsão do ONS, cálculo da feature e emissão no fim da noite de D−1, com tratamento de atrasos e falhas.
2. **Novas hipóteses (H5+)** só com **sinais estruturais novos** que expliquem o **nível** do regime, por exemplo:
   - entrada de linhas de transmissão;
   - mudanças de procedimento do ONS;
   - despacho térmico inflexível.

   Não com novas variações de modelo.
3. **Reavaliação trimestral** fora da amostra, com os mesmos K1–K3.

## 9. Reprodução
```bash
.venv/bin/python src/etl_ons.py --datasets programacao_x_previsao --no-wayback
.venv/bin/python src/modelagem_probabilistica.py --wf       # baseline limpa (H0)
.venv/bin/python src/h1_carga_residual.py                    # v2.0: H0 + H1 (saídas oficiais prob_wf_aci_H1_*)
.venv/bin/python src/h1_carga_residual.py --sens-revisao
.venv/bin/python src/h2_clima_previsto.py --baixar && .venv/bin/python src/h2_clima_previsto.py
.venv/bin/python src/h3_hurdle.py
.venv/bin/python src/h4_decaimento.py
```
Commits do ciclo: `a38f2ce` (merge da H1), `c758252` (H2), `7b3cf1f` (H3), `608c6dc` (H4).
