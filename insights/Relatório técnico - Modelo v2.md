---
title: "Previsão probabilística do curtailment por sobreoferta (ENE) no SIN: relatório técnico do modelo v2.0"
subtitle: "Formulação, protocolo ex-ante, ciclo de hipóteses pré-registradas (H1–H4) e esteira de produção"
date: 2026-10-01
lang: pt-BR
---

# Previsão probabilística do curtailment por sobreoferta (ENE) no SIN

**Relatório técnico do modelo v2.0.** Dados abertos do ONS, out/2021–set/2026. Código em `src/`; notas de cada etapa no vault `insights/`. Todos os números citados vêm dos arquivos de resultado em `data_clean/eda/` (retrato de dados congelado em 30/09/2026).

---

## Sumário

1. Introdução e formulação do problema
2. Arquitetura do modelo base (v2.0)
3. Engenharia de features
4. O ciclo de experimentação (H1–H4)
5. MLOps e esteira de produção
6. Limitações e próximos passos

Apêndice A. Notação e métricas · Apêndice B. Reprodução

---

## 1. Introdução e formulação do problema

### 1.1 O fenômeno

O *constrained-off* por razão energética (ENE) é a redução de geração eólica ou fotovoltaica determinada pelo ONS quando a oferta do sistema excede a demanda e não há como absorver ou exportar o excedente. Na base do ONS, 100% das semi-horas de ENE são justificadas como "controle de frequência do SIN". O fenômeno cresceu de forma acentuada: segundo o benchmark externo usado na validação (Volt Robotics), o ENE respondeu por cerca de 21% da energia cortada em 2024 e por 67% em 2026, e o Nordeste concentra 95% do total. A reconstrução feita aqui reproduz esse benchmark em 72,45 contra 73,4 milhões de MWh (out/2021–jul/2026, todas as razões), sem dupla contagem entre as bases por conjunto e por usina.

### 1.2 Variável-alvo e ponderação

Para a fonte $f \in \{\text{EOL}, \text{UFV}\}$, o subsistema $s$ e o dia $d$:

$$
y_{f,s,d} \;=\; \frac{\mathrm{GNRa}^{\mathrm{ENE}}_{f,s,d}}{P_{f,s,d}},
\qquad P_{f,s,d} = G_{f,s,d} + \mathrm{GNRa}^{\mathrm{total}}_{f,s,d},
$$

em que $G$ é a geração verificada, $\mathrm{GNRa}$ a geração não realizada apurada pelo ONS e $P$ a energia potencial. A taxa é escolhida no lugar da energia porque torna comparáveis dias com capacidades instaladas muito diferentes: a capacidade eólica e solar do Nordeste mais que dobrou na janela. O alvo é limitado a $[0,1]$, tem massa em zero (ver §4.4) e cauda à direita.

O peso de treino é a exposição

$$
w_{f,s,d} = P_{f,s,d}\,\bigl(1 - \rho_{f,s,d}\bigr),
$$

com $\rho$ a fração de semi-horas restritas cuja geração de referência o ONS publica como ausente. O ONS codifica essas referências ausentes como zero, o que subestima o GNRa em 0,3–0,9 TWh no período. O viés é tratado por peso e por exclusão, nunca por imputação no alvo. Um dia é **apto** quando $P>0$, o dia está completo e $\rho \le 0{,}5$. O conjunto EOL-SE (um único conjunto, 0,14% do potencial) é excluído. Na avaliação, as perdas são ponderadas por $P$ (energia em jogo).

### 1.3 Escopo

- **Espacial:** as séries de interesse são **EOL NE** e **UFV NE**. As demais (EOL N, EOL S, UFV SE) aparecem nos testes fora da amostra.
- **Temporal:** a eólica tem dados a partir de out/2021. A solar só existe na fonte desde **abr/2024**; antes disso, a base devolve 404, e não há reconstrução retroativa. As duas fontes têm pipelines de features **separados**: numa matriz única, a ausência de irradiância antes de 2024 truncaria 30 meses do histórico eólico.
- **Horizonte:** o produto principal é a previsão **D+1 emitida na noite de D−1**. Horizontes de planejamento (meses a anos) foram avaliados à parte e reprovados (§6.1).

### 1.4 Diagnóstico físico: um fenômeno sistêmico e de limiar

Três evidências orientam a modelagem:

1. **Não é um gargalo regional.** Depois do apagão de ago/2023, nos dias com ENE > 20%, a exportação NE→SE fica **mais longe** do teto empírico (saturação de 0,35 na EOL e 0,48 na UFV) do que nos dias sem corte (0,51 e 0,60). O excedente não é exportado porque o SE também está sobreofertado. O estrangulamento de rede aparece em outras razões de corte (REL/CNF), não no ENE.
2. **Não depende de manutenção programada.** Desde set/2025, 99,5% da energia cortada por indisponibilidade externa (REL) cita uma solicitação de intervenção (SGI); no ENE, 0%.
3. **Comportamento de limiar e não estacionariedade.** O corte é praticamente nulo enquanto a sobreoferta sistêmica não cruza um nível, e cresce rapidamente depois disso. A proporção de dias sem corte caiu de 87% (EOL NE, antes de 2025) para 30% na janela de teste. O nível médio também **oscila**: a taxa ponderada da EOL NE foi de 0,061 (2025 S1) para 0,127 (2025 S2), 0,102 (2026 S1) e 0,161 (jul–ago/2026). Uma relação linear e estável com variáveis de escala (capacidade, carga média) é implausível.

