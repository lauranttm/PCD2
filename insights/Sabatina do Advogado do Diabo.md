---
tags: [sabatina, advogado-do-diabo, probabilistico, conformal, quantilica, cenarios, pde, parpel, pre-registro]
data: 2026-09-25
scripts: [src/etl_estrutural.py, src/tratamento_macro.py, src/tratamento.py, src/modelagem_probabilistica.py]
---
# Sabatina do Advogado do Diabo

> Anterior: [[Sabatina Causal]]. Aqui a tarefa é **implodir** as certezas, reformular a arquitetura para previsão **probabilística** e testar cenários de expansão com **critérios pré-registrados**.

## 0. Duas objeções de método (registradas antes de qualquer execução)
1. **"Não encerrar até passar" é p-hacking.** Os critérios de aprovação (C1–C5) foram escritos no código (`modelagem_probabilistica.py`, docstring e `CRIT`) **antes** da primeira execução e não foram alterados depois. Foram feitas **duas iterações declaradas**, e a segunda foi motivada por diagnóstico, não por resultado. O ciclo foi encerrado sem aprovação, porque continuar iterando até passar anularia o teste.
2. **O PDE não pode melhorar o backtest.** Os testes fora da amostra anteriores **já usavam a estrutura realizada** (capacidade e linhas que de fato entraram), o que equivale a um PDE perfeito. O papel do PDE é medir o **erro de cenário** e produzir previsões **condicionais** futuras. Confirmado em §4.

## 1. Diagnóstico do Advogado do Diabo: vieses ocultos encontrados
| # | Viés / falha | Evidência | Severidade |
|---|---|---|---|
| **V1** | **A "extrapolação estrutural" da M3c era artefato de uma grade de α truncada.** A grade parava em α = 1.000 (solução de canto). Com a grade estendida até 1e7, a CV temporal escolhe **α = 1e7**, o que zera o estágio estrutural | MAE-CV EOL NE: Ridge estrutural (α = 1e3) 0,0203 contra **só intercepto 0,0144**; MAE-CV cai monotonicamente com α | 🔴 crítica: invalida a narrativa de [[Sabatina Arquitetura de Modelagem]] §6 ("deriva eliminada") como propriedade estrutural sustentada pelos dados |
| **V2** | **O modelo nunca prevê zero** | EOL NE (OOD): P(previsão > 1% \| real = 0) = **1,00**; previsão média de 6–10% em dias sem corte | 🔴 |
| **V3** | **O estágio linear prevê taxas negativas**, e o GBM gasta capacidade corrigindo | Ridge < 0 em **17–23%** dos dias de treino (EOL); nos dias com y = 0, o GBM desconta 0,008–0,063 | 🟠 |
| **V4** | **Resíduo assimétrico e heterocedástico** → métricas pontuais e intervalos simétricos inválidos | assimetria de 1,7 a 3,6; corr(resíduo, y = 0) de −0,60 a −0,69 | 🟠 |
| **V5** | **Proporção de zeros não estacionária** | treino 82–87% → teste 21–30% (EOL) | 🟠 |
| **V6** | **Previsão perfeita da estrutura nos testes OOD** (capacidade e linhas realizadas) | com a versão do PDE/PAR vigente, erro de **−21%** na solar e na GD e de −20% no teto de exportação em 14 meses | 🔴 os OOD anteriores superestimavam a capacidade de planejamento |
| **V7** | **Denominador da energia é oráculo:** o potencial (ger + GNRa) do dia de teste é o realizado | viés de energia avaliado com potencial conhecido; em planejamento, o potencial também é incerto | 🟠 |
| **V8** | **Revisões e cadastros tardios:** IBC-Br e produção industrial (vintage atual), GD ANEEL (cadastro retroativo), mapa de conjuntos mais recente (Q-09) | leve *look-ahead* | 🟡 |
| **V9** | **Fisher sobre testes dependentes** (sabatina causal) | os cortes compartilham o período de teste | 🟡 já corrigido na leitura |
| **V10** | **C2 pré-registrado não discrimina** | o **climatológico ingênuo também passa** (92% dos meses dentro, com banda comonotônica) | 🟠 C2 não tem peso probatório |

**Premissas do enunciado testadas e refutadas pelos dados:**
- **"A ilusão do D−1: SGI e manutenções programadas."** Desde set/2025, **99,5%** da energia cortada por indisponibilidade externa (REL) cita um SGI, e **0%** do ENE cita. O ENE é 100% "Controle de frequência do SIN". Manutenção explica corte **elétrico**, não **sobreoferta**. Não há viés de SGI no alvo ENE.
- **"Forçar o teto físico de exportação NE→SE."** Depois do apagão, nos dias de ENE > 20%, a exportação do NE está **mais longe** do teto (saturação de 0,35 na EOL e 0,48 na UFV) do que nos dias **sem** corte (0,51 e 0,60). O ENE é **sobreoferta do SIN inteiro**: não há para onde exportar porque o SE também sobra. O estrangulamento de rede aparece como REL/CNF. O teto entrou como variável, mas **não é o mecanismo** do alvo.

