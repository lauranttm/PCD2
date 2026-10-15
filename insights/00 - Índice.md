---
tags: [indice, curtailment]
atualizado: 2026-09-22
---
# PCD2: Curtailment de renováveis no Brasil (ONS)

**Objetivo:** estruturar a base analítica do curtailment (constrained-off) eólico e fotovoltaico no SIN, de out/2021 a set/2026, com dados abertos do ONS.

> 📄 **Resumo geral:** [[Relatório consolidado - Fases 1 a 4]]
> 📄 **Modelo v2.0 (ciclo H1–H4):** [[Relatório consolidado - Modelo v2]]
> 🌐 **Relatório interativo (HTML):** `insights/Relatório interativo - Modelo v2.html`
> 🎓 **Para o orientador:** [[Relatório técnico - Modelo v2]] · [[Resumo executivo técnico - Modelo v2]] · versão computacional: [[Relatório técnico (versão computacional) - Modelo v2]] · [[Resumo executivo (versão computacional) - Modelo v2]]

## Fases
| Fase | Status | Nota |
|---|---|---|
| 1. Reconhecimento e auditoria | ✅ validada em 22/09 | [[Fase 1 - Auditoria inicial]] |
| 2. Aquisição (ETL) | ✅ validada em 22/09 | [[Fase 2 - Aquisição ETL]] |
| 3. Tratamento e estruturação | ✅ validada em 22/09 | [[Fase 3 - Tratamento]] |
| 4. EDA e sanidade | ✅ validada em 23/09 | [[Fase 4 - EDA e Sanidade]] |
| 4b. Sabatina pré-modelagem | ✅ validada em 24/09 | [[Sabatina e Revisão (pré-modelagem)]] |
| 4c. Sabatina de arquitetura | ✅ validada em 25/09 | [[Sabatina Arquitetura de Modelagem]] |
| 4d. Sabatina causal | ✅ validada em 25/09 | [[Sabatina Causal]] |
| 4e. Sabatina do Advogado do Diabo | ✅ concluída | [[Sabatina do Advogado do Diabo]] |
| 4f. Baseline operacional limpa (EAR D−2) | ✅ concluída em 28/09 | [[Baseline operacional limpa]] |
| 4g. H1 carga residual SIN | ✅ **aceita** (EOL e UFV) em 30/09 | [[H1 - Carga residual SIN]] |
| 4h. H2 clima previsto (ECMWF) | ❌ **rejeitada** (EOL e UFV) em 30/09 | [[H2 - Clima previsto]] |
| 4i. H3 hurdle | ❌ **rejeitada** (EOL e UFV) em 30/09 | [[H3 - Hurdle]] |
| 4j. H4 decaimento temporal | ❌ **rejeitada** (EOL e UFV) em 01/10 | [[H4 - Decaimento temporal]] |
| 4k. Fechamento do ciclo (modelo v2.0) | ✅ concluído em 01/10 | [[Relatório consolidado - Modelo v2]] |
| 4l. H5 modelo contra o ONS (`val_programado`) | ⚖️ **misto** em 14/10: EOL ✅ agrega valor; UFV ❌ ONS basta | [[H5 - Modelo contra o ONS]] |
| 6. Esteira de produção | 🔄 núcleo pronto e testado em 01/10 (falta Actions + bucket) | [[Esteira de produção]] |
| 5. Documentação | 🔄 contínua | [[Quebras metodológicas ONS]] · [[Dicionário de Dados]] |

