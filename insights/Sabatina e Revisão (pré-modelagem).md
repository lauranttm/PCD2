---
tags: [sabatina, revisao, vazamento, alvo, loss, feature-engineering]
data: 2026-09-23
scripts: [src/comum.py, src/etl_complementar.py, src/tratamento.py, src/alvo_features.py, src/divergencia_volt.py, src/diagnostico_loss.py]
---
# Sabatina e revisão pré-modelagem

> ⚠️ **Revisada em [[Sabatina Arquitetura de Modelagem]]:** a matriz única de features truncava a EOL em abr/2024 (corrigido com pipelines separados e aquecimento); `idx_sobreoferta` foi descartado por ter pesos arbitrários; a arquitetura final é a M3c.

> Ciclo **crítica → correção → reteste** sobre as Fases 1–4. Cada mudança passou por duas perguntas: *introduz vazamento?* *cria multicolinearidade?* Quando uma feature falhou, o motivo e a reformulação estão registrados.

## 0. Erros das fases anteriores (autocrítica)
| # | Erro | Onde | Correção |
|---|---|---|---|
| E1 | **Vazamento:** `fc_potencial = (ger + GNRa)/cap` e `carga_liq_pot = carga − (ger + GNRa)` **contêm o alvo** e foram usadas no VIF | [[Fase 4 - EDA e Sanidade]] §6 | Removidas. Recurso **medido** (vento em m/s, irradiância em W/m²) e carga sem MMGD no lugar |
| E2 | A "carga" do balanço **inclui a MMGD**: corr 0,9985 com `val_cargaglobal`. A solar do balanço é centralizada + MMGD | Fases 3–4 | A carga que o sistema centralizado atende passa a vir da API do ONS (`carga_sem_mmgd`) |
| E3 | Q-02 foi atribuída à mudança de regra do ONS | Fase 4 §7 | **Rebaixada.** A safra antiga da Wayback mostra que a regra mudou os valores em ≤ 1,7% (ver §2) |
| E4 | Diagnóstico do % ENE de 2024 como "não explicado" | Fase 4 §1 | **Explicado:** a Volt usa jan–ago (§2) |
| E5 | Bug de manifesto: `--datasets X` apagava a proveniência das outras bases | `etl_ons.py` | Upsert |
| E6 | `.gitignore` herdado do escopo antigo: `data_raw/`, `data_clean/` e **28 GB em `old/data/`** estavam expostos | repositório | Corrigido: sobram 3,3 MB versionáveis |

## 1. Engenharia (refatoração medida, não opinada)
| Script | Antes | Depois | O que mudou |
|---|---|---|---|
| `tratamento.py` | 103 s, pico 8,35 GB | **43 s, 5,80 GB** (+5 tabelas) | PyArrow com strings em dicionário; `self_destruct`; dedup **por chave** + prova de identidade no subconjunto (a v1 fazia hash das 21 colunas); agregações vetorizadas |
| `validacao_detail.py` | 111 s | **45 s** | `cProfile`: 50% do tempo era `dt.strftime` em 16 mi linhas → chave inteira AAAAMM; partição única; **bug corrigido**: dedup do `_detail` só por (usina, instante) apagava a linha do conjunto (RNESF4 × CJU_RNMNR) |
| `etl_ons.py` | — | upsert do manifesto, `linha-transmissao` | |
| novo `comum.py` | lógica duplicada em quatro scripts | caminhos, log, `sub_norm`, `ler_parquet` tolerante a schema, mapa CEG→conjunto **em cache**, UF→subsistema **derivado dos dados** | |

**Por que não Dask/Spark:** 16 mi linhas cabem com folga em 31 GB. O gargalo medido era o código (strftime, hash, lambdas), não a escala. Trocar de ferramenta sem medir teria sido cargo cult.

## 2. As divergências com a Volt Robotics foram resolvidas
Script: `src/divergencia_volt.py`

**(a) % ENE: a Volt usa jan–ago de cada ano.**

| | Volt | jan–ago (este projeto) | ano inteiro |
|---|---|---|---|
| 2024 | 21% | **21,2%** | 34,1% |
| 2025 | 49% | **50,3%** | 53,7% |
| 2026 | 67% | **68,6%** | 68,6% |