## 2. Fontes estruturais conectadas (`src/etl_estrutural.py`)
| Fonte | Conteúdo | Publicação (versão) | Uso |
|---|---|---|---|
| **PDE 2034** (EPE), painel de dados abertos (xlsx) | capacidade por fonte, SIN, 2024–2034, centralizada × MMGD | abr/2025 → **só para cortes ≥ mai/2025** (asserção no código) | **taxa de crescimento** sobre o nível do corte. O nível absoluto diverge do cadastro: MMGD 2025 PDE 35,0 GW × ANEEL 49,2 GW |
| **PAR/PEL 2024** (ONS, ciclo 2025–29) | FNESE de ponta: 15,6 GW (jan/2025) → 20,5 GW (dez/2029) | jan/2025 → cortes ≥ fev/2025 | crescimento da interligação e do teto |
| **PAR/PEL 2025** (ONS, ciclo 2026–30) | N/NE→SE: 18,5 GW (jan/2026) → 23 GW (jan/2030) | 2026 → posterior a todos os cortes | só para projeção **prospectiva** |
| **Teto empírico de exportação** | p99 da exportação das 9 às 15 h nos 90 d anteriores, defasado 2 d. NE: 11,7 GW (pré-apagão) → 9,8 GW (pós) → 13,7 GW (2026) | ex-ante | variável estrutural. Os limites do PAR/PEL são de **ponta**, não do meio-dia |

**Erro de cenário** (versão vigente em jun/2025 contra o realizado em ago/2026, NE): eólica −2,4%, **solar centralizada −21,1%**, **GD −21,3%**, interligação −6,3%, **teto −19,8%**, carga +1,1%.

## 3. Arquitetura probabilística (`src/modelagem_probabilistica.py`)
- **Quantis** τ ∈ {0,05; 0,10; 0,25; 0,50; 0,75; 0,90; 0,95} por LightGBM (objetivo quantil). O estágio linear (Ridge, grade até 1e7) entra como `init_score`, e o cruzamento de quantis é removido por ordenação. A regressão quantílica trata a massa em zero **nativamente**: o q05 vale 0 nos dias prováveis de zero, e a cobertura dos dias com y = 0 fica entre 0,67 e 1,00.
- **CQR** (Romano et al., 2019): calibração nos últimos 120 dias do treino.
- **ACI** (Gibbs & Candès, 2021) no walk-forward: α_t atualizado online (γ = 0,005), com **atraso de 2 dias** na realimentação, por causa do gap.
- **Iteração 2, conformal retrospectivo por horizonte:** previsões congeladas a partir de cortes internos trimestrais **dentro do treino** geram escores por faixa de horizonte (0–3, 3–6, 6–12 e > 12 meses). É análogo às bandas de erro retrospectivas do AEO/EIA.
- **Modos no OOD:**
  - `oraculo`: estrutura e clima realizados;
  - `planejamento`: estrutura realizada, clima por **análogos** (mesmo dia do ano em até 3 anos anteriores ao corte, misturados como ensemble);
  - `cenario_pde`: estrutura **projetada** pela versão vigente, com clima por análogos.
- **Baseline climatológico:** quantis empíricos dos 365 dias finais do treino.

## 4. Quadro de métricas probabilísticas
**(i) Operacional: walk-forward NE, ex-ante estrito (clima de D−2, carga programada), CQR + ACI.** Intervalo nominal de 90%.
| Série | Dias | **Cobertura** | Cobertura últimos 12 m | Largura média | **Winkler 90%** | MAE da mediana |
|---|---|---|---|---|---|---|
| EOL NE | 1.403 | **89,4%** | 90,7% | 0,133 | 0,197 | 0,0453 |
| UFV NE | 530 | **88,7%** | 90,2% | 0,451 | 0,550 | 0,1203 |
**C4 ✅ aprovado** (tolerância de ±2 p.p.).

**(ii) Estrutural: OOD congelado, 8 testes. Iteração 1 (CQR calibrado em horizonte ≈ 0):**
| Modo | Cobertura 90% (faixa entre testes) | Testes em [85, 95]% | Winkler melhor que o climatológico |
|---|---|---|---|
| Oráculo | 57–93% | 2/8 | 4/8 |
| Planejamento | 59–85% | 0/8 | 1/8 |
| Cenário PDE | 53–85% | 0/5 | 0/5 |
Diagnóstico: o conformal perde a garantia porque a **permutabilidade** falha sob mudança estrutural. A calibração em h ≈ 0 é aplicada a horizontes de até 20 meses.

