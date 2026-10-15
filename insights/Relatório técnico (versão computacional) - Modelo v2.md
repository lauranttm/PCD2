---
title: "Previsão do curtailment por sobreoferta (ENE): relatório técnico do modelo v2.0"
subtitle: "Pipeline de dados, prevenção de vazamento, experimentos H1–H4 e esteira de produção"
date: 2026-10-01
lang: pt-BR
---

# Previsão do curtailment por sobreoferta (ENE): relatório técnico do modelo v2.0

Projeto final de Ciência de Dados. Dados abertos do ONS, outubro de 2021 a setembro de 2026. O código está em `src/` e as notas de cada etapa no vault `insights/`. Todos os números vêm dos arquivos de resultado em `data_clean/eda/`, gerados sobre um retrato de dados congelado em 30/09/2026.

---

## 1. O problema de negócio e o alvo

### 1.1 O que é o ENE

Quando o Brasil gera mais energia do que consome e não tem para onde mandar a sobra, o ONS ordena que parques eólicos e usinas solares reduzam a produção. Esse corte por razão energética se chama **ENE** (*constrained-off* energético). A energia está disponível, mas é descartada.

Por que importa:

- **Volume:** de out/2021 a ago/2026, cerca de 73 milhões de MWh foram cortados (todas as razões). Nossa reconstrução bate com o benchmark externo (72,45 contra 73,4 milhões de MWh até jul/2026).
- **Tendência:** o ENE era cerca de 21% do corte total em 2024 e chegou a 67% em 2026; 95% do corte acontece no Nordeste.
- **Uso da previsão:** quem vende energia precisa saber na véspera quanto vai conseguir entregar.

### 1.2 Um fenômeno sistêmico e de limiar

A exploração dos dados mudou a forma como o problema foi modelado:

| Hipótese intuitiva | O que os dados mostraram |
|---|---|
| "É falta de linha de transmissão entre Nordeste e Sudeste." | Nos dias de muito corte, a exportação do Nordeste fica **mais longe** do limite das linhas do que nos dias sem corte. O Sudeste também está sobrando: o excesso é do **sistema inteiro (SIN)**. |
| "Mais usinas instaladas, proporcionalmente mais corte." | O corte se comporta como um **limiar**: quase zero até a sobreoferta passar de um nível, e rápido a partir dali. O nível médio também **oscila** de um semestre para o outro (EOL NE: 6,1% em 2025 S1, 12,7% em 2025 S2, 10,2% em 2026 S1). |
| "Manutenção programada explica parte do corte." | Desde set/2025, 0% do ENE cita uma solicitação de manutenção (contra 99,5% dos cortes por indisponibilidade elétrica). |
| "Corte eólico acontece quando venta muito." | O horário médio do corte eólico é perto das 11h, o pico do sol. O motor comum é a solar (usinas e telhados) somada à demanda nacional. |

### 1.3 Como o alvo foi construído

**Alvo:** `y_taxa_ene` = energia cortada por ENE no dia ÷ energia que as usinas poderiam ter gerado (geração verificada + todo o corte apurado). Uma linha por fonte, subsistema e dia.

Por que uma **taxa** e não MWh: a capacidade eólica e solar do Nordeste mais que dobrou na janela. Em MWh, o modelo aprenderia sobretudo que "o tempo passa e o número cresce", um viés de capacidade instalada. A taxa torna comparáveis dias de 2022 e de 2026.

**Peso de treino:** `w_exposicao` = energia potencial do dia × fração das semi-horas com referência válida. O ONS publica como zero algumas referências ausentes, o que subestimaria o corte. Esses dias perdem peso e, acima de 50% de ausência, saem do treino. **Nada é imputado no alvo.**

**Escopo:**

- Duas séries principais, modeladas **separadamente**: eólica no Nordeste (dados desde out/2021) e solar no Nordeste (dados só desde abr/2024; antes disso o ONS não publicava).
- Pipelines de features separados por fonte. Numa matriz única, a irradiância (que só existe desde 2024) faria o `dropna` apagar 30 meses do histórico eólico.
- Produto principal: previsão de **D+1 emitida na noite de D−1**.

---

## 2. Arquitetura do modelo (pipeline v2.0)