Os três números batem com erro ≤ 1,6 p.p. A matéria compara "os primeiros oito meses". **Não é filtro de usina:** por modalidade, Tipo I dá 33,9%, II-B 36,3% e II-C 37,9%, e nenhuma se aproxima de 21%.

**(b) Dias críticos: provável, não provado.** Testei 240 definições, e 12 reproduzem 51/12 com erro ≤ 15%. Este é o risco dos múltiplos caminhos de análise. A melhor (50/12) é **SIN, todas as razões, pico horário da taxa, jan–ago/2026**, a única coerente com o recorte temporal da própria matéria. Aceito com esta ressalva.

**(H6) A safra antiga existe e foi testada.** A Wayback tem os CSVs eólicos de 2024 capturados em **29/04/2025** e os FV em 14/10/2025. Comparação linha a linha com a safra de 22/09/2026:
- EOL 2024: 9.467 → 9.548 GWh (**+0,86%**), só por revisão da referência (out/24: +6,2%). **17 semi-horas** mudaram de razão (CNF→ENE).
- FV: idêntica, exceto abr/2024 (+1,7%).
- **Conclusão:** a republicação de set/2026 **quase não alterou** os dados. O +6,4% até ago/26 vem do **corte de agosto** (até jul/26, −1,3%). A Q-02 perde a sua explicação preferida.

## 3. Q-11: referência ausente. Censura, imputação, descarte ou flag?
**Não é censura à esquerda.** Na censura, sabe-se que o valor verdadeiro é ≤ c. Aqui o GNRa verdadeiro é **desconhecido e ≥ 0**, e o 0 registrado é um artefato de codificação. É **dado faltante não aleatório (MNAR)**: concentra-se nos anos iniciais (19–29% das semi-horas restritas da EOL em 2021–22, < 1% em 2026).

**Decisão:** nenhuma das três opções isoladas resolve.
| Opção | Por que não, sozinha |
|---|---|
| Imputar e substituir | Introduz um modelo no alvo. A imputação usa a média da usina no **mesmo mês** (não causal) e contaminaria a validação |
| Descartar | Remove 2021–22 desproporcionalmente e enviesa a amostra |
| Flag como feature | **Vazamento:** a flag vem do processo de medição do próprio alvo e não existe ex-ante |

**Implementado (`tratamento.py` → `alvo_features.py`):**
1. `flag_ref_ausente` por semi-hora e `frac_restr_ref_ausente` por dia.
2. `gnra_imput_mwh`: banda **superior** (média do GNRa válido da usina-mês-razão), usada **só** na sensibilidade (`y_taxa_ene_sup`). Total: 0,96 TWh.
3. **Peso amostral** `w_exposicao = potencial × (1 − frac_restr_ref_ausente)`: dias com lacuna pesam menos.
4. **Exclusão** quando mais de 50% das restrições do dia estão sem referência (49 dias).

## 4. Feriados e GD (ETL novo: `src/etl_complementar.py`)
**Feriados:** biblioteca `holidays` (nacionais, estaduais e facultativos), com os nacionais validados contra a **BrasilAPI**. As listas concordam nos seis anos, depois de classificar explicitamente a Páscoa (domingo) e Corpus Christi (facultativo). Os feriados estaduais entram como **fração da população do subsistema** (IBGE 2025), não como dummy.
- *Vazamento:* não há, o calendário é conhecido ex-ante.
- *Colinearidade:* feriado que cai em domingo não traz informação nova. Por isso a feature usada é `feriado_em_dia_util`, com VIF de 1,3.
- **Validação:** em dias úteis, um feriado eleva a taxa ENE da UFV NE de 7,9% para **32,0%** e a da EOL de 4,8% para **15,0%**.

**GD, em duas fontes independentes:**
| | ANEEL (capacidade) | ONS (geração estimada) |
|---|---|---|
| Base | 4,66 mi empreendimentos UFV, 53,7 GW | API Carga Verificada: `val_cargammgd` semi-horário |
| Armadilha | O cadastro **não tem data de conexão**. `DthAtualizaCadastralEmpreend` é a última alteração cadastral. `DatConexao` vem do arquivo técnico FV, com join por código | Na API, **`SE` = Sergipe (509 MW)**, não o Sudeste. O Sudeste é `SECO` |
| NE | 1,35 GW (out/21) → **9,9 GW** (set/26) | pico às 12h: 0,96 GW (2021) → **5,8 GW** (2026) ≈ a solar centralizada |
| Vazamento | snapshot de 2026: cadastros retroativos criam um leve *look-ahead* | nenhum (a estimativa vem da irradiância) |