**(iii) Estrutural: iteração 2 (conformal retrospectivo por horizonte), α por CV:**
| Modo | Cobertura 90% média | C1: testes em [85, 95]% | C2: meses com energia dentro (comonotônico) | C3: Winkler < climatológico | Winkler médio (modelo × climatológico) |
|---|---|---|---|---|---|
| Oráculo | 85,4% | 3/8 ❌ | 95% ✅* | **8/8 ✅** | 0,425 × 0,588 |
| **Planejamento** | 78,4% | 2/8 ❌ | 93% ✅* | 4/8 ❌ | 0,572 × 0,588 |
| **Cenário PDE (C5)** | 84,1% | 1/5 ❌ | 93% ✅* | 2/5 ❌ | 0,563 × 0,576 |
\* **Sem valor probatório**: o climatológico ingênuo também passa (92%). Com α = 1.000 fixo (a M3c antiga) o quadro é o mesmo: C1 3/1/1, C3 8/5/2.

Cobertura por faixa de horizonte (planejamento, α por CV): **não é monotônica**. Por exemplo, EOL NE jun/25 dá 66/52/87/92%, e EOL N dez/24 dá 14/27/48/64%. O erro vem de **regimes específicos** (o N importa corte do NE; 2025 teve uma sequência de meses atípica), não só do horizonte.

## 5. Veredito (critérios pré-registrados)
| Critério | Resultado |
|---|---|
| C1: cobertura OOD calibrada | ❌ reprovado (melhor caso: 3/8 no oráculo) |
| C2: energia mensal | ✅ nominal, **mas não discriminante** (V10) |
| C3: Winkler contra climatologia | ✅ só no oráculo (8/8). ❌ no planejamento (4/8) e no cenário (2/5) |
| **C4: operacional (ACI)** | ✅ **aprovado**: 89,4% e 88,7% |
| **C5: cenário PDE/PAR** | ❌ **reprovado** (C1 1/5, C3 2/5) |

**Conclusão:**
- O projeto **agora suporta inferência estocástica**: quantis, intervalos conformais, ensembles de clima e cenários de expansão.
- As bandas **operacionais** (dia seguinte) **têm cobertura válida**.
- Para **planejamento de longo prazo**, as bandas **não passam** no teste de calibração com a estrutura projetada pela versão vigente e **não superam a climatologia**. A incerteza de cenário (−21% na solar em 14 meses) domina.

**Para o longo prazo, o recomendado honesto é:**
1. **propagar a incerteza de cenário**: ensemble sobre trajetórias de expansão calibradas pelo erro histórico das versões do PDE, com vários ciclos;
2. **usar a climatologia recalibrada** como referência mínima, já que o modelo não a supera;
3. **reavaliar em tempo real** (nova janela fora da amostra) a cada trimestre, com os mesmos critérios pré-registrados.

## 6. Reprodução
```bash
.venv/bin/python src/etl_estrutural.py
.venv/bin/python src/tratamento.py && .venv/bin/python src/tratamento_macro.py     # balanço com aquecimento; teto de exportação
.venv/bin/python src/modelagem_probabilistica.py            # iteração 1 + walk-forward ACI (~3 min)
.venv/bin/python src/modelagem_probabilistica.py --it2      # iteração 2: conformal retrospectivo por horizonte (~1,5 min)
```
Saídas: `data_clean/eda/prob_*`.

## Fontes
[EPE — Dados abertos do PDE 2034](https://www.epe.gov.br/pt/publicacoes-dados-abertos/dados-abertos/dados-abertos-do-painel-de-consolidacao-do-plano-decenal-de-expansao-de-energia-2034) · [ONS — PAR/PEL 2024](https://www.ons.org.br/paginas/energia-no-futuro/suprimento-eletrico/parpel2024/sumario-executivo/index.html) · [ONS — PAR/PEL 2025](https://www.ons.org.br/Paginas/energia-no-futuro/suprimento-eletrico/parpel2025/sumario-executivo/index.aspx) · [ANEEL — SIGA](https://dadosabertos.aneel.gov.br/pt_BR/dataset/siga-sistema-de-informacoes-de-geracao-da-aneel/resource/2f65a1b0-19b8-4360-8238-b34ab4693d55) (identificado; não usado: snapshot sem versões históricas) · Romano, Patterson & Candès (2019), *Conformalized Quantile Regression* · Gibbs & Candès (2021), *Adaptive Conformal Inference Under Distribution Shift*.