O perfil intradiário reforça a leitura sistêmica: o centróide horário do ENE fica perto das 11h **também na eólica**, cujo recurso não tem pico ao meio-dia. O motor comum é o pico solar (centralizado e distribuído) somado à demanda do SIN.

---

## 2. Arquitetura do modelo base (v2.0)

### 2.1 Visão geral

$$
\hat{Q}_\tau(\mathbf{x}) \;=\; \underbrace{\hat\beta_0 + \mathbf{z}^\top\hat{\boldsymbol\beta}}_{\text{Ridge (estágio 1)}} \;+\; \underbrace{F_\tau(\mathbf{x})}_{\text{LightGBM quantílico (estágio 2)}},
\qquad \tau \in \{0{,}05;\,0{,}10;\,0{,}25;\,0{,}50;\,0{,}75;\,0{,}90;\,0{,}95\}
$$

| Componente | Especificação |
|---|---|
| Estágio 1 | Ridge sobre o bloco estrutural padronizado $\mathbf{z}$; $\alpha$ escolhido por CV temporal interna (`TimeSeriesSplit(4)`, MAE ponderado), grade $10^{-3}$ a $10^{7}$ |
| Estágio 2 | um LightGBM com perda *pinball* por $\tau$, `init_score` = estágio 1; `learning_rate` 0,05, `num_leaves` 15, `min_data_in_leaf` 20, `feature_fraction` 0,9, `bagging_fraction` 0,9, $\lambda_2 = 1$, 300 iterações |
| Não cruzamento | ordenação dos 7 quantis por observação; recorte em $[0,1]$ |
| Calibração | CQR (split conformal) nos últimos 120 dias do treino + ACI online |
| Protocolo | walk-forward com janela expansiva (mínimo de 365 dias na EOL e 270 na UFV), retreino a cada 7 dias, horizonte de 7 dias, *gap* de 1 dia (o último dia de treino é D−2) |

### 2.2 Por que dois estágios, e por que o estágio linear virou um nível

A motivação original do estágio linear era a extrapolação: árvores são constantes por partes e não extrapolam. Numa auditoria anterior, entre 68% e 100% dos dias de teste estavam fora do suporte do treino em capacidade instalada.

O bloco estrutural (capacidades EOL, UFV e GD, capacidade de interligação, carga média de 365 dias e teto empírico de exportação) tem **VIF de até 123** e $\rho \ge 0{,}98$ com o tempo. Os efeitos individuais **não são identificáveis**: num *bootstrap* de blocos móveis de 30 dias, os coeficientes padronizados de OLS invertem de sinal em 15–46% das réplicas. A Ridge estabiliza por encolhimento, não por identificação.

O achado decisivo veio quando a grade de $\alpha$ foi estendida. A grade original terminava em $10^{3}$, e o ótimo estava na borda. Com a grade estendida, a CV temporal escolhe $\alpha \approx 10^{6}$–$10^{7}$, e o MAE de validação cai monotonicamente com $\alpha$ (EOL NE: 0,0203 com $\alpha = 10^3$, contra 0,0144 com o estágio reduzido ao intercepto). Com $\alpha \to \infty$, $\hat{\boldsymbol\beta} \to \mathbf{0}$, e o estágio 1 degenera para a **média ponderada de $y$ no treino**.

A interpretação correta não é "a estrutura é irrelevante". É que **extrapolar linearmente a tendência estrutural erra mais do que não extrapolar**: o fenômeno é de limiar e o nível oscila (§1.4). A narrativa anterior de que o estágio linear "eliminava a deriva fora da amostra" era um artefato da grade truncada, e foi retirada. O estágio 1 permanece no pipeline como nível de referência (`init_score`); a informação estrutural continua disponível ao estágio 2 como feature.

### 2.3 Calibração conformal

**CQR** (Romano, Patterson & Candès, 2019). Com $(\hat q_{\mathrm{lo}}, \hat q_{\mathrm{hi}}) = (\hat Q_{0{,}05}, \hat Q_{0{,}95})$ ajustados sem os últimos $n = 120$ dias do treino, os escores de não conformidade no conjunto de calibração são

$$
E_i = \max\{\hat q_{\mathrm{lo}}(\mathbf{x}_i) - y_i,\; y_i - \hat q_{\mathrm{hi}}(\mathbf{x}_i)\},
$$

e o intervalo é

$$
\bigl[\hat q_{\mathrm{lo}}(\mathbf{x}) - \hat Q_{1-\alpha_t},\; \hat q_{\mathrm{hi}}(\mathbf{x}) + \hat Q_{1-\alpha_t}\bigr] \cap [0,1],
\qquad \hat Q_{1-\alpha} = \text{quantil}_{\lceil (1-\alpha)(n+1)\rceil / n}(E).
$$

