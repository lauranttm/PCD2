---
tags: [dicionario, dados, fase3]
atualizado: 2026-09-23 (v2, sabatina)
script: src/tratamento.py
---
# Dicionário de Dados (`data_clean/`)

> **Convenções globais**
> - **Chave de subsistema** `id_subsistema` ∈ {`N`, `NE`, `S`, `SE`}, em que `SE` = Sudeste/Centro-Oeste. Harmonização: `strip()` + `upper()` + mapeamento de nomes. `SIN` (balanço) e `PY` (capacidade) são excluídos. Ver [[Fase 2 - Aquisição ETL#Harmonização de subsistemas necessária (Fase 3)]].
> - **Fonte** `fonte` ∈ {`EOL`, `UFV`}. A UFV só existe a partir de 2024-04 (D1).
> - **Tempo:** `din_instante` marca o **início** do intervalo (00:00…23:30 na restrição; 00:00…23:00 no balanço). Horário de Brasília, sem horário de verão desde 2019.
> - **Energia:** MWmed semi-horário × 0,5 h = MWh. MWmed horário × 1 h = MWh.
> - **Janela:** 01/10/2021 a 21/09/2026 23:30 (último dado publicado em 22/09). **Set/2026 está incompleto** (`mes_completo = False`).
> - **Sufixos no painel:** `_eol` / `_ufv` indicam a fonte.

---

## 1. `restricao_semihoraria`: usina/conjunto × semi-hora (16,0 mi linhas)
Base atômica. Todos os agregados derivam dela, e a conservação de massa foi verificada com diferença de 0 MWh.

| Variável (código) | Campo na fonte | Unidade | Tratamento | Por que está no escopo |
|---|---|---|---|---|
| `fonte` | (arquivo de origem) | — | `EOL` = `restricao_coff_eolica_usi`; `UFV` = `restricao_coff_fotovoltaica` | Tecnologias com regimes de recurso distintos, analisadas separadamente (D1) |
| `id_subsistema` | `id_subsistema` | — | Harmonização global | Unidade espacial do despacho energético do ONS |
| `id_estado` | `id_estado` | — | nenhum | Geografia fina, para análise descritiva |
| `id_ons` | `id_ons` | — | **Chave da usina/conjunto.** Nunca usar `nom_usina`, que varia na caixa em 65 ids. | Identificador estável |
| `ceg` | `ceg` | — | `"-"` indica conjunto | Ligação com o cadastro ANEEL e a capacidade |
| `din_instante` | `din_instante` | timestamp | restrito à janela | Resolução nativa de 30 min |
| `val_geracao` | `val_geracao` | MWmed | Mantido bruto, inclusive 16 valores negativos (consumo auxiliar), sinalizados por `flag_geracao_negativa` | Geração verificada. Inclui a geração em teste desde a republicação de set/2026 ([[Quebras metodológicas ONS#Q-01]]). |
| `val_geracaoreferencia` | `val_geracaoreferencia` | MWmed | nenhum | Geração estimada sem limitação (RO-AO.BR.13). **Não serve como potencial fora de restrição**, porque há semi-horas com ger > 0 e ref = 0. |
| `val_geracaolimitada` | `val_geracaolimitada` | MWmed | nenhum. **Nulo = sem limitação**; zero = ordem de desligamento | Define o indicador de restrição |
| `val_disponibilidade` | `val_disponibilidade` | MWmed | nenhum. Tem outlier de 7.779 MW, ainda não usado | Disponibilidade eletromecânica |
| `restrito` | derivado | bool | `val_geracaolimitada.notna()` | Equivale 100% à existência de uma razão |
| `cod_razaorestricao` | `cod_razaorestricao` | cat. | `strip/upper`; `''` → nulo (mai–dez/2024 FV); restrito sem código → `SEM_RAZAO` (42 casos) | **`ENE` isola o alvo** (sobreoferta), separando-o de `REL` (indisponibilidade externa/rede) e `CNF` (confiabilidade elétrica) |
| `cod_origemrestricao` | `cod_origemrestricao` | cat. | idem | O `ENE` é 100% `SIS` (sistêmico), coerente com a definição |
| `gnra_mwmed` | `val_geracaonaorealizadaapurada` | MWmed | **Oficial** quando existe. Senão, **proxy** `max(ref − ger, 0)` nas semi-horas restritas. Fora de restrição = **0 (zero estrutural)**. Proxy × oficial: erro máximo 2e-13 MW em 3,43 mi semi-horas. | **Variável-alvo** (geração frustrada) |
| `gnra_origem` | derivado | cat. | `oficial` / `proxy` / `sem_restricao` | Rastreabilidade do método |
| `num_minutos_ene`, `num_minutos_restricao` | idem | min | Nulos na FV de mai–dez/2024 | Duração intra-semi-hora (uso futuro) |
| ~~`periodo_com_recurso`~~ | — | — | **Removida na v2**: não era usada a jusante. O zero estrutural da FV noturna é tratado pela agregação em energia e pelo `potencial > 0` do `apto_modelagem` | — |
| `flag_safra_antiga` | derivado do manifesto | bool | `Last-Modified` < 2026-01-01, que corresponde à FV mai–dez/2024 | Controle da quebra [[Quebras metodológicas ONS#Q-02]] |
| `flag_geracao_negativa` | derivado | bool | `val_geracao < 0` | Qualidade |
| `safra` | `_manifest.csv` | timestamp | `Last-Modified` do arquivo no S3 do ONS | Reprodutibilidade (Q-01) |

**Limpeza aplicada:** remoção de 1.440 duplicatas exatas (`CJU_RNSDMA`, nov/2021). Depois dela, a asserção de unicidade de `(fonte, id_ons, din_instante)` passa.

---

## 2. `curtailment_semihorario`: fonte × subsistema × semi-hora (370 mil)
Soma das usinas em cada semi-hora. Preserva **integralmente** a dinâmica intradiária.

| Variável | Unidade | Definição |
|---|---|---|
| `ger_mwmed` | MWmed | Σ `val_geracao` |
| `gnra_total_mwmed` | MWmed | Σ `gnra_mwmed` (todas as razões) |
| `gnra_{ene,cnf,rel,sem_razao}_mwmed` | MWmed | Σ `gnra_mwmed` por razão. A soma das quatro é igual a `gnra_total`. |
| `potencial_mwmed` | MWmed | `ger + gnra_total`: o que teria sido gerado sem nenhuma restrição |
| `n_usinas`, `n_usinas_restritas`, `n_usinas_restritas_ene` | contagem | Extensão espacial da restrição |
| `flag_safra_antiga` | bool | Alguma usina da semi-hora é de safra antiga |

## 3. `curtailment_perfil_intradiario`: fonte × subsistema × mês × slot (12 mil)
Média, por slot `HH:MM`, de `ger`, `gnra_total`, `gnra_ene` e `potencial` (MWmed). **Justificativa:** a agregação diária e a mensal eliminam a forma do dia. Esta tabela a preserva, o que é essencial para a FV, cujo curtailment se concentra das 8h às 15h, e para testar a hipótese de que o curtailment eólico também é diurno (ver [[Fase 3 - Tratamento#Achados]]).

## 4. `curtailment_diario` / `curtailment_mensal`
| Variável | Unidade | Definição | Justificativa |
|---|---|---|---|
| `ger_mwh`, `gnra_*_mwh`, `potencial_mwh` | MWh | Σ(MWmed × 0,5) | **Energia**, não média de potência. A média de 24 h dilui a FV com as horas noturnas. A soma de energia não tem esse viés. |
| `taxa_curtailment_ene` | fração | `gnra_ene_mwh / potencial_mwh` | Alvo **normalizado**. Remove o efeito escala do crescimento da capacidade. |
| `taxa_curtailment_total` | fração | `gnra_total_mwh / potencial_mwh` | Comparação com o benchmark |
| `gnra_ene_pico_mw` | MW | máx. semi-horário de `gnra_ene` | Intensidade instantânea, que a soma diária achata |
| `potencial_pico_mw` | MW | máx. semi-horário do potencial | |
| `horas_com_ene` | h | nº de semi-horas com `gnra_ene > 0` × 0,5 | Duração da restrição |
| `hora_centroide_ene` (diário) | h | Centro de massa horário do `gnra_ene`, com centro do slot = início + 15 min. Nulo quando não há ENE. | Detecta migração do horário do curtailment |
| `n_slots` / `dia_completo` (diário) | — | 48 slots | Não há dia incompleto |
| `dias_com_ene`, `n_dias`, `mes_completo` (mensal) | — | | Set/2026 é parcial |

## 5. `capacidade_diaria` / `capacidade_mensal`: série cumulativa
**Fonte:** `capacidade-geracao`, snapshot de 22/09/2026, **uma linha por unidade geradora**. Filtro: `nom_tipousina` ∈ {EOLIELÉTRICA, FOTOVOLTAICA}.

| Variável | Unidade | Definição |
|---|---|---|
| `cap_operacao_mw` | MW | Σ `val_potenciaefetiva` das unidades com `dat_entradaoperacao ≤ d` e sem desativação até `d` |
| `cap_com_teste_mw` | MW | Idem, usando `dat_entradateste` (comissionamento) |
| **`cap_regra_ons_mw`** ⭐ | MW | **Denominador recomendado.** Replica a regra do numerador: unidades em teste ou em operação comercial **dentro de grupos de apuração** (conjunto do `_detail`, ou o próprio CEG quando a usina é individual) **que já têm ≥1 unidade em operação comercial**. A unidade conta a partir de `max(dat_entradateste, 1ª operação comercial do grupo)`. |
| `cap_em_teste_mw` | MW | `cap_com_teste − cap_operacao` |
| `n_unidades_operacao` | contagem | nº de unidades em operação comercial |
| mensal: `*_media`, `*_fim`, `cap_adicionada_mw` | MW | média do mês, último dia, e diferença mês a mês do fim |

**Validação empírica do denominador**, pelo fator de capacidade potencial `potencial_mwh / (cap × horas)`:

| | FC com `cap_operacao` | FC com `cap_com_teste` | FC com `cap_regra_ons` |
|---|---|---|---|
| UFV NE: correlação com a fração em teste | **+0,26** (numerador inflado pela geração em teste) | **−0,40** (correção excessiva) | **−0,01** ✅ |
| EOL NE: correlação | +0,03 | −0,07 | −0,03 ✅ |
| FC médio: EOL NE / EOL S / EOL N / UFV NE / UFV SE | 0,44 / 0,33 / 0,50 / 0,28 / 0,27 | | 0,44 / 0,33 / 0,50 / 0,27 / 0,26, todos fisicamente plausíveis |

**Cobertura:** 100% dos MW do cadastro têm CEG presente nas bases de restrição `_detail`. Os dois universos coincidem.

**Limitações:** ver [[Quebras metodológicas ONS#Q-06]] a Q-08: viés de sobrevivência, potência "efetiva" que o dicionário descreve como nominal, e CEGs que migraram de conjunto.

## 6. `balanco_horario` / `_diario` / `_mensal`
| Variável | Campo na fonte | Unidade | Tratamento / definição | Justificativa |
|---|---|---|---|---|
| `ger_{hidraulica,termica,eolica,solar}_mwmed` | `val_ger*` | MWmed (h) / MWh (d, m) | 2021–2022 vêm como **string** e são convertidos (sem vírgula decimal, 0 falhas) | Matriz de despacho; a geração inflexível compete com a renovável variável |
| `carga_mwmed` | `val_carga` | MWmed / MWh | idem | Demanda que absorve a oferta |
| `intercambio_liquido_mwmed` | `val_intercambio` | MWmed / MWh | **Sinal determinado empiricamente: > 0 = exportação.** A identidade `carga = Σger − intercâmbio` fecha com resíduo mediano de 0,00 MW (p99 de 52 MW). | Capacidade de escoamento do NE para os outros subsistemas |
| `vre_mwmed` | derivado | MWmed | eólica + solar | |
| `carga_liquida_mwmed` | derivado | MWmed | `carga − vre` | Proxy clássico de risco de sobreoferta (*duck curve*) |
| `carga_pico_mw`, `carga_liquida_min_mw` | derivado | MW | máx./mín. horário do dia (mínimo do mês no mensal) | Preservam o extremo intradiário |
| `penetracao_vre` | derivado | fração | `vre_mwh / carga_mwh` | Pode passar de 1 no NE, que exporta |

Observação: a linha `SIN` é excluída. A soma dos intercâmbios dos subsistemas não é zero (≈ 560 MW em média) por causa do intercâmbio internacional.

## 7. `ear_diario` / `ear_mensal`
| Variável | Campo na fonte | Unidade | Tratamento | Justificativa |
|---|---|---|---|---|
| `ear_mwmes` | `ear_verif_subsistema_mwmes` | MWmês | string → float (2021–22) | Estoque hídrico. Reservatório cheio reduz a flexibilidade de "guardar água" e aumenta a pressão sobre o curtailment. |
| `ear_max_mwmes` | `ear_max_subsistema` | MWmês | idem | |
| `ear_pct` | `ear_verif_subsistema_percentual` | % | Consistência verificada: `mwmes/max` bate com o %, desvio ≤ 0,0001 p.p. | Versão normalizada |
| mensal: `ear_pct_media`, `ear_pct_fim`, `ear_pct_var_mes` | — | % / p.p. | média, último dia e variação mensal | |

## 8. `painel_diario` / `painel_mensal`: base analítica
Grade completa subsistema × período (4 × 1.817 dias; 4 × 60 meses), em formato largo, com sufixos `_eol`/`_ufv` para curtailment e capacidade.

**Semântica de NaN × 0 (crítica para a modelagem):**
- `gnra_*_ufv` é **NaN** antes de 2024-04, porque a base não existe, **nunca 0**.
- `gnra_*_ufv` é **NaN** nos subsistemas N e S, porque não há usina FV monitorada. `cap_*_ufv` = 0 nesses subsistemas.
- `gnra_*` = **0** quando há usinas mas não houve restrição: é um zero real.
- A EOL SE só existe a partir de 2025-06 (1 conjunto, `CJU_BASDA1`, 0,14% do GNRa eólico). **Recomendação: excluir da modelagem.**

---

## 9. Tabelas adicionadas na sabatina (v2, 23/09/2026)

### `restricao_semihoraria`: colunas novas (Q-11)
| Variável | Unidade | Definição | Uso |
|---|---|---|---|
| `flag_ref_ausente` | bool | restrito ∧ `val_geracaoreferencia` = 0 ∧ `val_geracao` > 0 | qualidade do alvo |
| `gnra_imput_mwmed` | MWmed | nas lacunas, média do GNRa válido da mesma usina-mês-razão; 0 no resto | **só** sensibilidade (banda superior). Não causal: usa o próprio mês |

### `curtailment_diario`: colunas novas
`ref_mwh` (Σ referência), `gnra_imput_mwh`, `gnra_ene_imput_mwh`, `usina_slots_restritos`, `slots_ref_ausente`, `frac_restr_ref_ausente` (= lacunas / usina-semi-horas restritas).

### `recurso_diario`: fonte × subsistema × dia (exógeno)
| Variável | Campo na fonte | Unidade | Tratamento | Justificativa |
|---|---|---|---|---|
| `vento_ms` | `val_ventoverificado` (`_detail` EOL) | m/s | leituras válidas (`flg_dadoventoinvalido` = 0); usina-dia com ≥ 50% válidas; média ponderada pela potência do CEG | substitui o `fc_potencial`, que continha o alvo |
| `irradiancia_wm2` | `val_irradianciaverificado` (`_detail` FV) | W/m² (média de 24 h) | idem, e ≤ 1.500 W/m² (Q-12) | idem. **Só existe desde abr/2024** |
| `cap_com_medicao_mw`, `n_usinas_medicao` | — | MW, contagem | cobertura da medição | controle de qualidade |

### `carga_mmgd_horaria` / `carga_mmgd_diaria` (API Carga Verificada do ONS)
| Variável | Campo na fonte | Unidade | Tratamento |
|---|---|---|---|
| `carga_global_*` | `val_cargaglobal` | MWmed / MWh | `din_referenciautc` marca o **fim** da semi-hora em UTC → início em horário local; semi-hora → hora (média) → dia (soma) |
| `carga_sem_mmgd_*` | `val_cargaglobalsmmgd` | idem | **carga que o sistema centralizado atende** (Q-13) |
| `mmgd_*` | `val_cargammgd` | idem | geração distribuída estimada pelo ONS |
| `mmgd_pico_mw`, `carga_sem_mmgd_min_mw`, `carga_sem_mmgd_pico_mw` | — | MW | extremos horários do dia |
Identidade verificada: global = sem MMGD + MMGD (resíduo p99 de 0,00 MW). Áreas usadas: N, NE, S, **SECO** (Q-15).

### `gd_aneel_mensal`: subsistema × mês
| Variável | Fonte | Unidade | Tratamento |
|---|---|---|---|
| `gd_ufv_adicionada_mw` | ANEEL `MdaPotenciaInstaladaKW` | MW | soma por mês de **`DatConexao`** (arquivo técnico FV, join por código; Q-14) |
| `gd_ufv_cap_mw` | idem | MW | acumulado |
| `gd_ufv_cap_inversor_mw` | `MdaPotenciaInversores` | MW | acumulado (limite AC) |
UF → subsistema derivado do cadastro ONS por maioria (BA→NE, PA→N, PR→S).

### `interligacao_diaria`: subsistema × dia
| Variável | Unidade | Definição |
|---|---|---|
| `interlig_{n,ne,s,se}_mva` | MVA | Σ √3·V(kV)·I(A)/1000 das linhas com terminais no subsistema e no vizinho; I = `val_capacoperlongacomlimit`. Linhas sem capacidade: mediana da mesma tensão (10 de 57) |
| `interlig_total_mva` | MVA | soma dos vizinhos. **Teto térmico, não limite operativo** |

### `feriados_diario`: subsistema × dia
`feriado_nacional`, `ponto_facultativo` (Carnaval, Quarta de Cinzas, Corpus Christi), `frac_pop_feriado_estadual` (população em feriado estadual / população do subsistema, IBGE 2025), `sabado`, `domingo`, `feriado_em_dia_util` (separa o feriado do efeito de fim de semana), `ponte` (sexta após feriado na quinta, segunda antes de feriado na terça).

### `modelagem/alvo_diario` e `modelagem/features_diario`
Definições, linhagem e decisões em [[Sabatina e Revisão (pré-modelagem)#8. Vetor alvo definitivo]] e `data_clean/modelagem/auditoria_features.csv`. Features derivadas principais:
| Variável | Fórmula | Vazamento? |
|---|---|---|
| `idx_sobreoferta` | [0,75·(UFV + GD) + 0,45·EOL − carga média passada 365 d] / interligação | não (pesos fixos, janela passada) |
| `anom_carga_sem_mmgd_mwh` | carga sem MMGD do dia / média dos 28 d anteriores − 1 | não (base passada; numerador observado no dia) |
| `carga_ref_365_mwh` | `shift(1).rolling(365)` da carga global | não |
| `oferta_vre_rel`, `share_gd_na_vre`, `escoamento_rel`, `vale_carga_rel`, `mmgd_rel_carga` | razões | não. **Fora do conjunto final** por VIF (co-tendência com o tempo) |