### 2.1 Fluxo de dados

```
data_raw/ (Parquet do ONS, APIs de carga, ANEEL)
   │  etl_ons.py, etl_complementar.py   ← download com manifesto sha256
   ▼
tratamento.py → tratamento_macro.py → alvo_features.py → h1_carga_residual.py
   │  harmonização, agregação diária, janelas móveis estritamente passadas
   ▼
data_clean/modelagem/ (alvo_diario + features_diario_{eolica,solar})
   │  preparar_exante(): monta o que se saberia na noite de D−1
   ▼
treino semanal:  nível de referência (Ridge) → LightGBM quantílico (7 modelos)
   │  calibração: CQR nos últimos 120 dias do treino
   ▼
inferência diária: 7 quantis + intervalo de 90% ajustado pelo ACI
```

### 2.2 O modelo: LightGBM quantílico sobre um nível de referência

- **Por que quantis:** em vez de prever um número, treinamos **7 modelos LightGBM**, um por quantil (5%, 10%, 25%, 50%, 75%, 90%, 95%), com a perda quantílica (*pinball loss*). A mediana é o cenário central, e os extremos formam a faixa de incerteza.
- **Por que LightGBM:** captura bem o limiar e as interações (por exemplo, domingo × muito sol × demanda baixa) sem precisarmos especificá-las. Hiperparâmetros: `learning_rate` 0,05, `num_leaves` 15, `min_data_in_leaf` 20, 300 iterações, *bagging* e *feature fraction* de 0,9.
- **O "piso" de referência:** árvores de decisão **não extrapolam**: para uma capacidade instalada maior que qualquer uma vista no treino, elas repetem o valor do último galho. Numa auditoria anterior, 68–100% dos dias de teste estavam fora da faixa de capacidade do treino. Por isso, antes do LightGBM, um modelo linear (Ridge) calcula um **nível de referência**, e o LightGBM aprende só o desvio em relação a ele (`init_score`).
- **O que a validação descobriu sobre esse piso:** as variáveis estruturais (capacidade eólica, solar e de telhados, linhas, demanda média do ano) crescem juntas e funcionam como um único relógio. Quando deixamos a validação cruzada escolher a força da regularização numa grade mais ampla, ela escolheu **encolher os coeficientes quase a zero**. O piso virou essencialmente a **média recente da taxa**. Extrapolar a tendência da capacidade em linha reta errava mais do que não extrapolar, o que é coerente com o limiar e a oscilação do §1.2. As variáveis estruturais continuam disponíveis para o LightGBM.
- **Não cruzamento:** os 7 quantis de cada dia são ordenados e limitados a [0, 1].

### 2.3 Calibração da incerteza

Uma faixa "de 90%" só vale se o valor real cair dentro dela em ~90% dos dias. Dois mecanismos garantem isso:

1. **CQR (conformal quantile regression):** os quantis são treinados sem os últimos 120 dias do treino. Nesses 120 dias, medimos o quanto o valor real escapou da faixa bruta e alargamos ou estreitamos a faixa na medida exata para cobrir 90% do conjunto de calibração.
2. **ACI (adaptive conformal inference):** como a distribuição muda com o tempo, o CQR sozinho perde a calibração. A cada retreino semanal, o pipeline confere quantas previsões recentes ficaram fora da faixa e ajusta o nível alvo para cima ou para baixo, com passo pequeno. Só entram previsões cujo resultado já foi publicado (data ≤ D−2).

### 2.4 Protocolo de validação: walk-forward

- **Janela expansiva:** mínimo de 365 dias (eólica) ou 270 dias (solar) de treino; retreino a cada 7 dias; cada modelo prevê os 7 dias seguintes.
- ***Gap* de 1 dia:** para prever D, o treino termina em D−2, o último dia com resultado conhecido na noite de D−1.
- **Estatística:** comparação dia a dia entre modelos com o teste de Diebold-Mariano. Ele responde se a diferença de erro é grande demais para ser acaso, levando em conta que os erros de dias vizinhos são correlacionados.

---

## 3. Feature engineering e tratamento de leakage

### 3.1 A regra: só dados "ex-ante"

