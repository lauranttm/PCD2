---
tags: [relatorio, consolidado, curtailment]
data: 2026-09-23
cobertura: Fases 1 a 4 (Fase 5 contínua)
---
# Relatório consolidado: curtailment de renováveis no SIN (ONS)

> ⚠️ **Atualização 23/09 (sabatina):** as divergências com a Volt foram **resolvidas** (janela jan–ago; corte de agosto). Duas variáveis da Fase 4 continham o alvo e foram removidas. Três bases novas entraram: feriados, MMGD/GD e transmissão. O alvo está definido. Ver [[Sabatina e Revisão (pré-modelagem)]].

> **Escopo:** curtailment (constrained-off) eólico e fotovoltaico no Brasil, de out/2021 a set/2026, com dados abertos do ONS.
> **Safra dos dados:** coleta de 22/09/2026. O último dado publicado é de 21/09/2026 23:30.
> **Alvo:** GNRa (Geração Não Realizada Apurada) com razão `ENE` (sobreoferta energética).

---

## 1. Resumo executivo

1. **Volume:** entre out/2021 e ago/2026 foram cortados **78,07 TWh**, somando todas as razões: 55,81 TWh de eólica e 22,26 TWh de FV. Só a parcela ENE (sobreoferta) soma 41,94 TWh.
2. **O benchmark bate:** o acumulado até **jul/2026 é de 72,45 TWh**, contra 73,4 TWh da Volt Robotics (−1,3%). A diferença de +6,4% até agosto é explicada, da forma mais parcimoniosa, por um agosto ainda parcial na data da matéria. **Não há falha de agregação** (dupla contagem e erro de unidade foram testados e descartados).
3. **O ONS mudou a metodologia em set/2026:** introduziu o GNRa no dicionário, passou a incluir a geração em teste e republicou quase toda a série. **A FV de mai–dez/2024 ficou na safra antiga**, o que cria uma quebra estatisticamente detectável.
4. **A fonte tem um viés de zero estrutural:** a referência ausente é codificada como 0 e **subestima o GNRa em 0,3 a 0,9 TWh**. Isso se concentra nos primeiros anos e infla levemente a tendência.
5. **O curtailment é um fenômeno do meio-dia e do domingo:** 89% do corte **eólico** ocorre entre 8h e 16h (igual ao da FV), e aos domingos a taxa da FV NE chega a 39%, contra ~8% nos dias úteis. O motor é a sobreoferta solar somada à carga baixa, não o vento isoladamente.
6. **Implicações de modelagem:**
   - a resolução tem de ser **diária**, porque a FV mensal (29 meses) é inviável;
   - o alvo é uma **taxa inflada de zeros**, que pede modelo hurdle ou beta;
   - **capacidade e tempo são redundantes** (VIF > 100);
   - **a exportação é endógena** e não pode ser regressora.

---

## 2. O que foi feito, fase a fase

### Fase 1: Reconhecimento e auditoria
- **Encontrado:** só a restrição **FV** estava baixada (abr/2024 a set/2026, 30 arquivos, 2,94 mi linhas). Os arquivos são idênticos, byte a byte, à versão do ONS.
- **Verificações:** a grade semi-horária está completa, não há duplicatas nem registros fora do mês, e razão preenchida ⇔ limitação preenchida vale em 100% das linhas.
- **Descobertas:**
  - a FV **não existe na fonte antes de abr/2024** (HTTP 404 e ausência no CKAN); é ausência de dado, não lacuna de download;
  - mai–dez/2024 tem o **schema antigo**, de 15 colunas e sem GNRa;
  - o nulo aparece de duas formas (`''` e `<NA>`), e o nome do subsistema varia na caixa.
- **Ambiente:** `pyarrow` instalado no `.venv` do projeto.

### Fase 2: Aquisição (ETL)
- **Script:** `src/etl_ons.py`. As URLs vêm da API CKAN, o download é idempotente (compara o tamanho remoto), a escrita é atômica (`.part` + rename), há retry com backoff e validação pós-download.
- **Proveniência:** `data_raw/_manifest.csv` guarda sha256 e `Last-Modified` de cada arquivo, que é a safra.
- **Resultado:** 207 arquivos, ≈ 950 MB, **0 falhas**.

