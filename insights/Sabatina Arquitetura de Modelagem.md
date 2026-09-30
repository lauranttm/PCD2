---
tags: [sabatina, arquitetura, series-temporais, walk-forward, ood, extrapolacao]
data: 2026-09-24
scripts: [src/alvo_features.py, src/modelagem_walkforward.py, src/tratamento.py, src/etl_complementar.py]
---
# Sabatina: arquitetura de modelagem e séries temporais

> 🔴 **Revisada em [[Sabatina do Advogado do Diabo]] (V1):** a grade de α parava em 1e3. Com a grade estendida, a CV escolhe α = 1e7 e zera o estágio estrutural (MAE-CV: Ridge 0,0203 contra só intercepto 0,0144). A "deriva eliminada" do §6 era propriedade de um α **imposto**, não sustentado pela validação interna.
>
> ⚠️ **Revisada em [[Sabatina Causal]]:** as métricas de walk-forward desta nota usam o **oráculo meteorológico** (clima e carga de D observados). Com a informação real de D−1, o MAE sobe ~20% e o ganho sobre a persistência cai para 26% (EOL) e 22% (UFV). O EAR foi corrigido de d−1 para d−2.

> Ciclo crítica → correção → reteste em **quatro iterações**. As falhas ficam registradas junto com os acertos.
> Anterior: [[Sabatina e Revisão (pré-modelagem)]]

## 1. O histórico truncado
**O diagnóstico era incompleto.** Não havia uma causa de truncamento, havia **três**, todas no pipeline eólico:
| Causa | Dias aptos perdidos (EOL NE) | Correção |
|---|---|---|
| Matriz única com `irradiancia_wm2`, que só existe desde abr/2024 | 907 | **Pipelines separados** |
| `carga_ref_365` (janela móvel passada de 365 d) | 176 | **Aquecimento de 12 meses**: API de carga desde out/2020 (`comum.INI_BURNIN`) |
| Anomalias de 28 d e EAR d−1 | 13 e 1 | idem, com o EAR mantido desde jan/2021 |

**Proxy solar com histórico completo para a eólica:** `fc_mmgd = MMGD_ONS / (GD_ANEEL · 24)`. As duas fontes são independentes (estimativa do ONS × cadastro da ANEEL) e o FC implícito fica **estável em 0,15–0,23 de 2021 a 2026**, com sazonalidade de inverno e sem quebra.

**Qualidade do recurso:** 12 subsistema-dias sem nenhuma usina com ≥ 50% de leituras válidas usam leitura leniente (flag `recurso_qualidade_baixa`). Em 5 subsistema-dias sem leitura alguma, o vento foi imputado de forma **espacial e causal**: vento do NE no dia × mediana da razão nos 28 dias **anteriores**. Não há preenchimento com dia vizinho, que seria inventar clima.

**Resultado, com asserção que interrompe o pipeline:**
| Fonte | Arquivo | Dias aptos | Com feature ausente | Cobertura |
|---|---|---|---|---|
| Eólica | `features_diario_eolica.parquet` | **5.440** (N 1.812 · NE 1.811 · S 1.817) | **0** | 01/10/2021 → 21/09/2026 |
| Solar | `features_diario_solar.parquet` | **1.806** (NE 902 · SE 904) | **0** | 01/04/2024 → 21/09/2026 |

## 2. Auditoria do `idx_sobreoferta` → **descartado**
- Os pesos 0,75 (solar) e 0,45 (eólica) **não foram calibrados em lugar nenhum**. Eram valores típicos de engenharia, e a forma funcional (subtrair a carga, dividir pela interligação) também foi escolha minha. A sensibilidade de ±0,1 mostrava ρ estável, mas isso só prova que qualquer combinação monotônica do bloco se correlaciona com o tempo, **não** que os pesos refletem a física da rede.
- **Teste de identificabilidade** (bootstrap de blocos móveis de 30 d, 300 réplicas, coeficientes padronizados do bloco estrutural):

| | cap_eol | cap_ufv | GD | interligação | carga_ref |
|---|---|---|---|---|---|
| **OLS**: % de réplicas com sinal invertido (EOL NE) | 0% | **27%** | 0% | **15%** | **46%** |
| **OLS** (UFV NE) | **33%** | 9% | 17% | **25%** | **22%** |
| **Ridge** (α por CV temporal) | 0–2% | 0% | 0% | 0% | 0% |