**ACI** (Gibbs & Candès, 2021). Sob mudança de distribuição, a garantia marginal do split conformal (que supõe permutabilidade) não vale. O nível é adaptado online:

$$
\alpha_{t+1} = \alpha_t + \gamma\,\bigl(\alpha - \mathrm{err}_t\bigr),\qquad \alpha = 0{,}10,\ \gamma = 0{,}005,
$$

com $\mathrm{err}_t = \mathbb{1}\{y_t \notin \hat C_t\}$. A realimentação respeita o conjunto de informação: em cada origem $t_0$, só entram as previsões com data $\le t_0 - 2$, cujo resultado já está publicado.

---

## 3. Engenharia de features

### 3.1 Princípio: conjunto de informação de D−1

Toda feature foi auditada contra a pergunta: *o valor estaria publicado na programação de D, feita em D−1?* A latência foi medida na prática (§5.2). Consequências:

| Grupo | Features (EOL NE; UFV NE análogo) | Defasagem | Justificativa |
|---|---|---|---|
| Estrutural | `cap_eol_mw`, `cap_ufv_mw`, `gd_ufv_cap_mw`, `interlig_total_mva`, `carga_ref_365_mwh`, `teto_export_mw_lag2` | cadastro; média móvel até D−1; p99 de 90 dias até D−2 | conhecidas *ex ante* |
| Recurso (persistência) | `vento_ms` (anemômetros), `irradiancia_wm2` (UFV), `vento_ne_ms` (UFV), `fc_mmgd` | **D−2** | as medições de D−1 só são publicadas em D |
| Carga | anomalia da carga **programada** de D sobre a média de 28 dias | D (publicada em D−1) | substitui a anomalia observada, que é oráculo |
| Hidrologia | `ear_pct`, `ear_se_pct` | **D−2** | o EAR de D−1 não está fechado na programação |
| Calendário | sábado, domingo, feriado em dia útil, ponto facultativo, ponte, fração da população em feriado estadual, harmônicos anuais e semestrais | — | determinístico |
| H1 | `carga_residual_sin_min_frac` (§4.2) | D (publicada em D−1) | balanço sistêmico previsto |

**Por que D−2 e não D−1.** O alvo de D é decidido na programação feita em D−1, quando os dados verificados de D−1 ainda não existem. Os arquivos mensais do ONS (restrição, `_detail`, EAR) são atualizados por volta das 19h com dados até o dia anterior. Em D−1, portanto, o dado mais recente é de D−2. A primeira versão do walk-forward usava o clima **observado** de D e isso inflava o desempenho em cerca de 20%. A métrica operacional oficial passou a ser a variante ex-ante estrita. A correção do EAR (de D−1 para D−2) foi refeita no walk-forward probabilístico antes do ciclo H1–H4, com efeito nulo (Diebold-Mariano, $p \ge 0{,}40$), e definiu a baseline limpa.

**Proxy solar com histórico longo.** No pipeline eólico, a irradiância foi substituída por $\mathrm{fc}_{\mathrm{MMGD}} = \mathrm{MMGD}_{\mathrm{ONS}} / (24\, K^{\mathrm{GD}}_{\mathrm{ANEEL}})$. São duas fontes independentes, com fator de capacidade implícito estável em 0,15–0,23 de 2021 a 2026, o que preserva o histórico eólico completo.

### 3.2 Features descartadas

| Feature | Motivo | Classe do problema |
|---|---|---|
| `fc_potencial` $= P/K$ | $P = G + \mathrm{GNRa}$: o numerador contém o alvo | vazamento de alvo |
| `carga_liq_pot` $= C - P$ | idem | vazamento de alvo |
| `val_programado` (ONS) | a geração programada já desconta o corte decidido pelo DESSEM (amostra de 10/08/2025: previsão − programado = 110 GWh, contra ~146 GWh de ENE) | vazamento pela decisão do operador |
| intercâmbio, geração hidráulica e térmica do dia | despachadas simultaneamente ao corte | endogeneidade |
| `idx_sobreoferta` | índice com pesos fixos (0,75/0,45) e forma funcional arbitrária; pesos não identificáveis | não identificabilidade |
| índice de tempo | não físico; redundante com o bloco estrutural (VIF > 100) | colinearidade |
| bloco macro, hidrológico e regulatório (ENA, ONI, Brent, Henry Hub, CVU, IBC-Br, bandeira, dummies regulatórias) | piora o MAE fora da amostra em 9–15% e não supera placebos AR(1) | sem ganho preditivo |
| CMO/PLD (DESSEM) | mediadores da decisão de corte: melhoram o ajuste e invalidam a leitura causal | mediador |

---

## 4. O ciclo de experimentação (H1–H4)

### 4.1 Protocolo comum

Cada hipótese teve **critérios escritos no código e confirmados antes** da coleta de dados e da execução, com **uma única especificação** (sem varrer variantes). Para cada série (EOL NE, UFV NE), com decisão independente:

- **K1:** MAE ponderado da mediana menor em H$_k$, com Diebold-Mariano $p < 0{,}05$.
- **K2:** Winkler score de 90% com queda pontual e **sem piora significativa** (rejeita se $t_{\mathrm{DM}} > 1{,}96$).
- **K3:** cobertura empírica do intervalo de 90% em $[0{,}88;\, 0{,}92]$.

A comparação é **pareada**, nos mesmos dias de 01/01/2025 a 31/08/2026 (608 dias na EOL NE, 530 na UFV NE). A janela é limitada pela disponibilidade da previsão do ONS (§4.2). O braço de controle H0 de cada teste tinha de reproduzir **bit a bit** a baseline vigente, com asserção no código; isso passou nos quatro testes. As definições das métricas estão no Apêndice A.

### 4.2 H1: carga residual prevista do SIN — aceita

**Feature.** Para o dia $d$ e a semi-hora $p$:

$$
x^{\mathrm{H1}}_d \;=\; \min_{p=1,\dots,48}\;
\frac{C^{\mathrm{prog}}_{d,p} - \hat M_{d,p} - \hat G^{\mathrm{EOL+UFV}}_{d,p}}{C^{\mathrm{prog}}_{d,p}},
\qquad
\hat M_{d,h} = \frac{M_{d-2,h}}{K^{\mathrm{GD}}_{d-2}}\,K^{\mathrm{GD}}_{d}.
$$

- $C^{\mathrm{prog}}$: carga global **programada** do SIN (soma de N, NE, S e SECO), publicada em D−1. Ela inclui a MMGD: a razão mediana com a carga global verificada é 0,986, contra 1,089 com a carga sem MMGD.
- $\hat G^{\mathrm{EOL+UFV}}$: `val_previsao` do conjunto `programacao_x_previsao` do ONS, somado sobre ~549 usinas. Disponível desde 01/10/2024.
- $\hat M$: MMGD estimada por persistência do fator de capacidade horário de D−2.

A escolha do **mínimo intradiário** e da **fração** foi fixada antes do teste. O mínimo captura o vale da carga líquida, onde o corte acontece; uma média diluiria o gargalo. A fração é invariante à escala do sistema. Como checagem física independente do resultado, o mínimo cai em mediana na semi-hora das 11h00–11h30, coincidente com o centróide do ENE. A feature entra só no estágio 2 (NaN antes de out/2024, tratado nativamente pelo LightGBM).

**Resultados** (janela pareada; H0 = baseline limpa):

| Série | MAE H0 → H1 | $t_{\mathrm{DM}}$ (MAE) | Winkler H0 → H1 | $t_{\mathrm{DM}}$ (Winkler) | Cobertura H0 → H1 |
|---|---|---|---|---|---|
| EOL NE | 0,0713 → **0,0590** (−17,3%) | −5,61 ($p < 10^{-6}$) | 0,2693 → **0,2484** (−7,8%) | −2,13 ($p = 0{,}033$) | 90,3% → 91,0% |
| UFV NE | 0,1207 → **0,1093** (−9,5%) | −3,50 ($p = 4{,}6 \times 10^{-4}$) | 0,5512 → **0,5080** (−7,8%) | −2,75 ($p = 0{,}006$) | 88,9% → 89,1% |

Métricas secundárias: AUC da mediana para discriminar dias com corte de 0,739 → 0,793 (EOL) e 0,695 → 0,754 (UFV). A fração de dias com corte em que $\hat Q_{0{,}05} = 0$ caiu de 3,1% para 0,0% (EOL) e de 7,4% para 6,2% (UFV). No período inteiro, a EOL NE foi de MAE 0,0455 → 0,0392 e Winkler 0,1964 → 0,1858, com cobertura de 89,6%.

**Multiplicidade.** O ciclo realizou $m = 4 \times 2 = 8$ testes de K1. Com a correção de Bonferroni ($\alpha/m = 0{,}00625$), H1 permanece significativa nas duas séries. A correção é conservadora sob dependência positiva entre os testes, então a conclusão não depende dela.

**Auditorias de vazamento** (posteriores ao veredito; não alteram os critérios):

1. **A previsão é anterior ao corte.** $\hat G$ é explicada pelo potencial ($R^2 = 0{,}90$) muito melhor do que pela geração realizada ($R^2 = 0{,}73$). A diferença $\hat G - G^{\mathrm{prog}}$ acompanha o ENE realizado com inclinação de 0,54 ($t = 26$): o corte decidido em D−1 está **entre** a previsão e o programado. Cerca de metade do ENE é programada pelo DESSEM em D−1; o restante é decidido em tempo real.
2. **Republicações.** 81 de 719 arquivos foram modificados mais de 7 dias depois da data de referência. Com a feature anulada nesses dias, H1 continua aceita: MAE −13% na EOL ($p < 10^{-4}$) e −7% na UFV ($p = 0{,}004$).
3. **Horário.** O arquivo de D é publicado por volta das 20h30 de D−1 (mediana; 95% antes da meia-noite, medido pelo `Last-Modified`).
4. **MMGD.** A carga programada inclui a MMGD, então subtraí-la não é dupla contagem (item acima).