| Base | Cobertura | Linhas |
|---|---|---|
| Restrição eólica | out/2021 → set/2026 (60 meses) | 13,1 mi |
| Restrição FV | abr/2024 → set/2026 (30 meses) | 2,9 mi |
| Detalhe por usina, EOL e FV | idem | 79,8 mi + 19,6 mi |
| Capacidade de geração | snapshot de 22/09/2026 | 5.686 unidades geradoras |
| Balanço por subsistema (horário) | jan/2021 → set/2026 | 250.800 |
| EAR diário por subsistema | jan/2021 → set/2026 | 8.360 |

- **Evidência histórica:** versões dos dicionários de out/2025 e mai/2026 recuperadas da Wayback Machine, que documentam a mudança do GNRa.

### Fase 3: Tratamento e estruturação
- **Script:** `src/tratamento.py` (~1,5 min). **Saída:** 16 Parquets (212 MB) em `data_clean/`.
- **Tratamentos principais:**
  - remoção de 1.440 duplicatas exatas;
  - harmonização dos subsistemas das quatro bases para {N, NE, S, SE};
  - conversão de números que vinham como string (balanço e EAR de 2021–22);
  - determinação empírica do sinal do intercâmbio (> 0 = exporta).
- **Alvo:** o GNRa oficial. Onde ele falta, entra o proxy `max(ref − ger, 0)` sob limitação, validado com **erro de 2e-13 MW** em 3,4 mi semi-horas. Fora de restrição, GNRa = 0 (zero estrutural).
- **Agregação:** por **energia (MWh)**, somada a métricas intradiárias (pico, horas com ENE, centróide horário) e a uma tabela de perfil intradiário. Assim a forma do dia da FV não é achatada.
- **Capacidade cumulativa, com três denominadores:**
  - só operação comercial;
  - operação + teste;
  - **`cap_regra_ons_mw`**, que replica a regra do ONS para o numerador. **É o recomendado.**
- **Asserções que interrompem o pipeline se falharem, todas satisfeitas:**
  - conservação de massa exata entre os níveis (81,898596 TWh);
  - 100% da capacidade coberta pelo universo da restrição;
  - identidade do balanço fechando com resíduo mediano de 0 MW.
- **Painéis analíticos:** `painel_diario` e `painel_mensal`, com semântica explícita de **NaN ≠ 0**.

### Fase 4: EDA e sanidade
- **Scripts:** `src/validacao_detail.py` (conjunto × usina) e `src/eda.py` (17 tabelas e 9 figuras).
- **Conteúdo:**
  - teste contra o benchmark;
  - quantificação do viés de referência ausente;
  - descritivas e distribuição;
  - decomposição sazonal (STL);
  - efeito dia da semana;
  - perfil intradiário;
  - correlação (Pearson e Spearman) e VIF, mensal e diário;
  - teste de quebra de safra com placebo e controle.

### Fase 5: Documentação (contínua)
O vault `insights/` tem:
- Índice
- Notas das Fases 1–4
- Dicionário de Dados (8 tabelas)
- Quebras metodológicas (11 registros)
- Benchmark Volt Robotics
- Este relatório

---

## 3. Principais descobertas

### 3.1 Volume e benchmark
| Métrica | Volt Robotics | Este projeto |
|---|---|---|
| Total out/21–ago/26 | 73,4 TWh | 78,07 TWh (+6,4%) |
| Total out/21–jul/26 | — | **72,45 TWh (−1,3%)** |
| % ENE 2024 / 2025 / 2026 | 21 / 49 / 67 | 34 / 54 / 69 |
| Crescimento jan–ago 2026/2025 | +18,3% | +20,3% |
| Participação do NE | 95% | 85,6% (SE = 12,7%, FV de MG/SP) |

**Evolução anual (todas as razões, TWh):**

| 2021* | 2022 | 2023 | 2024 | 2025 | 2026** |
|---|---|---|---|---|---|
| 0,03 | 0,40 | 3,41 | 12,79 | 37,22 | 24,22 |

\* out–dez; \** jan–ago. O salto começa no 3º trimestre de 2023.

### 3.2 Estrutura temporal
- **Tendência > sazonalidade.** Na eólica NE, a taxa de corte tem força de tendência de 0,93 contra 0,48 de sazonalidade. O recurso (vento) é o inverso: 0,24 contra 0,78, com pico em setembro e vale em fevereiro. **O corte cresce por expansão estrutural da oferta; o vento só modula.**
- **A sazonalidade é multiplicativa:** a amplitude cresce com o nível, de ±0,5 p.p. em 2022 para ±4 p.p. em 2025–26.
- **Efeito dia da semana (p < 1e-59):**

