---
tags: [sabatina, causalidade, macro, hidrologia, precos, regulacao, ood, placebo]
data: 2026-09-25
scripts: [src/etl_ons.py, src/etl_complementar.py, src/tratamento_macro.py, src/alvo_features.py, src/modelagem_causal.py]
---
# Sabatina causal: variáveis macro-climáticas, econômicas e regulatórias

> **Pergunta:** a falha de extrapolação estrutural da M3c ([[Sabatina Arquitetura de Modelagem]]) é viés de variável omitida? Se for, incluir clima, hidrologia, preços e regulação deveria **destravar** a previsão fora da amostra.
> **Resposta:** **não.** Nenhuma variante com o novo bloco supera a M3c base nos 8 testes fora da amostra, e nenhuma supera os seus **placebos**. Detalhes em §5 e §6.

## 0. Premissas contestadas antes de começar
1. **"Se falha em extrapolar, é variável omitida."** Não necessariamente. Confundimento enviesa a estimativa de **efeitos causais**. A falha de extrapolação vem de **falta de variação** na dimensão estrutural (uma única trajetória de expansão) e de **mudanças de regime**. Covariáveis contemporâneas que oscilam **dentro** da faixa histórica (chuva, preços) não informam como o sistema responde a uma capacidade **nunca vista**.
2. **"Adicionar causalidade real."** Adicionar variáveis não é inferência causal. Isso exige um grafo causal (DAG). Pelo DAG:
   - **ENSO** age sobre o corte **através** de chuva, vento e irradiância, que já medimos. Com esses mediadores no modelo, o efeito direto do ENSO é ~0 por construção.
   - **CMO e PLD** são **mediadores**. São saídas do mesmo DESSEM que decide o corte (o CMO vai ao piso quando sobra energia). Não vazam no tempo, porque são publicados em D−1, mas incluí-los bloqueia a leitura causal das demais variáveis.
3. **Controle obrigatório: placebo.** Vinte blocos de séries AR(1) **sintéticas** com a mesma persistência (φ) e escala de cada variável real. Um ganho que o placebo também produz é grau de liberdade ou regularização, não informação.

## 1. Variáveis incorporadas, fontes e defasagens (conjunto de informação D−1)
| Eixo | Variável | Fonte | Valor usado para o dia D |
|---|---|---|---|
| Hidrologia | ENA bruta e armazenável (% MLT), própria e do SE, média de 7 d | ONS `ena-diario-por-subsistema` | **D−2** |
| Hidrologia | EAR (%) próprio e do SE | ONS `ear-diario-por-subsistema` | **D−2** (corrige o d−1 das sabatinas anteriores: o EAR de D−1 ainda não está apurado quando se programa D) |
| Hidrologia | Energia vertida **turbinável** (MWmed), própria e SIN | ONS `energia-vertida-turbinavel` | **D−2** |
| Clima | ONI (Niño 3.4, média trimestral **centrada**) | NOAA CPC `oni.ascii.txt` | estação centrada em mês(D)−2 (a centrada em m−1 só fecha no fim de m) |
| Custo térmico | CVU mediano e p25 das térmicas (R$/MWh), menor revisão do PMO | ONS `cvu-usitermica` | semana operativa de D. Semana ausente (20–26/09/2025): último publicado |
| Geopolítica | Brent (US$/bbl) | IPEA `EIA366_PBRENT366` (EIA RBRTE) | último pregão ≤ D−2 |
| Geopolítica | Henry Hub (US$/MMBtu) | EIA `RNGWHHDd.xls` | último pregão ≤ D−2 |
| Macro | IBC-Br e produção industrial, **var. 12 meses** (sem ajuste sazonal: o X-13 revisa o passado) | BCB SGS 24363 e 21859 | mês(D)−3 |
| Carga ex-ante | Carga **programada** (previsão do próprio ONS para D) | API ONS `/cargaprogramada` | D. Nos 4 dias sem dado: carga verificada de D−7 |
| Regulação | `pos_lei14300` (07/01/2023) e `fio_b_pct` (15/30/45/60%) | Lei 14.300/2022 | D |
| Regulação | `pos_apagao_2023` (16/08/2023): ONS reduz a exportação do NE e a participação de EOL/UFV | ONS; Agência Brasil | D |
| Regulação | Bandeira tarifária (nível 0–4 e adicional em R$/MWh) | ANEEL `bandeira-tarifaria-acionamento` | mês de D (anunciada no mês anterior) |
| Mediadores | CMO semi-horário (mínimo e médio do dia), PLD médio diário | ONS `cmo-semi-horario` (DESSEM); CCEE `pld_media_diaria` | D (ex-ante). **Não imputados**: NaN nativo no GBM |
| Rigidez operativa | fração da energia restrita sob "controle de fluxo/inequação" e nº de restrições (NLP por regras sobre `dsc_restricao`) | ONS restrição (desde set/2025) | D−2 |