## 5. Transmissão: como tornar o estrangulamento tabular e exógeno
A exportação verificada é endógena (é a resposta ao corte). O **limite operativo** de intercâmbio (FNESE, EXPNE) não é publicado em formato tabular, porque depende de estudos elétricos quadrimestrais. Construí o que é público e exógeno:
- **`interlig_total_mva`**: soma de √3·V·I das linhas cujos terminais estão em subsistemas diferentes (topologia ONS), contada da entrada em operação à desativação. No NE, **34,4 → 44,1 GVA** em seis degraus. **Limitação:** é o teto térmico, não o limite de estabilidade N−1.
- **Como o modelo aprende o estrangulamento:** a razão entre sobreoferta estrutural e escoamento, no **`idx_sobreoferta`** (§6).
- **Proposta para uma fase futura:** extrair os limites de `dsc_restricao` ("Controle do fluxo: FNESE", disponível desde set/2025) como indicador de restrição ativa por interligação. É exógeno na forma de *lag*, porque a restrição de ontem informa a topologia de hoje.

## 6. Ciclo recursivo VIF: o que falhou e por quê
Tabela completa em `data_clean/modelagem/vif_iteracoes.csv`. Janela: NE, abr/24–ago/26.
| Rodada | VIF máx | Diagnóstico | Ação |
|---|---|---|---|
| R0 bruto | 421,7 (`tempo`) | tempo ≡ capacidade | remove tempo |
| R1 | 118,8 (GD) | GD, capacidade e carga crescem juntas | reformula como **razões** e **anomalias** |
| R2 razões | 66,0 (`share_gd`) | as razões **também** têm ρ ≥ 0,98 com o tempo | backward |
| R3–R7 | remove `share_gd`, vale de carga, `mmgd_rel`, EAR SE, escoamento | **o backward mecânico descartou as variáveis de interesse** | ⚠️ crítica abaixo |
| **Final** | **3,90** | 11 features | `idx_sobreoferta` no lugar de `oferta_vre_rel` |

**Crítica central:** toda variável estrutural (capacidade, GD, interligação e as razões entre elas) tem **ρ ≥ 0,98 com o tempo** e **não carrega mais sinal que o próprio tempo** (ρ com o alvo ≈ 0,44–0,45 para todas). Em 29 meses de expansão monotônica, **os efeitos estruturais não são identificáveis separadamente**, e nenhuma engenharia cria essa informação. A solução é **uma** variável estrutural com pesos **físicos fixos** (não estimados, portanto sem vazamento):

`idx_sobreoferta = [0,75·(UFV + GD) + 0,45·EOL − carga média passada 365 d] / interligação`

Ela tem VIF de 1,04 e é **projetável** com cenários de expansão, ao contrário de `tempo`. A sensibilidade dos coeficientes (±0,1) muda ρ em menos de 0,02.

**Conjunto final (VIF máx 3,90):**
- `idx_sobreoferta`, `anom_carga_sem_mmgd_mwh`, `vento_ms`, `irradiancia_wm2`, `sen_ano`, `cos_ano`, `sabado`, `domingo`, `feriado_em_dia_util`, `ponto_facultativo`, `frac_pop_feriado_estadual`.
- **Teste temporal de vazamento** (valor de amanhã × valor de hoje): nenhuma feature suspeita.

## 7. Função de perda: a expectativa teórica foi refutada em parte
**A premissa estava errada:** o alvo **não é bimodal**. Os coeficientes de bimodalidade de Sarle das partes positivas ficam em 0,47 (EOL) e 0,52 (UFV), abaixo do limiar de 0,555. O que existe é uma **massa de zeros (43–67%) mais uma distribuição unimodal assimétrica**. A "bimodalidade" do total é só o ponto em zero.