### 4.3 H2: previsão meteorológica numérica (ECMWF) — rejeitada

**Especificação.** Open-Meteo Previous Runs API, modelo `ecmwf_ifs025`, variáveis com sufixo `_previous_day2`: previsão emitida $\ge 48$ h antes da hora válida. Com `_previous_day1`, as horas finais de D viriam de rodadas publicadas só na madrugada de D, violando o prazo. As variáveis são vento a 100 m e radiação global, com histórico desde abr/2024. A agregação espacial usa células de 0,25° com as usinas do SIGA/ANEEL em operação até 31/12/2024: o menor conjunto que cobre ≥ 80% da potência, isto é, 51 células EOL (30,1 GW) e 25 UFV (9,0 GW), mais as capitais do NE com peso pela GD. As features foram **acrescentadas**; a persistência foi mantida para não descartar 30 meses de histórico eólico.

| Série | MAE base → H2 | $t$ ($p$) | Winkler base → H2 | $t$ ($p$) | Cobertura |
|---|---|---|---|---|---|
| EOL NE | 0,0590 → 0,0597 (+1,2%) | 1,17 (0,24) | 0,2484 → 0,2521 | 0,83 (0,41) | 91,0% |
| UFV NE | 0,1093 → 0,1080 (−1,1%) | −1,46 (0,14) | 0,5080 → 0,5133 | 0,65 (0,52) | 88,7% |

**Leitura.** A previsão numérica é **muito superior** à persistência como estimador do recurso observado em D. A correlação com o observado é 0,96 contra 0,69 (vento), 0,80 contra 0,55 (irradiância) e 0,90 contra 0,76 (proxy MMGD). Ainda assim, ela não acrescenta poder preditivo sobre o ENE. A explicação mais simples é que a informação relevante para o alvo é o **balanço sistêmico**, e não o recurso regional.

Uma ressalva importante: não é correto afirmar que a feature da H1 "contém" o clima. As três variáveis do ECMWF explicam só 38% da variância de $x^{\mathrm{H1}}$ ($R^2$). As duas informações são distintas; o que a H2 mostra é que, **dado** o balanço do SIN, o recurso regional do NE não reduz o erro. Uma explicação concorrente não descartada é a variância adicional de três features numa janela de 20 meses: os efeitos pontuais são pequenos e de sinais opostos entre as séries.

### 4.4 H3: modelo hurdle — rejeitada

**Especificação.** Um classificador LightGBM para $\mathbb{1}\{y>0\}$, com peso $w$ e sem decaimento temporal (para isolar o efeito), estima $\hat p(\mathbf{x})$. A magnitude é estimada só em $y > 0$, com a mesma estrutura Ridge + LightGBM quantílico, numa grade de 13 quantis que fornece $\hat G^{-1}$. A distribuição preditiva é a mistura

$$
F_Y(y \mid \mathbf{x}) = \bigl(1-\hat p\bigr) + \hat p\, \hat G(y \mid \mathbf{x}),
\qquad
\hat Q_Y(\tau) =
\begin{cases}
0, & \tau \le 1-\hat p,\\[2pt]
\hat G^{-1}\!\left(\dfrac{\tau - (1-\hat p)}{\hat p}\right), & \tau > 1-\hat p,
\end{cases}
$$

seguida do mesmo CQR + ACI. Em particular, $\hat Q_Y(0{,}5) = 0 \iff \hat p < 0{,}5$.

| Série | MAE base → H3 | $t$ ($p$) | Winkler base → H3 | $t$ ($p$) | Cobertura | Falso zero¹ | Falso positivo² |
|---|---|---|---|---|---|---|---|
| EOL NE | 0,0590 → 0,0616 (+4,5%) | 1,47 (0,14) | 0,2484 → 0,2574 | 0,89 (0,38) | 91,0% | 0,0% → 20,1% | 100% → 34,1% |
| UFV NE | 0,1093 → 0,1194 (+9,3%) | 1,52 (0,13) | 0,5080 → 0,5679 | 1,32 (0,19) | 90,6% | 2,0% → 23,6% | 94,5% → 50,4% |

¹ mediana = 0 em dia com corte. ² mediana > 0 em dia sem corte. AUC de $\hat p$: 0,830 (EOL) e 0,754 (UFV); Brier: 0,177 e 0,224.

**Leitura.** O hurdle resolve um defeito real da baseline: ela **nunca** prevê mediana nula (falso positivo de 100% na EOL). Mas troca esse erro por falsos zeros, e o saldo no MAE é positivo, embora não significativo ($p \approx 0{,}13$–$0{,}14$). A rejeição formal é por ausência de ganho, não por piora significativa.

**Mecanismo: *prior probability shift*.** Sob *label shift* ($p(\mathbf{x} \mid y)$ estável, $\pi = P(y>0)$ variável), um classificador calibrado no prior de treino $\pi$ precisa da correção de Saerens, Latinne & Decaestecker (2002) para o prior de teste $\pi'$:

$$
\frac{p'(1\mid\mathbf{x})}{p'(0\mid\mathbf{x})} \;=\; \frac{\pi'/(1-\pi')}{\pi/(1-\pi)}\cdot\frac{p(1\mid\mathbf{x})}{p(0\mid\mathbf{x})}.
$$

Na EOL NE, o treino anterior a 2025 tem $\pi \approx 0{,}13$, e a janela de teste tem $\pi' \approx 0{,}70$. O fator de correção das chances é $\approx (0{,}70/0{,}30)/(0{,}13/0{,}87) \approx 15$; na UFV, $(0{,}76/0{,}24)/(0{,}26/0{,}74) \approx 9$. Com janela expansiva e sem correção, $\hat p$ fica viesado para baixo, e como a mediana zera quando $\hat p < 0{,}5$, o viés se converte diretamente em falsos zeros. O diagnóstico confirma: o viés de $\hat p$ (média de $\hat p$ menos a frequência observada de corte) foi de −11,5 / −9,8 / +3,5 / −2,1 p.p. (EOL; 2025 S1, 2025 S2, 2026 S1, 2026 S2) e de **−32,6** / −11,4 / +7,8 / −1,0 p.p. (UFV). Ele desaparece em 2026, quando o treino passa a conter o regime novo. A equação é ilustrativa: o *label shift* puro é uma aproximação, porque $p(\mathbf{x}\mid y)$ também muda com a expansão do parque.

**Erro de pré-registro (registrado):** a métrica secundária S1 ($\hat Q_{0{,}05} = 0$ em dia com corte) piora **estruturalmente** na mistura, porque $\hat Q_Y(0{,}05) = 0$ sempre que $\hat p \le 0{,}95$. Ela subiu para 52–56%. Isso deveria ter sido antecipado no pré-registro. A métrica não tinha peso na decisão.

### 4.5 H4: decaimento exponencial dos pesos — rejeitada

**Especificação.** $w'_d = w_d \cdot 2^{-\Delta_d/h}$, com $\Delta_d$ o atraso em dias até o fim do conjunto ajustado e meia-vida $h = 180$ dias (fixada sem varredura). O decaimento vale para os **dois** estágios, inclusive a CV interna do $\alpha$; com $\alpha$ alto, a Ridge é essencialmente o nível médio, e é nela que o esquecimento atua sobre o nível. CQR e ACI ficam intocados.

| Série | MAE base → H4 | $t$ ($p$) | Winkler base → H4 | $t$ ($p$) | Cobertura |
|---|---|---|---|---|---|
| EOL NE | 0,0590 → 0,0615 (+4,3%) | 1,68 (0,094) | 0,2484 → 0,2693 (**+8,4%**) | **3,92** ($8{,}8 \times 10^{-5}$) | 90,0% |
| UFV NE | 0,1093 → 0,1093 (0,0%) | 0,01 (0,99) | 0,5080 → 0,4800 (−5,5%) | −2,61 (0,009) | 89,2% |

A EOL falha em K1 e em K2, com piora significativa do intervalo. A UFV passa em K2 e K3, mas falha em K1.

**Viés ponderado da mediana por semestre** ($\overline{\hat Q_{0{,}5} - y}$, ponderado por $P$):

| | 2025 S1 | 2025 S2 | 2026 S1 | 2026 S2 |
|---|---|---|---|---|
| EOL base / H4 | −0,023 / −0,019 | −0,041 / −0,035 | **+0,039 / +0,057** | +0,014 / +0,036 |
| UFV base / H4 | −0,066 / −0,056 | −0,033 / −0,035 | +0,103 / +0,093 | +0,049 / +0,022 |

**Leitura.** O viés da baseline **troca de sinal**: subestima em 2025, quando o nível sobe, e superestima em 2026 S1, quando o nível recua. O decaimento reduz o viés de 2025 em cerca de 15%, mas amplia a superestimação de 2026 S1 na EOL. Com o nível oscilando, ponderar o recente **persegue** o último regime, e chega atrasado em cada virada.

Mecanismo plausível para a assimetria entre as fontes, **não testado isoladamente**: com $h = 180$ dias, o semestre imediatamente anterior, de sazonalidade oposta, pesa $2^{0}$–$2^{-1}$, enquanto a mesma estação do ano anterior pesa cerca de $2^{-2}$. A EOL NE tem sazonalidade forte (safra de ventos no segundo semestre); a UFV, mais fraca. Atribuir a piora da EOL a essa dissonância sazonal é uma hipótese compatível com os dados, não um resultado demonstrado.

### 4.6 Síntese do ciclo

| Hipótese | Natureza da intervenção | Decisão | Interpretação |
|---|---|---|---|
| H1 | informação nova (balanço sistêmico) | ✅ aceita (EOL e UFV) | captura a fronteira do limiar |
| H2 | informação nova (recurso regional) | ❌ | redundante dado o balanço do SIN |
| H3 | forma do modelo (ocorrência × magnitude) | ❌ | *prior shift* converte viés de $\hat p$ em falsos zeros |
| H4 | ponderação temporal | ❌ | persegue um nível que oscila |