Cada feature passou por uma pergunta: **"esse valor já estaria publicado na noite de D−1?"** Medimos a latência real das fontes do ONS (§5.2): os dados medidos saem por volta das 19h com informação **até o dia anterior**. Por isso, na noite de D−1, a medição mais recente é de **D−2**.

| Grupo | Features | Versão usada | Por quê |
|---|---|---|---|
| Recurso (persistência) | vento medido, irradiância, fator de capacidade dos telhados | **D−2** | a medição de D−1 só sai em D |
| Demanda | anomalia da carga **programada** de D | publicada em D−1 | a carga observada de D seria oráculo |
| Reservatórios | nível de armazenamento (Nordeste e Sudeste) | **D−2** | o dado de D−1 não está fechado na hora |
| Estrutura | capacidades, interligação, demanda média de 365 dias, teto empírico de exportação | cadastro e janelas passadas | conhecidas de antemão |
| Calendário | sábado, domingo, feriados, pontes, harmônicos do ano | — | determinístico |
| H1 | `carga_residual_sin_min_frac` | publicada em D−1 | ver §4.2 |

**Implementação:** a função `preparar_exante()` aplica essas defasagens dentro do walk-forward e é **a mesma função** usada em produção. Todas as janelas móveis são estritamente passadas (`shift(1)` antes do `rolling`).

**Proxy solar para a eólica:** a irradiância só existe desde 2024. No pipeline eólico, ela foi trocada pelo fator de capacidade dos painéis de telhado (geração estimada pelo ONS ÷ capacidade cadastrada na ANEEL), que tem histórico desde 2021.

### 3.2 Vazamentos encontrados e removidos

| Variável | O problema | Tipo |
|---|---|---|
| `fc_potencial` (potencial ÷ capacidade) | o potencial = geração + corte, ou seja, contém o alvo | vazamento direto do alvo |
| `carga_liq_pot` (carga − potencial) | idem | vazamento direto do alvo |
| `val_programado` do ONS | a geração **programada** já desconta o corte que o operador decidiu. Num dia de amostra, previsão − programado = 110 GWh, contra ~146 GWh de corte real | vazamento pela decisão do operador |
| intercâmbio, geração hídrica e térmica do dia | decididas ao mesmo tempo que o corte | variável endógena |
| clima **observado** do próprio dia | uma versão antiga do walk-forward usava; inflava o desempenho em ~20% | *look-ahead* |
| nível dos reservatórios em D−1 | trocado por D−2 antes dos experimentos; impacto nulo, mas eliminado por princípio | *look-ahead* leve |

Também ficaram de fora, por não melhorar a previsão fora da amostra:

- um índice manual de sobreoferta, com pesos arbitrários impossíveis de estimar com estabilidade;
- um bloco macroeconômico e hidrológico (preços de combustíveis, atividade econômica, El Niño, bandeiras tarifárias), que piorou o erro fora da amostra em 9–15%.

---

## 4. Ciclo de experimentos (H1 a H4)

### 4.1 Regras do ciclo

- **Pré-registro:** os critérios de aceitação foram escritos no código **antes** de baixar os dados ou rodar.
- **Uma especificação por hipótese:** sem testar variantes até alguma passar.
- **Comparação pareada:** os mesmos dias de jan/2025 a ago/2026 (608 na eólica, 530 na solar), contra o modelo vigente.
- **Reprodutibilidade:** o braço de controle de cada teste tinha de reproduzir **exatamente** a baseline. O script para com erro se não reproduzir.
- **Critérios (por série):**
  - **K1:** erro absoluto médio da mediana menor, com Diebold-Mariano p < 0,05;
  - **K2:** Winkler de 90% (penaliza faixa larga e valor fora da faixa) menor, sem piora significativa;
  - **K3:** cobertura da faixa de 90% entre 88% e 92%.

### 4.2 H1: carga residual do SIN — aceita ✅

**Por que testamos:** se o ENE é sobreoferta do sistema inteiro, o modelo precisa de um sinal **nacional**, e as features eram todas regionais.

**A feature**, calculada para cada meia hora de D:

1. carga programada do SIN (soma dos 4 subsistemas), publicada pelo ONS em D−1;
2. menos a geração estimada dos telhados (fator de capacidade de D−2 × capacidade atual);
3. menos a **previsão** de geração eólica e solar do ONS para D (`val_previsao`, soma de ~549 usinas);
4. dividido pela carga programada.

A feature final é o **mínimo do dia**: o momento mais apertado. A especificação (mínimo e fração) foi fixada antes do teste. Como checagem física, o mínimo cai em mediana às **11h00–11h30**, a mesma hora do corte.

**Resultado:**

| Série | Erro da mediana | Winkler 90% | Cobertura |
|---|---|---|---|
| Eólica NE | 0,0713 → **0,0590** (−17,3%; p < 0,001) | 0,2693 → **0,2484** (−7,8%) | 90,3% → 91,0% |
| Solar NE | 0,1207 → **0,1093** (−9,5%; p < 0,001) | 0,5512 → **0,5080** (−7,8%) | 88,9% → 89,1% |

- A capacidade de distinguir dias com e sem corte subiu de 0,74 para 0,79 (eólica) e de 0,70 para 0,75 (solar).
- **Múltiplos testes:** o ciclo fez 8 testes (4 hipóteses × 2 séries). Com a correção de Bonferroni, que exige p < 0,006, a H1 continua significativa.

**Auditoria de vazamento da própria H1:**

- A previsão do ONS acompanha a energia **disponível** (correlação forte, R² = 0,90), não a energia efetivamente gerada depois do corte (R² = 0,73). Ela é anterior à decisão.
- A diferença entre previsão e programado acompanha o corte real. Isso confirma que o `val_programado` estava contaminado e que a `val_previsao` não está.
- 81 de 719 arquivos foram republicados com atraso. Refeito o teste sem eles, a H1 continua aceita (−13% e −7%).

**Decisão:** a feature entra no modelo, que vira a **v2.0**.

### 4.3 H2: previsão meteorológica (ECMWF) — rejeitada ❌

**Por que testamos:** o modelo usa vento e sol medidos em D−2. Trocar por uma previsão numérica para D parecia ganho certo.

**Como:**

- Fonte: Open-Meteo, API de rodadas anteriores, modelo europeu ECMWF.
- Variável `previous_day2`: a previsão emitida pelo menos 48 h antes de cada hora. A versão de 24 h usaria, para o fim do dia D, rodadas publicadas só depois das 23h30.
- Agregação: células de 0,25° com 80% da capacidade instalada, segundo o cadastro da ANEEL: 51 células eólicas, 25 solares e as capitais, para os telhados.
- As novas colunas foram **somadas** às antigas.

**Resultado:** a previsão é muito melhor que a persistência para prever o tempo (correlação com o vento real de 0,96, contra 0,69), mas **não melhorou o modelo de corte**: o erro mudou +1,2% (eólica) e −1,1% (solar), p ≥ 0,14.

**Leitura:** dado o balanço nacional da H1, saber melhor o clima **regional** não reduz o erro. A feature da H1 não é só clima: as previsões do ECMWF explicam apenas 38% dela. Não descartamos que três colunas a mais tenham adicionado ruído numa janela curta.

**Decisão:** fora do modelo. Menos insumos externos em produção.

### 4.4 H3: modelo em duas etapas (hurdle) — rejeitada ❌

**Por que testamos:** a v2.0 **nunca** prevê "corte zero"; em 100% dos dias sem corte na eólica, a mediana prevista ficou acima de zero.

**Como:** um classificador LightGBM estima a probabilidade de haver corte. Um segundo modelo, treinado só nos dias com corte, estima quanto. As duas saídas são combinadas numa única distribuição: se a probabilidade de corte é menor que 50%, a mediana prevista é zero. A calibração (CQR + ACI) é a mesma.

**Resultado:**

| | Eólica NE | Solar NE |
|---|---|---|
| Erro da mediana | +4,5% (p = 0,14) | +9,3% (p = 0,13) |
| Alarme falso (previu corte, não houve) | 100% → 34% | 94% → 50% |
| Falso zero (previu zero, houve corte) | 0% → **20%** | 2% → **24%** |