**Experimento** (`src/diagnostico_loss.py`):
- LightGBM com restrições monotônicas;
- três dobras de rolling origin de 4 meses;
- early stopping por formulação;
- teste de Diebold-Mariano (HAC com 7 defasagens).

| Formulação | EOL: MAE / viés de energia | UFV: MAE / viés | Leitura (DM) |
|---|---|---|---|
| L1 L2 na taxa | **0,0556 / −0,9%** | 0,0969 / +7,3% | EOL: **melhor que L3** (p < 0,001) |
| L2 L2 em log1p | 0,0566 / −3,4% | 0,0960 / +0,5% | EOL: pior que L1 (p = 0,01). Viés de Jensen pequeno com taxas baixas |
| **L3 xentropy ponderada** | 0,0641 / −19,7% | **0,0952 / −7,5%** | UFV: melhor MAE, viés e AUC. Empata com L1 (p = 0,64) |
| L4 Tweedie + exposição | 0,0673 / +10,0% | 0,0986 / +12,7% | AUC 0,58 na EOL; oscila ±40% entre dobras |
| L5 hurdle | 0,0618 / −13,9% | 0,0992 / −1,5% | UFV: **pior** que L3 (p = 0,04) |
| L6 xentropy + base GLM | 0,0772 / +50,5% | 0,1184 / +40,7% | extrapolação logística **exagera**; pior que L3 |
| + AR (nível defasado do alvo) | não melhora | não melhora | descartado |

**Achados que mudam a recomendação:**
1. **O erro dominante é a não estacionariedade, não a perda.** Entre 68% e 100% dos dias de teste têm `idx_sobreoferta` **acima do máximo do treino**. As árvores são constantes por partes e não extrapolam, e o viés oscila ±25% entre dobras em **todas** as formulações.
2. **A ponderação não é a causa do viés da xentropy:** sem peso (L3u) dá −22,7%.
3. **O conjunto de features truncou o histórico eólico:** a irradiância só existe desde abr/2024, e o `dropna` jogou fora 30 meses de EOL. No modelo EOL, uma proxy solar de histórico longo (MMGD, desde 2021) deve substituir a irradiância.

**Recomendação (condicional aos dados de hoje):**
- **UFV:** `objective="cross_entropy"` com `weight = w_exposicao`. É a quase-verossimilhança de Bernoulli (logit fracionário), consistente para E[y|x] em [0, 1], trata zeros nativamente e fica empatada estatisticamente com as alternativas, com o melhor MAE, viés e AUC.
- **EOL:** L2 na taxa, com a saída limitada a [0, 1], é significativamente melhor **neste** desenho. Repetir a comparação depois de trocar a irradiância pela MMGD, porque o resultado pode ser artefato da janela truncada.
- **Não usar:** log1p (retransformação), Tweedie com exposição exógena (instável), hurdle (sem ganho, erros compostos) nem base GLM extrapolada.
- **Prioridade da modelagem:** tratar a extrapolação com `linear_tree=True` no LightGBM, modelagem da taxa relativa a uma expectativa estrutural estimada com regularização, ou horizonte de previsão curto com retreino frequente.

## 8. Vetor alvo definitivo
Arquivo `data_clean/modelagem/alvo_diario.parquet`, com 7.714 linhas, das quais 7.246 aptas:
| Coluna | Definição | Uso |
|---|---|---|
| `y_taxa_ene` | GNRa_ENE / potencial ∈ [0, 1] | **alvo principal** |
| `w_exposicao` | potencial × (1 − frac_ref_ausente) | peso amostral (**nunca** feature) |
| `y_gnra_ene_mwh`, `offset_log` | energia e log(cap_regra_ons·24) | Tweedie (exposição exógena) |
| `y_pos` | 1{GNRa_ENE > 0} | diagnóstico hurdle |
| `y_taxa_ene_sup` | com GNRa imputado (Q-11) | sensibilidade (banda superior) |
| `flag_safra_antiga` | FV mai–dez/2024 | controle |
| `apto_modelagem` | potencial > 0 ∧ dia completo ∧ ref. ausente ≤ 50% ∧ não EOL-SE | filtro |

Chave: `(fonte, id_subsistema, data)`. Junção com `features_diario.parquet` por `(id_subsistema, data)`.