**Não virou variável: Portaria MME 140/2026.** A verificação mostrou que ela foi publicada em 21/07/2026, compensa cortes de 01/09/2023 a 25/11/2025 por **indisponibilidade externa ou confiabilidade, e não por sobreoferta (ENE)**, e é um mecanismo **financeiro ex post**. Não há canal causal para o despacho ENE, e ela é posterior a todos os cortes de teste (seria uma coluna de zeros no treino).

**Atas do CMSE:** não foram processadas. O `dsc_restricao` é a fonte estruturada e oficial do mesmo fenômeno. Na janela em que existe, o índice extraído dele **não tem sinal** (EOL NE ρ = −0,10, p = 0,06; UFV NE ρ = −0,06, p = 0,26; n = 384).

## 2. Defeitos encontrados na própria implementação (e corrigidos)
| # | Defeito | Como apareceu | Correção |
|---|---|---|---|
| Q-17 | A CCEE publica **dias repetidos** de PLD (19/01–20/02/2023) | o merge duplicou 24 linhas e **desalinhou uma Series** a jusante (anomalia de carga calculada contra o dia errado) | dedup com prova de identidade; **asserção de chave única depois de cada merge**; anomalia vira coluna antes do merge |
| Q-18 | O CSV de bandeiras da ANEEL é UTF-8; decodificá-lo como latin-1 gerava "escassez hã­drica" | a validação do mapa de categorias falhou | decodifica UTF-8, latin-1 como fallback |
| Q-19 | ENA de anos antigos vem como **string** (mesma quebra Q-10) | erro de tipo no Parquet | conversão estrita, falha se algo não converter |
| Q-20 | A API do BCB devolve HTML com **status 200** de forma intermitente | `JSONDecodeError` | retentativa com validação de JSON |
| — | Defasagem **posicional** (`shift(2)`) | revisão de código: um dia faltante faria "lag2" virar "lag3" | defasagem **por calendário** |
| — | Estágio 1 **singular** na UFV (nº de condição = ∞) | `pos_lei14300` e `pos_apagao_2023` são constantes na janela FV | guarda de variância nula no treino |

## 3. Colinearidade do novo bloco
Estágio 1 da variante B, NE: 20 variáveis.
| | EOL | UFV |
|---|---|---|
| Nº de condição (padronizado) | 53 | ∞ (colunas constantes), 0 depois da guarda |
| α da Ridge (CV temporal) | 1.000 | 0,001 |
| Graus de liberdade efetivos | **7,4** de 20 | 18,0 de 20 (quase sem encolhimento → sobreajuste) |
| VIF > 10 | capacidades (167–211), GD (184), `fio_b_pct` (59), dummies de regime (21–23), EAR (26–33), interligação (18) | capacidades (57–63), GD (183), `fio_b_pct` (29), EAR (26–42), interligação (33) |
| ρ(tempo) > 0,75 | capacidades, GD, carga, interligação, **`fio_b_pct` 0,98**, **dummies 0,76–0,84** | idem, e CVU mediano 0,86 |

**Leitura:** as variáveis regulatórias são **degraus no tempo** e se somam à colinearidade "tudo cresce junto" em vez de trazer informação ortogonal. As hidrológicas, de preço e de clima têm VIF baixo (2–7) e são quase ortogonais ao tempo, mas oscilam dentro da faixa histórica. Tratamento testado:
- (B) Ridge com todo o bloco;
- (B2) só a hidrologia no estágio 1, pelo DAG;
- (B3) **PCA(3) do bloco macro, ajustada só no treino**.