**Leitura:** a **distribuição do alvo mudou drasticamente do treino para o teste**, e o classificador quebrou. Até 2024, 74–87% dos dias não tinham corte; na janela de teste, só 24–30%. Treinado majoritariamente no regime antigo, o classificador subestimou a chance de corte: em média 11 a 33 pontos percentuais abaixo da frequência real em 2025. Como a mediana zera abaixo de 50%, esse viés virou falso zero, que para quem vende energia é o erro mais caro. O viés sumiu em 2026, quando o treino passou a ter o regime novo. A piora não foi significativa: a rejeição é por falta de ganho.

**Decisão:** fora do modelo.

**Erro de planejamento registrado:** uma métrica secundária (o quantil de 5% igual a zero em dia com corte) piora **por construção** nesse modelo. Isso deveria ter sido avisado no pré-registro.

### 4.5 H4: esquecimento gradual do passado — rejeitada ❌

**Por que testamos:** a H3 mostrou um modelo preso ao regime antigo. A hipótese era que dar menos peso a dados velhos resolveria.

**Como:** o peso de cada dia de treino cai pela metade a cada 180 dias de idade, nos dois estágios. A meia-vida foi fixada sem testar outras.

**Resultado:**

| | Eólica NE | Solar NE |
|---|---|---|
| Erro da mediana | +4,3% (p = 0,09) | 0,0% (p = 0,99) |
| Winkler 90% | **+8,4%, piora significativa** | −5,5%, melhora significativa |

**Leitura:** olhando o viés por semestre, o modelo base subestima em 2025 (o corte subiu) e superestima no início de 2026 (o corte recuou). O nível **oscila**, e um modelo que pesa o recente persegue o último pico e chega atrasado a cada virada. A explicação mais provável para a eólica piorar e a solar não, **não testada isoladamente**: com meia-vida de 180 dias, o semestre anterior (estação oposta) pesa mais que a mesma estação do ano passado, e a eólica tem sazonalidade forte.

**Decisão:** fora do modelo. A solar melhorou a faixa, mas não o erro central, e a regra exigia os três critérios.

### 4.6 Resumo do ciclo

| Hipótese | O que mudou | Resultado | Lição |
|---|---|---|---|
| H1 | dado novo nacional | ✅ entra | o problema é sistêmico |
| H2 | dado novo regional | ❌ | o clima regional é redundante depois do balanço |
| H3 | formato do modelo | ❌ | mudança na distribuição do alvo quebra o classificador |
| H4 | peso no tempo | ❌ | o nível oscila; perseguir o recente atrasa |

O erro que sobra vem do **nível geral do corte**, que muda entre semestres. Nenhuma das três rejeitadas o resolveu.

---

## 5. MLOps e esteira de produção

### 5.1 Princípio: produção = backtest

A esteira **não reimplementa** nada: chama o mesmo ETL, a mesma cadeia de tratamento e a mesma `preparar_exante()` do backtest, com a janela de datas estendida até D. Para isso, quatro ajustes no código compartilhado, cada um verificado com o walk-forward oficial reproduzido **idêntico**:

| Ajuste | Motivo |
|---|---|
| previsores viraram classes (antes eram funções `lambda`) | o modelo treinado precisa ser salvo em disco (~3,7 MB por série) |
| `preparar_exante()` extraída do walk-forward | produção e backtest usam a mesma transformação |
| janela e diretórios lidos de variáveis de ambiente (`PCD2_*`) | a janela avança todo dia; a produção usa pastas próprias |
| grade de datas estendida até D | D e D−1 ainda não têm carga verificada, mas precisam de linha de features |

**Teste de paridade** (`teste_producao_paridade.py`): rodamos a esteira "no passado", dia a dia, em 4 semanas de 2025 e 2026. Resultado: **28 de 28 dias idênticos** ao walk-forward oficial, em quantis, faixa e ajuste do ACI (tolerância de 10⁻¹²).

### 5.2 Latência das fontes do ONS (medida em 01/10/2026)

| Fonte | Quando sai | Disponível na noite de D−1? |
|---|---|---|
| Arquivos de restrição (vento, irradiância, corte realizado) e reservatórios | todo dia ~19h, com dados até o dia anterior | ✅ até D−2 |
| API de carga verificada (com telhados) | quase em tempo real | ✅ |
| Previsão de geração eólica/solar (`programacao_x_previsao`) | ~20h30 (mediana) | ✅ até 23h30 |
| API de carga programada de D | em medição | ⏳ |