| Taxa ENE média, NE | seg–sex | sáb | dom |
|---|---|---|---|
| Eólica | 4,6–5,7% | 9,9% | **17,7%** |
| FV | 7,8–9,2% | 19,2% | **39,4%** |
| Carga (GWh/dia) | 322–327 | 310 | 291 |

### 3.3 Dinâmica intradiária
- 89% do ENE eólico e 94% do FV ocorrem entre 8h e 16h. O centróide é 11,2 h (EOL) e 11,3 h (FV).
- Correlação horária ENE EOL × ENE FV: **0,88**. Entre as taxas diárias: **0,95**.
- O ENE eólico se correlaciona +0,50 com a geração solar e −0,34 com a carga.
- **Interpretação:** existe um motor sistêmico comum, a sobreoferta solar do meio-dia sobre a carga baixa.
- No pico (UFV NE, ago/2026, 9h30–12h30), **38–43% do potencial é cortado**, ≈ 3,5–3,9 GW.

### 3.4 Distribuição
- Há zeros em excesso: 43% dos dias na FV e 53% na eólica desde jul/2023.
- A assimetria é positiva (1,2–1,9), e a taxa é limitada a [0, 1].
- O máximo diário de ENE é 75% na FV NE, 80% na FV SE e 41% na eólica NE.

### 3.5 Multicolinearidade
- **Capacidade EOL × capacidade FV × tempo:** ρ = 1,00, VIF 130–247. É a mesma informação.
- **Exportação NE × recurso eólico:** ρ = 0,94. A exportação é consequência, portanto endógena.
- **EAR local × vizinho:** NE–N ρ = 0,87, VIF até 49.
- **Conjunto diário reduzido, todos com VIF < 3:** capacidade VRE, FC eólico, FC solar, carga, hidráulica, EAR SE, sábado e domingo.

### 3.6 Capacidade
- De out/2021 a set/2026: eólica **18,8 → 33,8 GW**; FV **3,95 → 22,4 GW** (universo ONS Tipo I/II).
- FC potencial (denominador ONS): eólica NE 0,44, S 0,33, N 0,50; FV 0,26–0,27. Todos fisicamente plausíveis.

---

## 4. Problemas encontrados

### 4.1 Na fonte (ONS): quebras metodológicas
Detalhes em [[Quebras metodológicas ONS]].

| # | Problema | Impacto | Status |
|---|---|---|---|
| Q-01 | **Mudança de metodologia em set/2026:** o GNRa entrou no dicionário, `val_geracao` passou a incluir usinas em teste, e a série foi republicada de 08 a 22/09 | Números anteriores a set/2026 (inclusive, possivelmente, os da Volt) usam outra safra | ✅ Safra congelada no manifesto; GNRa reproduzido independentemente |
| Q-02 | **FV mai–dez/2024 na safra antiga** (fev/2025), com schema de 15 colunas | FC 1,2 p.p. (NE) e 3,3 p.p. (SE) menor; o placebo não mostra diferença | ✅ Flag criada. ⏳ Dummy e sensibilidade no modelo |
| Q-03 | `dsc_restricao` só existe desde set/2025 | Serve só para análise qualitativa | declarado |
| Q-04 | O dicionário vigente da eólica `_detail` está **errado** (descreve outro arquivo) | Risco de interpretar mal as colunas | ✅ Uso da versão da Wayback de mai/2026 |
| Q-05 | FV inexistente antes de abr/2024 | Janela FV é metade da eólica | ✅ Decisão D1: análise separada |
| Q-06 | A geração em teste entra no numerador, mas não na capacidade comercial | FC inflado (até 10,6 na EOL SE) | ✅ `cap_regra_ons_mw` |
| Q-07 | A capacidade é um **snapshot** atual, com desativação incoerente (Belmonte) | Possível viés de sobrevivência | ✅ Não há evidência de viés material (o FC sobe em vez de cair) |
| Q-08 | "Potência efetiva" descrita como "nominal"; `id_ons` listado mas ausente | Ambiguidade | declarado |
| Q-09 | 288 CEGs mudaram de conjunto | Afeta a data de ativação no denominador | uso do mapeamento mais recente |
| Q-10 | Números como string em 2021–22 (balanço e EAR) | Quebra de tipo | ✅ Conversão com asserção |
| Q-11 | **Referência ausente codificada como 0** em 134 mil semi-horas restritas | GNRa subestimado em 0,3–0,9 TWh; tendência levemente inflada | ✅ Quantificado. ⏳ Banda de incerteza no modelo |