## 4. Variantes
- **A:** M3c base.
- **B:** estrutura + bloco macro lento no estágio 1, com o bloco rápido no GBM.
- **B+m:** B com mediadores.
- **B2:** estágio 1 só com a hidrologia (DAG).
- **B3:** estágio 1 com PCA do bloco macro.
- **D:** ex-ante estrito (clima de D−2 e carga programada).
- **C/C2:** 20 placebos casados com B e B2.

## 5. Quadro de métricas: teste fora da amostra (modelo congelado, 100% dos dias fora do suporte)
Ponderadas pelo potencial. R²_OOS em relação à **média do treino** e em relação à **persistência** (P0). p-valores de Diebold-Mariano bilaterais, HAC com 14 defasagens.

| Série / corte | Modelo | RMSE | MAE | Viés de energia | R²_OOS (média do treino) | R²_OOS (persistência) | p DM × P0 | p DM × A |
|---|---|---|---|---|---|---|---|---|
| EOL NE dez/24 | P0 | 0,0951 | 0,0798 | +19,0% | 0,487 | 0 | — | <0,001 |
| | **A** | **0,0750** | **0,0624** | +24,3% | **0,681** | **0,377** | <0,001 | — |
| | B | 0,0806 | 0,0668 | −17,8% | 0,632 | 0,281 | <0,001 | 0,197 |
| | B2 | 0,0720 | 0,0602 | +8,1% | 0,706 | 0,427 | <0,001 | 0,096 |
| | B3 | 0,0728 | 0,0610 | +2,0% | 0,699 | 0,414 | <0,001 | 0,431 |
| EOL NE jun/25 | P0 | 0,1002 | 0,0807 | −28,1% | 0,490 | 0 | — | <0,001 |
| | **A** | **0,0716** | **0,0594** | −18,5% | **0,739** | **0,489** | <0,001 | — |
| | B | 0,0783 | 0,0640 | −28,1% | 0,688 | 0,388 | <0,001 | **0,005 (pior)** |
| | B2 | 0,0765 | 0,0627 | −24,6% | 0,702 | 0,416 | <0,001 | **0,002 (pior)** |
| | B3 | 0,0740 | 0,0611 | −16,4% | 0,721 | 0,454 | <0,001 | 0,222 |
| EOL N dez/24 | A | 0,1058 | 0,0802 | −8,1% | 0,457 | 0,208 | <0,001 | — |
| | B | 0,1075 | 0,0807 | −8,9% | 0,440 | 0,183 | <0,001 | 0,560 |
| | B2 | 0,1030 | **0,0755** | −14,8% | 0,485 | 0,249 | <0,001 | **<0,001 (melhor)** † |
| | B3 | **0,1007** | 0,0761 | −4,3% | **0,508** | **0,283** | <0,001 | **<0,001 (melhor)** † |
| EOL N jun/25 | **A** | **0,0965** | **0,0772** | +25,7% | **0,488** | **0,381** | <0,001 | — |
| | B | 0,1151 | 0,0932 | +36,3% | 0,271 | 0,119 | 0,032 | **<0,001 (pior)** |
| | B2 | 0,1202 | 0,0990 | +42,5% | 0,205 | 0,039 | 0,270 | **<0,001 (pior)** |
| | B3 | 0,1176 | 0,0959 | +45,9% | 0,239 | 0,081 | 0,165 | **0,002 (pior)** |
| EOL S dez/24 | **A** | 0,0731 | **0,0460** | −36,7% | 0,377 | 0,738 | <0,001 | — |
| | B | 0,0738 | 0,0495 | −26,4% | 0,365 | 0,733 | <0,001 | **0,014 (pior)** |
| | B2 | 0,0719 | 0,0472 | −29,0% | 0,396 | 0,747 | <0,001 | 0,152 |
| | B3 | 0,0719 | 0,0477 | −26,9% | 0,397 | 0,747 | <0,001 | 0,083 |
| EOL S jun/25 | A | 0,0813 | 0,0497 | −60,7% | 0,385 | 0,162 | <0,001 | — |
| | B | 0,0785 | 0,0493 | −51,6% | 0,427 | 0,219 | <0,001 | 0,712 |
| | B2 | 0,0820 | 0,0509 | −59,2% | 0,374 | 0,147 | <0,001 | 0,074 |
| | B3 | 0,0868 | 0,0528 | −72,2% | 0,298 | 0,044 | 0,002 | **0,006 (pior)** |
| UFV NE jun/25 | **A** | **0,1404** | **0,1113** | −23,1% | **0,564** | **0,384** | <0,001 | — |
| | B | 0,2276 | 0,1660 | −75,9% | −0,147 | −0,618 | 0,110 | **<0,001 (pior)** |
| | B2 | 0,1921 | 0,1463 | −59,1% | 0,183 | −0,154 | 0,623 | **<0,001 (pior)** |
| | B3 | 0,1433 | 0,1142 | −20,9% | 0,546 | 0,359 | <0,001 | 0,287 |
| UFV SE jun/25 | **A** | **0,1495** | **0,1238** | +29,4% | **0,569** | **0,401** | <0,001 | — |
| | B | 0,1959 | 0,1444 | −40,8% | 0,260 | −0,029 | 0,659 | 0,235 |
| | B2 | 0,2344 | 0,1989 | +84,2% | −0,059 | −0,472 | 0,001 | **<0,001 (pior)** |
| | B3 | 0,2068 | 0,1744 | +71,7% | 0,176 | −0,147 | 0,032 | **<0,001 (pior)** |