O erro remanescente é dominado pelo **nível do regime**, com viés que troca de sinal entre semestres. Ele não respondeu a informação local adicional (H2), a mudança de forma (H3) nem a ponderação temporal (H4).

---

## 5. MLOps e esteira de produção

### 5.1 Princípio: paridade com o backtest

A esteira (`src/producao_diaria.py`, `src/producao_modelo.py`) **não reimplementa** features nem modelo. Ela executa ETL incremental, depois a mesma cadeia de tratamento do backtest com a janela estendida até D, e por fim a mesma preparação ex-ante (`preparar_exante`, extraída do walk-forward) e o mesmo protocolo de retreino e ACI. Os ajustes no código compartilhado foram verificados bit a bit contra o backtest:

- previsores serializáveis (classes no lugar de *closures*);
- janela e diretórios parametrizados por variáveis de ambiente;
- grade de datas estendida até D (D e D−1 ainda não têm carga verificada).

**Teste de paridade** (`src/teste_producao_paridade.py`): a esteira, executada no passado com o conjunto de informação de D−1, prevê dia a dia as semanas seguintes a quatro origens (EOL em mar/2025 e ago/2026; UFV em jun/2025 e ago/2026). Resultado: **28 de 28 dias idênticos** às saídas oficiais do walk-forward, com tolerância absoluta de $10^{-12}$ em quantis, limites do intervalo e $\alpha_t$.

### 5.2 Latência dos insumos (medida em 01/10/2026)

| Insumo | Publicação | Disponível na noite de D−1 |
|---|---|---|
| Restrição e `_detail` (recurso, alvo realizado), EAR | todo dia, ~19h, com dados até o dia anterior | D−2 ✅ |
| Carga verificada e MMGD (API do ONS) | quase em tempo real | ✅ |
| Previsão × programado EOL/UFV | ~20h30 (mediana) | ✅ até 23h30 |
| Carga programada de D | em medição | ⏳ |

### 5.3 Orquestração e tolerância a falhas

1. **Espera:** a partir das 20h00, a cada 15 minutos, verifica a publicação da previsão do ONS e da carga programada de D. O limite é **23h30**.
2. **Atualização** (cerca de 4 minutos; pico de 5,8 GB de RAM): ETL incremental (`etl_ons --desde`, cargas) e a cadeia `tratamento` → `tratamento_macro` → `alvo_features` → feature da H1.
3. **Modelo:** retreino na origem semanal (mesma grade do walk-forward), com $\alpha_t$ reconstruído a partir do histórico de previsões, inicializado com as previsões do walk-forward oficial; inferência de D.
4. **Saídas:** Parquet *append-only*, log JSON (versão do código, sha256 dos insumos, tempo por etapa) e notificação (mediana, quantil de 90%, intervalo de 90%, status).

| Falha no limite das 23h30 | Política | Status |
|---|---|---|
| previsão do ONS ausente | $x^{\mathrm{H1}} = \text{NaN}$ (ramo padrão do LightGBM, como nos 13 dias sem arquivo no histórico) | degradada |
| carga programada ausente | reserva: carga verificada do mesmo dia da semana anterior (D−7) | degradada |
| insumo-base de D−2 ausente | sem previsão | falha, com o motivo |
| previsão já emitida | nunca é reprocessada; republicações do ONS só são registradas no log | — |

Os três caminhos foram exercitados de ponta a ponta num estado descartável.

**Separação de dados.** A primeira atualização incremental foi executada sobre os dados do próprio backtest e capturou revisões retroativas do ONS (EAR do SE em até 0,0025 p.p.). O retrato de 30/09/2026 foi restaurado e preservado em `data_clean_backtest_2026-09-30/`, e a esteira passou a usar diretórios próprios (`PCD2_RAW`, `PCD2_CLEAN`).

---

## 6. Limitações e próximos passos

### 6.1 Limitações

- **Planejamento de longo prazo reprovado.** Em testes fora da amostra congelados (8 testes, horizontes de até ~20 meses), com estrutura projetada pela versão vigente do PDE/PAR, as bandas não atingem cobertura nominal (critério C1: 1 de 5) e não superam a climatologia em Winkler (C3: 2 de 5). A incerteza de cenário domina: entre a versão de jun/2025 e o realizado em ago/2026, o PDE errou a capacidade solar centralizada e a GD em cerca de −21%. O conformal perde a garantia porque a permutabilidade falha sob mudança estrutural.
- **Janela de avaliação curta:** 20 meses, limitada pela disponibilidade da previsão do ONS.
- **Cobertura da previsão degradada não validada:** só 13 dias históricos sem a previsão do ONS.
- **Lacuna no histórico do ACI:** sem previsões em set/2026 (o walk-forward vai até 31/08), então $\alpha_t$ não se atualiza nesse mês.
- **Leve *look-ahead* de cadastro** (GD da ANEEL, mapa de conjuntos), documentado e de efeito desprezível.