- **Leitura:** os pesos relativos **não são identificáveis** nos dados (o sinal da carga de referência se inverte em quase metade das réplicas). Portanto nenhum conjunto de pesos fixos pode ser validado. A Ridge estabiliza os coeficientes **por encolhimento**, não por identificação, e por isso serve para **prever** (combinação estável da direção comum de crescimento) mas **não para interpretar** o efeito isolado de cada componente.
- **Substituto:** o bloco cru (`cap_eol`, `cap_ufv`, `gd_ufv`, `interlig_total`, `carga_ref_365`) entra no estágio linear com **Ridge** (α por CV temporal interna, sem vazamento) ou **PLS** (número de componentes por CV).

## 3. Protocolos de validação
| | (i) Walk-forward operacional | (ii) OOD estrutural |
|---|---|---|
| Treino | **expansivo**, mínimo de 365 d (EOL) / 270 d (UFV) | até o corte (EOL: 31/12/2024 e 30/06/2025; UFV: 30/06/2025) |
| Step / horizonte | **7 d / 7 d** | um ajuste só, **congelado** |
| **Gap** | **1 d**: para prever D, o treino termina em **D−2**, porque na programação de D, feita em D−1, o dia D−1 ainda não está apurado. Há asserção no código | 1 d |
| Origens | 205 (EOL NE), 88 (UFV NE) | teste de 426–607 dias, com **100% dos dias fora do suporte** (capacidade VRE até +7,5 GW acima do máximo do treino) |
| O que mede | o caso do ONS (despacho do dia seguinte) | **extrapolação** de verdade |

⚠️ **Tensão metodológica:** o walk-forward de 7 em 7 dias é, por construção, "retreino frequente com horizonte curto". A cada origem o teste fica a uma semana do suporte, o que **mascara** a falha de extrapolação. Por isso o protocolo (ii) é indispensável, e só ele sustenta afirmações sobre futuro inédito.

**Estatística:**
- Diebold-Mariano sobre a perda absoluta ponderada, com variância HAC (Newey-West, 7 defasagens no walk-forward e 14 no OOD).
- Regressão do **erro assinado na distância fora do suporte** (GW acima do máximo do treino), com erros HAC. Inclinação negativa significativa indica deriva, ou seja, falha de extrapolação.

## 4. Arquiteturas e o ciclo recursivo
| Iteração | Modelo | Hipótese | Veredito |
|---|---|---|---|
| — | P0 persistência | baseline obrigatório | todos os modelos o batem com folga |
| — | M1 LightGBM puro | arquitetura criticada | **deriva confirmada** (ver §5) |
| 1 | M2 Ridge puro; **M3a** Ridge (estrutura + harmônicos + 20 interações) + GBM nos resíduos | tendência linear extrapolável | ❌ **FALHOU.** As interações **explodem a amplitude sazonal** fora do suporte: previsão de 44–47% em mar/26 contra 11% real, e de 0,3% em ago/26 contra 15,6%. Viés de +36% num corte e −44% no outro |
| 1 | M3m multiplicativo (ŷ₁·ĝ) | sazonalidade multiplicativa | ❌ viés de −18% a −68% |
| 1 | M3p PLS + GBM | colinearidade via componentes | ❌ na EOL, tendência plana demais (viés de −37% a −70%). Na UFV, empata com M1 |
| 2 | **M3b** Ridge **só no bloco estrutural** + GBM (clima + calendário) nos resíduos | sazonalidade limitada ao observado | ✅ OOD: deriva eliminada. ❌ walk-forward: pior que M1 em 5/5 séries (o GBM não vê a escala) |
| 2 | M4 desvio da persistência (opção b) | nível vem dos dados recentes | ❌ herda a deriva da persistência (t = −5,1) |
| 2 | M5 GLM binomial com ridge (logit) | escala logit sem interações | ❌ extrapolação logística **acelera demais** (inclinação positiva, t = +4,3) |
| **3** | **M3c** Ridge estrutural + GBM com **todas** as features nos resíduos | o GBM aprende interações clima × escala **dentro** do suporte, e a tendência fica com a Ridge | ✅ **arquitetura final** |
| 4 | M3d estágio 1 com bloco local + **SIN** | corte de N e S é importado | ❌ **rejeitada**: mais colinearidade, mais variância na extrapolação (viés de −60% na UFV, t = −8,5) |

## 5. Resultados da arquitetura final (M3c) nas cinco séries
**(i) Walk-forward, gap de 1 d:** MAE ponderado.
| Série | P0 | M1 | **M3c** | redução contra P0 | DM M3c × M1 | viés de energia M3c |
|---|---|---|---|---|---|---|
| EOL NE | 0,0495 | 0,0302 | **0,0301** | **−39%** | −0,12 (empate) | +0,2% |
| EOL N | 0,0469 | 0,0354 | 0,0351 | −25% | −0,92 (empate) | +1,0% |
| EOL S | 0,0309 | 0,0202 | 0,0205 | −34% | +1,42 (empate) | −4,1% |
| UFV NE | 0,1367 | 0,0868 | 0,0887 | −35% | +1,13 (empate) | +3,2% |
| UFV SE | 0,1464 | 0,0762 | 0,0779 | −47% | +0,96 (empate) | +3,5% |
Todos os modelos são **significativamente melhores que a persistência** em 5/5 séries (DM de −7,2 a −13,3).