### 5.3 Orquestração diária (`producao_diaria.py`)

1. **20h00:** confere se a previsão do ONS e a carga programada de D já saíram; repete a cada 15 minutos.
2. **Quando chegam (ou às 23h30):** ETL incremental (13 s), download das cargas (~2,5 min), tratamento (~1 min) e feature da H1. Total de ~4 min, com pico de 5,8 GB de RAM.
3. **Modelo:** retreina se começou uma nova semana na grade do walk-forward; senão, carrega o modelo salvo. O ajuste do ACI é reconstruído a partir do histórico de previsões.
4. **Saída:** uma linha num Parquet *append-only*, um log JSON (versão do código, sha256 dos arquivos, tempo de cada etapa) e uma notificação (mediana, pior caso, faixa de 90%, status).

### 5.4 Tratamento de nulos e falhas em produção

| Situação às 23h30 | O que acontece | Status |
|---|---|---|
| previsão do ONS ausente | feature da H1 = NaN; o LightGBM segue o ramo de ausentes aprendido no treino (o histórico tem NaN antes de out/2024) | ⚠️ degradada |
| carga programada ausente | usa a carga real do mesmo dia da semana anterior | ⚠️ degradada |
| medição de D−2 ausente | não emite previsão | ❌ falha, com o motivo |
| etapa do pipeline quebra | não emite; o log guarda o erro | ❌ falha |
| previsão já emitida | não reprocessa; republicações do ONS só vão para o log | — |

Os caminhos foram testados de ponta a ponta. O teste também revelou e corrigiu dois bugs: um caminho de log que quebrava fora do repositório e uma inicialização que pulava a cópia dos dados.

**Incidente registrado:** a primeira atualização incremental rodou sobre os dados do backtest e capturou revisões do ONS em dados antigos (nível de reservatório do Sudeste alterado em até 0,0025 ponto percentual). O retrato de 30/09 foi restaurado e preservado em `data_clean_backtest_2026-09-30/`, e a esteira passou a usar diretórios próprios.

---

## 6. Próximos passos

**Engenharia de dados e MLOps**

- Hospedar a esteira no GitHub Actions (cron às 20h de Brasília) com o estado num *bucket* de objetos: modelos, histórico de previsões e dados.
- Tornar incremental o download da carga programada: hoje baixa todo o histórico (~2,5 min por execução).
- Medir o horário de publicação da carga programada de D.
- Monitorar a cobertura das previsões degradadas: só 13 dias históricos sem a previsão do ONS.
- Reavaliar o modelo a cada trimestre com as previsões realmente emitidas em produção.

**Modelagem: só com dados novos, não com variações de algoritmo**

- O erro restante é o **nível do regime**. Novos ciclos devem buscar sinais estruturais que o expliquem: cronograma de entrada de linhas de transmissão, mudanças de procedimento do ONS, geração térmica obrigatória.
- Testar variações de algoritmo até alguma passar seria p-hacking.

**Limitações conhecidas**

- Não serve para planejamento de longo prazo: com a expansão projetada pelo plano oficial (PDE), as faixas não calibram, e o plano errou a capacidade solar em ~21% em 14 meses.
- Janela de avaliação de 20 meses.
- Setembro de 2026 sem previsões no histórico do ACI.

---

## Apêndice: reprodução

```bash
.venv/bin/python src/modelagem_probabilistica.py --wf      # baseline limpa
.venv/bin/python src/h1_carga_residual.py                   # v2.0 (saídas oficiais prob_wf_aci_H1_*)
.venv/bin/python src/h1_carga_residual.py --sens-revisao    # sensibilidade às republicações
.venv/bin/python src/h2_clima_previsto.py --baixar && .venv/bin/python src/h2_clima_previsto.py
.venv/bin/python src/h3_hurdle.py
.venv/bin/python src/h4_decaimento.py
.venv/bin/python src/teste_producao_paridade.py             # paridade esteira × backtest
.venv/bin/python src/producao_diaria.py --inicializar && .venv/bin/python src/producao_diaria.py
```