### 6.2 Por que encerrar o ciclo arquitetural

Três hipóteses de naturezas distintas (informação local, forma do modelo, ponderação temporal) falharam com o mesmo diagnóstico residual: o nível do regime. Continuar gerando variantes até alguma passar inflaria a taxa de falsas descobertas, o "jardim dos caminhos que se bifurcam". Isso anularia a validade dos testes já feitos. O ciclo foi encerrado deliberadamente, com a v2.0 (H0 + H1) selada.

### 6.3 Próximos passos

1. **Produção:** hospedar a esteira (GitHub Actions com cron e estado em *bucket* de objetos), medir o horário de publicação da carga programada e acompanhar a cobertura das previsões degradadas.
2. **Reavaliação trimestral fora da amostra**, com os mesmos K1–K3, sobre previsões genuinamente emitidas em produção.
3. **Novos ciclos (H5+) só com sinais estruturais novos** que expliquem o nível do regime, por exemplo: cronograma de entrada de linhas de transmissão, mudanças de procedimento do ONS, inflexibilidade térmica despachada. Nenhum novo ciclo com variações de arquitetura ou de hiperparâmetros.
4. **O hurdle só deve ser revisitado** depois que o nível estiver estabilizado, eventualmente com correção explícita de *prior shift* (EM de Saerens et al.) como hipótese própria.

---

## Apêndice A. Notação e métricas

Seja $\mathcal{D}$ o conjunto de dias da janela de avaliação e $P_d$ a energia potencial (peso de avaliação).

**MAE ponderado da mediana:**

$$
\mathrm{MAE} = \frac{\sum_{d\in\mathcal{D}} P_d\,\bigl|y_d - \hat Q_{0{,}5,d}\bigr|}{\sum_{d\in\mathcal{D}} P_d}.
$$

**Winkler score** do intervalo $[l_d, u_d]$ de nível $1-\alpha$ ($\alpha = 0{,}10$), ponderado por $P_d$:

$$
W_d = (u_d - l_d) + \frac{2}{\alpha}(l_d - y_d)\,\mathbb{1}\{y_d < l_d\} + \frac{2}{\alpha}(y_d - u_d)\,\mathbb{1}\{y_d > u_d\}.
$$

O score penaliza simultaneamente a largura e a não cobertura; é *proper* para intervalos centrais.

**Cobertura empírica:** $\hat c = |\mathcal{D}|^{-1}\sum_d \mathbb{1}\{l_d \le y_d \le u_d\}$, sem ponderação.

**Diebold-Mariano:** com perdas ponderadas $L^{(k)}_d$ e diferencial $\delta_d = (L^{(1)}_d - L^{(0)}_d)/\bar P$,

$$
t_{\mathrm{DM}} = \frac{\bar\delta}{\sqrt{\hat V_{\mathrm{HAC}}/n}},\qquad
\hat V_{\mathrm{HAC}} = \hat\gamma_0 + 2\sum_{k=1}^{7}\Bigl(1 - \tfrac{k}{8}\Bigr)\hat\gamma_k,
$$

com núcleo de Bartlett (Newey-West) e 7 defasagens, para acomodar a autocorrelação das perdas diárias. O teste é bicaudal sob $\mathcal{N}(0,1)$.

**Bonferroni:** com $m = 8$ testes de K1 no ciclo, o nível corrigido é $0{,}05/8 = 0{,}00625$.

## Apêndice B. Reprodução

```bash
.venv/bin/python src/modelagem_probabilistica.py --wf      # baseline limpa (EAR em D−2)
.venv/bin/python src/h1_carga_residual.py                   # v2.0: saídas oficiais prob_wf_aci_H1_*
.venv/bin/python src/h1_carga_residual.py --sens-revisao    # sensibilidade às republicações
.venv/bin/python src/h2_clima_previsto.py --baixar && .venv/bin/python src/h2_clima_previsto.py
.venv/bin/python src/h3_hurdle.py
.venv/bin/python src/h4_decaimento.py
.venv/bin/python src/teste_producao_paridade.py             # paridade esteira × walk-forward
```

Commits do ciclo: `a38f2ce` (merge da H1), `c758252` (H2), `7b3cf1f` (H3), `608c6dc` (H4), `42418ad` (fechamento do ciclo).

**Referências.**
Romano, Y.; Patterson, E.; Candès, E. (2019). *Conformalized Quantile Regression*. NeurIPS.
Gibbs, I.; Candès, E. (2021). *Adaptive Conformal Inference Under Distribution Shift*. NeurIPS.
Saerens, M.; Latinne, P.; Decaestecker, C. (2002). *Adjusting the Outputs of a Classifier to New a Priori Probabilities*. Neural Computation 14(1).
Diebold, F.; Mariano, R. (1995). *Comparing Predictive Accuracy*. Journal of Business & Economic Statistics 13(3).
Newey, W.; West, K. (1987). *A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix*. Econometrica 55(3).
Gelman, A.; Loken, E. (2013). *The Garden of Forking Paths*. Columbia University, manuscrito.