**(ii) OOD estrutural, modelo congelado:** inclinação do viés por GW fora do suporte (t_HAC).
| Série / corte | M1 | **M3c** | viés de energia M1 → M3c |
|---|---|---|---|
| EOL NE dez/24 | −0,0117 (**t = −5,4**) | −0,0026 (t = −1,4) | −11,8% → +24,3% |
| EOL NE jun/25 | −0,0094 (**t = −3,7**) | −0,0034 (t = −1,4) | −36,6% → **−18,5%** (DM: **M3c melhor**, t = −5,3) |
| UFV NE jun/25 | −0,0225 (**t = −3,4**) | −0,0111 (t = −1,7) | −23,2% → −23,1% |
| UFV SE jun/25 | −0,0154 (**t = −3,7**) | −0,0087 (t = −1,3) | −8,3% → +29,4% (DM: M3c pior) |
| EOL N dez/24 / jun/25 | t = −4,1 / −4,4 | t = −3,2 / −3,8 | todos derivam, **inclusive a persistência** |
| EOL S dez/24 / jun/25 | t = −3,4 / −0,8 | t = −3,3 / −0,5 | viés de −37% a −61% em todos |

## 6. Parecer
- **O que está provado:**
  - Com dois estágios, a deriva sistemática fora do suporte **desaparece** nos quatro testes em que o corte é causado pela expansão do **próprio subsistema** (EOL NE ×2, UFV NE, UFV SE): o M1 tem deriva significativa em 4/4 e o M3c em 0/4.
  - O M3c mantém a qualidade operacional do M1: empate estatístico em 5/5 séries e redução de 25–47% sobre a persistência.
- **O que NÃO está provado:**
  - O **erro total** fora do suporte não é uniformemente menor: contra M1, o M3c é melhor em 1 de 8 testes, empata em 3 e é pior em 4.
  - O viés de energia com modelo congelado fica entre **−61% e +29%** em **todas** as arquiteturas.
  - A deriva de N e S não é corrigida.
- **Por quê:**
  1. Há uma única trajetória de expansão: cerca de 3 anos de corte eólico não trivial e 2,5 anos de FV. Os efeitos estruturais **não são identificáveis** (§2).
  2. Há mudanças de regime **fora das features**: política operativa do ONS, limites **operativos** de intercâmbio (a interligação é teto térmico, não o limite FNESE/EXPNE) e a dinâmica importada por N e S.
  3. O viés de nível troca de sinal entre cortes. Isso é variância de extrapolação, não um viés corrigível.

**Conclusão:** os dados estão **aptos para previsão operacional do dia seguinte** (condicionada a clima e carga previstos) e **não estão aptos** para previsão pontual e incondicional num **cenário estrutural inédito** a 6–20 meses. Para isso seriam necessários:
- **cenários estruturais exógenos** (PDE/EPE, com expansão de geração e transmissão) como entrada condicional, com bandas de incerteza em vez de ponto;
- os **limites operativos de intercâmbio**. A proxy candidata é `dsc_restricao` (FNESE), disponível desde set/2025;
- o modelo M3c usado como **gerador de cenários** (a Ridge extrapola a escala, o GBM modula o clima), validado contra o protocolo (ii) sempre que houver mais dados.

## 7. Reprodução
```bash
.venv/bin/python src/etl_complementar.py --fontes carga      # aquecimento desde out/2020
.venv/bin/python src/tratamento.py
.venv/bin/python src/alvo_features.py                         # asserção: 0 dias aptos com feature ausente
.venv/bin/python src/modelagem_walkforward.py                 # 5 séries × 11 arquiteturas (~15 min)
.venv/bin/python src/modelagem_walkforward.py --modelos "P0;M1;M3c" --sufixo _final   # só a final
```
Saídas: `data_clean/eda/wf_*`, `ood_*`, `estabilidade_coef_estrutural_*.csv`.

**Consistência com a sabatina anterior:** com o histórico eólico completo (1.411 dias de treino na 1ª dobra, contra 518 antes), a L2 continua melhor que a xentropy na EOL (DM = 2,82, p = 0,005). A hipótese de que essa vantagem era artefato do truncamento está **refutada**. Todas as árvores da arquitetura final usam L2 ponderada.