**Outros problemas de dado:**
- 1.440 duplicatas exatas (Serra do Mel A, nov/2021), removidas.
- Nome de subsistema e de usina com caixa inconsistente. A chave usada é sempre o `id_ons`.
- Cada base escreve os subsistemas de um jeito (padding, "SUDESTE", `SIN`, `PY`), e isso foi harmonizado.
- 16 valores de geração negativos (sinalizados) e 42 semi-horas restritas sem código de razão (marcadas como `SEM_RAZAO`).
- A **eólica SE** é um único conjunto (0,14% do GNRa), com recomendação de exclusão.

### 4.2 Metodológicos (erros de análise identificados e corrigidos)
- **STL sobre log(1+GNRa):** gerou sazonalidade espúria por causa dos zeros de 2021–22. Substituí pela STL mensal da **taxa**.
- **MSTL diária na FV:** sobreajustou (tendência retilínea, resíduo colapsado). Descartei e declarei a sazonalidade anual da FV como não identificável.
- **Carga líquida com geração verificada:** é endógena, porque a geração já vem cortada. Criei a versão com o **potencial**.
- **FC do mês de entrada:** a média mensal da capacidade gerava o artefato de FC 1,82. Passei a calcular o FC só sobre os dias com dado.

### 4.3 Técnicos e de ambiente
- `pyarrow` e `matplotlib` estavam ausentes e foram instalados no `.venv` do projeto.
- Não há Node.js, então o validador de paleta não rodou. Usei a paleta documentada como validada.
- **`data_raw/` e `data_clean/` não estão no `.gitignore`**: ≈ 1,2 GB poderiam ser versionados por engano.

---

## 5. Decisões validadas
- **D1:** eólica e FV são analisadas separadamente, e a FV começa em abr/2024, sem reconstrução retroativa.
- **D2:** o benchmark é a Volt Robotics (73,4 TWh, out/21–ago/26, todas as razões).
- **D3:** as bases `_detail` também foram baixadas.
- **D4:** o vault é `PCD2/insights/`, e `old/` fica fora do escopo.

## 6. Limitações e questões em aberto
- A divergência do **% ENE de 2024** (21% × 34%) **não foi explicada**. Não verifiquei se a Wayback tem parquets antigos.
- O critério de "dias críticos" da Volt não é reproduzível: dá 0 dias no diário e 121 em pelo menos uma semi-hora, contra 51 da Volt.
- A participação do NE (85,6% × 95%) diverge por uma provável diferença de definição.
- A sazonalidade anual da FV não é identificável com 30 meses.
- Hidráulica e térmica são decisões de despacho simultâneas ao curtailment. Correlação ≠ causalidade.

## 7. Próximos passos recomendados
1. **Coletar dados:** calendário de **feriados nacionais**, necessário por causa do efeito domingo, e eventualmente a série de **MMGD** (geração distribuída), provável motor do corte ao meio-dia.
2. **Modelar em resolução diária, no NE:**
   - alvo: taxa ENE com hurdle (logit + beta ou fracionário);
   - regressoras: um indicador de escala, FC eólico e solar, carga, um EAR, dummies de sábado, domingo e feriado, e `flag_safra_antiga`;
   - excluir a exportação;
   - validação temporal (rolling origin).
3. **Sensibilidade:** excluir 2021–22 (Q-11) e mai–dez/2024 (Q-02), e aplicar a banda de GNRa imputado.
4. **Repositório:** incluir `data_raw/` e `data_clean/` no `.gitignore`, e reexecutar `src/etl_ons.py` periodicamente para detectar republicações.

## 8. Mapa de artefatos
| Tipo | Local |
|---|---|
| Scripts | `src/etl_ons.py`, `src/tratamento.py`, `src/validacao_detail.py`, `src/eda.py` |
| Dados brutos e proveniência | `data_raw/`, `data_raw/_manifest.csv`, `data_raw/_logs/` |
| Dados tratados | `data_clean/*.parquet` (16), `data_clean/eda/*.csv` (17) |
| Figuras | `insights/figuras/*.png` (9) |
| Documentação | [[00 - Índice]] · [[Dicionário de Dados]] · [[Quebras metodológicas ONS]] · [[Benchmark Volt Robotics]] · [[Fase 1 - Auditoria inicial]] · [[Fase 2 - Aquisição ETL]] · [[Fase 3 - Tratamento]] · [[Fase 4 - EDA e Sanidade]] |