† No teste EOL N dez/24, **a mediana dos placebos alcança o mesmo MAE** (0,0755, p empírico = 0,52): o ganho é reproduzido por séries aleatórias.

**Médias sobre os 8 testes:**
| Modelo | RMSE | MAE | Viés médio | |Viés| médio | R²_OOS (média do treino) | R²_OOS (P0) | Melhor que P0 (p < 0,05) | Melhor que A | Pior que A |
|---|---|---|---|---|---|---|---|---|---|
| P0 persistência | 0,1300 | 0,1078 | +39,8% | 51,5% | 0,115 | 0 | — | 0 | 8 |
| **A M3c base** | **0,0991** | **0,0763** | −8,5% | **28,3%** | **0,532** | **0,393** | **8/8** | — | — |
| B causal | 0,1196 | 0,0892 | −26,7% | 35,7% | 0,367 | 0,160 | 6/8 | 0 | **4** |
| B+m mediadores | 0,1176 | 0,0872 | −26,3% | 33,7% | 0,391 | 0,187 | 6/8 | 0 | 2 |
| B2 hidrologia (DAG) | 0,1190 | 0,0926 | −6,5% | 40,2% | 0,374 | 0,175 | 5/8 | 1† | **4** |
| B3 PCA macro | 0,1092 | 0,0854 | −2,6% | 32,5% | 0,448 | 0,279 | 6/8 | 1† | 3 |
| D ex-ante estrito | 0,1239 | 0,0926 | −29,6% | 34,7% | 0,325 | 0,097 | 6/8 | 0 | **5** |

## 6. Inferência: a causalidade destravou a extrapolação?
| Teste | B (causal) | B2 (DAG) | B3 (PCA) |
|---|---|---|---|
| Testes em que o MAE supera A | 1/8 | 2/8 | 2/8 |
| Teste do sinal (H1: melhor que A) | p = 0,996 | p = 0,965 | p = 0,965 |
| Fisher dos p unilaterais (H1: melhor que A) | p = 0,9997 | p = 0,049 ‡ | p = 0,132 |
| MAE médio em relação a A | **+13,6%** | **+15,2%** | **+9,1%** |
| Posição contra os 20 placebos (p empírico, por teste) | 0,05–0,81 (só 1 de 8 < 0,05) | 0,05–0,95 (só 1 de 8 < 0,05) | — |

‡ O Fisher pressupõe testes **independentes**, e os 8 não são: os cortes compartilham o mesmo período de teste. O p = 0,049 é **anticonservador** e vem quase todo de um único teste em que o placebo empata. **Não é evidência.**

**Veredito:** **não.** A inserção do bloco macro-climático, econômico e regulatório **não destravou** a extrapolação estrutural. Ela piorou o erro fora da amostra em média (+9% a +15% de MAE) e não se distingue de variáveis aleatórias com a mesma persistência. A hipótese de viés de variável omitida como causa da falha OOD está **refutada** para este conjunto de dados.