## Decisões validadas
- **D1 (22/09):** eólica e FV são analisadas **separadamente**. A FV começa em **abr/2024**, porque antes disso a base não existe na fonte. Não há reconstrução retroativa. → [[Fase 1 - Auditoria inicial#Q1]]
- **D2 (22/09):** benchmark de sanidade = Volt Robotics, **73,4 milhões de MWh, out/2021–ago/2026, eólica + solar, todas as razões** (O Povo, 17/09/2026). → [[Benchmark Volt Robotics]]
- **D3 (22/09):** as bases `*_detail` (por usina) também são baixadas, para testar dupla contagem.
- **D4 (22/09):** o vault deste projeto é `PCD2/insights/`. O material de `old/` fica fora do escopo.

## Estrutura de pastas
- `data_raw/`: dados brutos, sem nenhuma alteração. `_manifest.csv` registra a proveniência de cada arquivo.
- `data_clean/`: dados processados em Parquet (Fase 3).
- `src/etl_ons.py`: aquisição.
- `src/tratamento.py`: tratamento (`data_raw` → `data_clean`).
- `src/validacao_detail.py`: validação conjunto × usina e referência ausente.
- `src/eda.py`: EDA (tabelas em `data_clean/eda/`, figuras em `insights/figuras/`).
- `src/comum.py`: utilidades compartilhadas (caminhos, log, harmonização, cache).
- `src/etl_complementar.py`: feriados, IBGE, carga/MMGD (API ONS) e GD (ANEEL).
- `src/alvo_features.py`: alvo definitivo, features, auditoria de vazamento e ciclo VIF → `data_clean/modelagem/`.
- `src/divergencia_volt.py`: isolamento das divergências com a Volt, incluindo a safra antiga da Wayback.
- `src/diagnostico_loss.py`: comparação de funções de perda (superado; mantido por rastreabilidade).
- `src/tratamento_macro.py`: hidrologia, ENSO, preços, atividade, regulação e mediadores no conjunto de informação D−1 → `macro_diario.parquet`.
- `src/etl_estrutural.py`: PDE 2034 (EPE) e PAR/PEL (ONS), com a data de publicação de cada versão.
- `src/modelagem_probabilistica.py`: quantis LightGBM, CQR, ACI, conformal por horizonte, cenários (oráculo/planejamento/PDE) e critérios pré-registrados.
- `src/modelagem_causal.py`: M3c com o bloco causal, placebos, variante ex-ante estrita e métricas OOD.
- `src/modelagem_walkforward.py`: arquiteturas (persistência, LightGBM, Ridge, dois estágios, GLM), walk-forward com gap e OOD estrutural.
- **D5 (23/09):** o alvo de modelagem é `y_taxa_ene` diário, com peso `w_exposicao`. O viés Q-11 é tratado por peso, exclusão (> 50%) e banda superior, **sem imputação no alvo**. → [[Sabatina e Revisão (pré-modelagem)#8. Vetor alvo definitivo]]
- **D6 (24/09):** pipelines de features **separados por fonte**. `idx_sobreoferta` descartado. Arquitetura **M3c** (Ridge estrutural + LightGBM nos resíduos). Aptidão: **operacional sim; cenário estrutural inédito, não** (sem cenários exógenos). → [[Sabatina Arquitetura de Modelagem#6. Parecer]]
- **D7 (25/09):** o bloco macro-climático, econômico e regulatório **não entra** no modelo de produção: piora o OOD em 9–15% e não supera placebos. **Métrica operacional oficial = variante ex-ante estrita (D)**. → [[Sabatina Causal#6. Inferência: a causalidade destravou a extrapolação?]]
- **D8 (25/09):** o projeto passa a produzir previsões **probabilísticas**. Operacional (ACI): cobertura de 89–90% ✅. Longo prazo com cenário PDE/PAR: **reprovado** nos critérios pré-registrados (C1, C3, C5); a incerteza de cenário domina (solar −21% em 14 meses). O estágio estrutural da M3c era artefato de grade de α truncada (V1). → [[Sabatina do Advogado do Diabo#5. Veredito (critérios pré-registrados)]]
- **D9 (28/09):** EAR em **D−2** também no walk-forward probabilístico. Impacto nulo (DM p ≥ 0,40), C4 continua ✅ (EOL 89,3%, UFV 88,9%). É a **baseline oficial** do próximo ciclo. → [[Baseline operacional limpa]]
- **D10 (30/09):** **H1 aceita** nas duas séries, com critérios pré-registrados. `carga_residual_sin_min_frac` (previsão ONS, sem `val_programado`) entra no estágio 2 do modelo operacional. MAE: EOL −17%, UFV −9% (p < 0,001). Winkler −8%. Cobertura mantida. Robusta às republicações. → [[H1 - Carga residual SIN]]
- **D11 (30/09):** **H2 rejeitada** nas duas séries (K1 e K2 reprovados; DM p ≥ 0,14). A previsão ECMWF prevê o clima muito melhor que a persistência (vento 0,96 contra 0,69), mas não melhora a previsão do ENE depois da carga residual do SIN. A baseline oficial continua H0 + H1. → [[H2 - Clima previsto]]
- **D12 (30/09):** **H3 (hurdle) rejeitada** nas duas séries (MAE +4,5% e +9,3%, n.s.). Resolve o falso positivo (100% → 34% na EOL), mas cria 20–24% de falsos zeros. O classificador subestima o corte em 2025 (−11 a −33 p.p.) por causa da mudança na proporção de zeros, e o viés some em 2026. Isso motiva a hipótese de ponderação temporal. → [[H3 - Hurdle]]
- **D13 (01/10):** **H4 (decaimento, meia-vida de 180 d) rejeitada.** EOL: Winkler +8,4% (piora significativa). UFV: Winkler −5,5%, mas MAE igual. O viés da baseline troca de sinal (2025 −, 2026 S1 +): o regime oscila, e pesar o recente persegue o nível. **Fim da fila do ciclo: 1 de 4 hipóteses aceita (H1).** → [[H4 - Decaimento temporal]]
- **D14 (01/10):** ciclo encerrado de propósito (anti p-hacking). **Modelo v2.0 = H0 + H1**, selado. Próximo: esteira de produção. Novas hipóteses só com sinais estruturais do nível do regime. → [[Relatório consolidado - Modelo v2]]
- **D15 (01/10):** esteira de produção (`producao_diaria.py`) roda o **mesmo código do backtest**. Paridade **28/28 dias idênticos** ao walk-forward oficial. De ponta a ponta em ~4 min, com pico de 5,8 GB. Retrato de dados do backtest preservado em `data_clean_backtest_2026-09-30/`. → [[Esteira de produção]]
- **D16 (14/10):** **H5: o modelo contra o corte programado pelo ONS.** O `val_programado` sai em D−1 (96% até 23h30 em 2026), então é ex-ante (e não vazamento). **EOL:** o v2.0 erra 19% menos que o ONS calibrado e 17% menos que o bruto (AUC 0,80 contra 0,69) → valor próprio em D+1. **UFV:** o sinal bruto do ONS vence o v2.0 (+34% de MAE) e o v2.0 + sinal → em D+1 o ONS basta. Prioridade passa a ser horizonte longo (H6). → [[H5 - Modelo contra o ONS]]