**Por quê:**
1. **As variáveis novas oscilam dentro da faixa histórica** (ENA, Brent, CVU, ENSO). Explicam variância **dentro** do suporte, e a falha OOD está na dimensão estrutural.
2. **As variáveis regulatórias são degraus no tempo** (ρ = 0,76–0,98). Competem com a capacidade na Ridge e **redistribuem** a extrapolação, o que aumenta a variância. Na UFV, com 29 meses, o estágio 1 com 20 variáveis sobreajusta (18 graus de liberdade efetivos).
3. **A informação que falta é sobre o futuro estrutural**, não sobre o presente: expansão planejada de geração e transmissão, limites operativos de intercâmbio e política operativa. São **cenários exógenos**, não covariáveis históricas.

## 7. Operacional (walk-forward NE, gap de 1 d): o custo do oráculo
| | EOL NE MAE | UFV NE MAE | DM × A |
|---|---|---|---|
| A (clima e carga **observados** em D) | 0,0301 | 0,0887 | — |
| B causal | 0,0318 | 0,0959 | EOL: pior (p = 0,003) |
| B+m mediadores | 0,0311 | 0,0924 | empate |
| B2 / B3 | 0,0313 / 0,0315 | 0,0917 / 0,0903 | EOL: pior (p = 0,015 / 0,010) |
| **D ex-ante estrito** (clima de D−2 e carga programada) | **0,0366** | **0,1070** | **pior (p < 0,001)** |
| P0 persistência | 0,0495 | 0,1367 | |

**Achado que corrige as sabatinas anteriores:** o desempenho operacional reportado usava o **oráculo meteorológico** (clima de D observado), o que o superestimava em **~20%**. Com a informação que o ONS realmente tem em D−1 (variante D), o ganho sobre a persistência cai de 39% para **26%** (EOL) e de 35% para **22%** (UFV). Continua significativo, e o próximo ganho real depende de **previsão meteorológica** (NWP/ERA5-forecast) como entrada.

## 8. Recomendações
1. **Manter a M3c base (A)** como arquitetura. O bloco macro fica **disponível** (`macro_diario.parquet`), mas **fora** do modelo de produção.
2. **Reportar sempre a variante D** (ex-ante estrito) como métrica operacional honesta.
3. Para **cenários inéditos**: modelagem **condicional a cenários** (plano decenal da EPE, obras de transmissão, limites operativos), com bandas de incerteza, e não extrapolação de covariáveis históricas.
4. **Não usar** a Portaria 140/2026 como variável explicativa do corte ENE, porque ela não tem canal para o despacho.

## Fontes
- Portaria MME 140/2026: [Mattos Filho](https://www.mattosfilho.com.br/unico/compensacao-geracao-eolica-solar/) · [CNN Brasil](https://www.cnnbrasil.com.br/infra/mme-regulamenta-compensacao-por-cortes-de-geracao-de-energia-eolica-e-solar/) · [Delfos](https://www.delfos.energy/pt/blog-posts/compensacao-por-curtailment-140-2026)
- Apagão de 15/08/2023 e medidas do ONS: [ONS](https://www.ons.org.br/Paginas/Noticias/Ocorr%C3%AAncia-no-SIN-em-15-de-agosto-de-2023.aspx) · [Agência Brasil](https://agenciabrasil.ebc.com.br/geral/noticia/2023-08/apagao-motivou-ons-determinar-restricao-do-fluxo-de-energia) · [Poder360](https://www.poder360.com.br/governo/ons-reduz-repasse-de-energia-do-nordeste-para-o-resto-do-pais/)
- Lei 14.300/2022 e Fio B: [Canal Solar](https://canalsolar.com.br/consumidores-60-do-fio-b-2026/) · [Neosolar](https://www.neosolar.com.br/aprenda/saiba-mais/lei-14300-marco-legal-geracao-distribuida)
- Dados: ONS (dados.ons.org.br: ENA, EAR, vertimento, CVU, CMO; apicarga.ons.org.br), CCEE (dadosabertos.ccee.org.br: `pld_media_diaria`), ANEEL (dadosabertos.aneel.gov.br: bandeiras), NOAA CPC (ONI), BCB SGS (24363, 21859), IPEA (Brent), EIA (Henry Hub).
