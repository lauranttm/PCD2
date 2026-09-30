---
tags: [fase4, eda, sanidade, vif]
data: 2026-09-23
scripts: [src/validacao_detail.py, src/eda.py]
---
# Fase 4: EDA e validação de sanidade

> ⚠️ **Revisada em [[Sabatina e Revisão (pré-modelagem)]].** Correções:
> - (E1) `fc_potencial` e `carga_liq_pot` **continham o alvo** e foram removidas do VIF.
> - (E2) a carga do balanço inclui a MMGD.
> - (E3) a Q-02 foi rebaixada.
> - (E4) o % ENE de 2024 foi explicado pela janela jan–ago.
> - O conjunto definitivo de features está em `data_clean/modelagem/`.

```bash
.venv/bin/python src/validacao_detail.py   # ~2 min: conjunto × detail, dupla contagem, referência ausente
.venv/bin/python src/eda.py                # ~5 s: tabelas em data_clean/eda/, figuras em insights/figuras/
```

## 1. Teste de sanidade × Volt Robotics
![[01_sanidade_acumulado.png]]

| Métrica | Volt | Este projeto | Leitura |
|---|---|---|---|
| Volume out/21–ago/26 (TWh) | 73,4 | **78,07** (+6,4%) | ver abaixo |
| Volume out/21–**jul**/26 (TWh) | — | **72,45** (−1,3%) | 73,4 TWh é atingido em **06/08/2026** |
| % ENE em 2024 / 2025 / 2026 | 21 / 49 / 67 | 34 / 54 / 69 | 2025–26 batem; 2024 diverge |
| Crescimento jan–ago 2026/2025 | +18,3% | +20,3% | compatível |
| Média jan–ago/2026 (MWmed) | 3.853 | 4.153 (+7,8%) | mesmo desvio do total |
| Participação do NE | 95% | 85,6% (SE = 12,7%, quase todo FV de MG/SP) | definição (volume × eventos?) |
| Dias com > 60% / > 80% de corte | 51 / 12 | 0 / 0 no diário; 119 / 27 em ≥1 hora; 121 / 28 em ≥1 semi-hora | critério da Volt não reproduzível |

**Investigação da divergência de +6,4%, com as hipóteses testadas:**
1. **Dupla contagem conjunto × usina:** ✅ descartada. A Σ geração das usinas no `_detail` bate com o conjunto (razão de 1,003 na EOL e 1,036 na FV). Há **um único** par sobreposto (`RNESF4` × `CJU_RNMNR`, out/2021), com impacto desprezível. As duplicatas exatas (1.440 linhas) já tinham sido removidas na Fase 3.
2. **Erro de conversão de unidade:** ✅ descartado. MWmed × 0,5 h = MWh. A identidade do balanço fecha, e os FCs são fisicamente plausíveis.
3. **Referência ausente (Q-11):** vai no **sentido oposto**. Ela subestima o nosso número, não o superestima.
4. **Safra/corte temporal:** ✅ **explicação mais parcimoniosa.** O acumulado até jul/2026 fica a 1,3% da Volt. O arquivo de ago/2026 do ONS foi modificado em **22/09**, depois da matéria de 17/09. A Volt provavelmente usou agosto parcial ou preliminar e uma safra anterior à republicação de set/2026 (Q-01). A divergência do % ENE em 2024 (21% × 34%) **não foi explicada**. Uma hipótese é a reclassificação de razões na republicação, mas sem uma safra antiga dos arquivos de 2024 ela **não é testável** (não verifiquei se a Wayback arquivou versões antigas dos parquets; é uma pendência).
> **Conclusão:** não há evidência de falha de agregação. O nível é compatível com o benchmark, dentro da incerteza de safra.

## 2. Viés de zero estrutural: referência ausente (novo, Q-11)
Em 134 mil semi-horas restritas, `val_geracaoreferencia = 0` enquanto a usina gera 43 MW em média (77% delas acima de 1 MW; na FV, ao meio-dia). É **referência não calculada codificada como 0**, o que força GNRa = 0. A fração dessas semi-horas cai com o tempo: EOL 19–29% em 2021–22 → < 1% em 2026.
- O `_detail` **não** resolve: Σ `val_geracaoestimada` = referência do conjunto (razão de 1,000). A lacuna é a mesma nas duas bases.
- **Faixa de sensibilidade** do GNRa perdido:
  - (A) interpolação temporal da referência, cobrindo 44% das lacunas: **0,32 TWh**;
  - (B) GNRa médio da própria usina-mês-razão: **0,93 TWh**;
  - equivale a +0,4% a +1,2% do total.
  - Os piores casos são EOL 2022 (até +3,4%) e FV 2024 (até +5,7%).
- **Implicação:** a tendência de crescimento fica levemente **superestimada**. O viés é pequeno perto do crescimento observado (100×), mas é **direcional**. A estimativa B deve ser reportada como banda de incerteza.

## 3. Estatísticas descritivas e distribuição
![[02_serie_mensal_ne.png]]
![[03_distribuicao_taxa_diaria.png]]

| Diário, NE | EOL (out/21–set/26) | UFV (abr/24–set/26) |
|---|---|---|
| Dias | 1.817 | 904 |
| Taxa ENE média / mediana | 4,0% / 0% | 14,4% / 7,9% |
| p95 / máx | 20,1% / 40,7% | 49,0% / 75,3% |
| Dias com zero | 67% (53% desde jul/23) | 43% |
| Assimetria / curtose excedente | 1,91 / 3,03 | 1,16 / 0,56 |

**Leitura crítica:** a distribuição é **inflada de zeros e assimétrica à direita**, e a taxa é limitada a [0, 1]. OLS sobre a taxa viola normalidade e homocedasticidade. **Recomendação de modelagem:**
- modelo em duas partes (hurdle): P(ENE > 0) por logit, e intensidade por beta ou fracionário logit;
- ou Tweedie para o volume;
- **não usar log(1+x)**, que distorce os zeros estruturais (testado: gerou sazonalidade espúria no STL).

## 4. Decomposição sazonal
![[04_stl_decomposicao.png]]

| Série | Método | Força da tendência | Força sazonal | Pico / vale | Amplitude |
|---|---|---|---|---|---|
| EOL NE: taxa ENE | STL mensal (59 m) | **0,93** | 0,48 | set / fev | 4,2 p.p. |
| EOL NE: FC potencial (recurso) | STL mensal | 0,24 | **0,78** | set / fev | 30,5 p.p. |

- **O regime de vento é isolado com sucesso.** O recurso é dominado pela sazonalidade (0,78). O curtailment é dominado pela **tendência** (0,93), ou seja, pelo crescimento estrutural da oferta, e só secundariamente pelo vento.
- **A sazonalidade da taxa é multiplicativa:** a amplitude cresce de ±0,5 p.p. (2022) para ±4 p.p. (2025–26). Um modelo aditivo subestima os picos recentes. Use **interação recurso × capacidade**, ou um modelo na escala logit.
- **A tendência do FC do recurso sobe de 41% para 48%.** Isso **não** é viés de sobrevivência: sobrevivência subestimaria a capacidade passada e faria o FC **cair**. É compatível com o parque novo ter turbinas de FC maior e com 2025 ter sido um ano de vento forte.
- **UFV: a sazonalidade anual não é identificável** com 30 meses (2,5 ciclos). A MSTL diária foi testada e sobreajustou (tendência retilínea, resíduo colapsado), por isso foi descartada. Declaro isso como limitação.

![[05_sazonalidade_eol_ne.png]]
> ⚠️ A média bruta por mês do ano mistura sazonalidade com crescimento: a taxa bruta tem pico em mai, e a STL, já sem a tendência, põe o pico em set.

### Efeito dia da semana: forte, não previsto no escopo inicial
![[09_efeito_dia_semana.png]]

| Taxa ENE média (abr/24–set/26) | seg–sex | sáb | dom |
|---|---|---|---|
| EOL NE | 4,6–5,7% | 9,9% | **17,7%** |
| UFV NE | 7,8–9,2% | 19,2% | **39,4%** |
| Carga NE (GWh/dia) | 322–327 | 310 | 291 (−11%) |

O efeito é não paramétrico: desvio em relação à média móvel de 28 dias, com Kruskal–Wallis p < 1e-59 nas duas fontes. **Implicação:** é obrigatório incluir dummies de sábado, domingo e **feriados** (a base de feriados ainda **não foi coletada**, é uma pendência). O mensal agrega meses com 4 ou 5 domingos e herda ruído disso.

## 5. Dinâmica intradiária
![[06_perfil_horario_ene.png]]
- **O ENE eólico é diurno:** 89% dele ocorre entre 8h e 15h59 (UFV: 94%), com centróide em 11,2 h, um perfil quase igual ao da FV.
- A correlação de Spearman horária entre ENE EOL e ENE UFV é **0,88**. A diária, entre as taxas, é 0,95.
- A correlação do ENE eólico horário com a geração solar do NE é **+0,50**, contra −0,34 com a carga.
- **Conclusão:** o curtailment eólico é dirigido pela **sobreoferta solar do meio-dia combinada com carga baixa**, não pelo vento isoladamente. Os dois alvos têm um motor comum, e isso sugere uma modelagem conjunta ou um fator sistêmico comum.

## 6. Correlação e multicolinearidade (VIF)
![[07_correlacao_spearman.png]]
![[08_vif.png]]

**Mensal NE (n = 59), todas as candidatas:**
- `cap_eol`, `cap_ufv` e `tempo` têm ρ = 1,00 entre si, com VIF de 243 / 247 / 130. **São redundantes.** Capacidade e tempo são a mesma informação numa amostra de expansão monotônica. **Use no máximo um**, de preferência uma razão com significado físico (ex.: `cap_vre / carga média`).
- `export_ne` × `fc_eol` tem ρ = 0,94 (VIF 41). A exportação é **consequência** da geração eólica: é endógena (mediadora) e **não deve ser regressora**.
- EAR local × vizinho: NE–N ρ = 0,87, NE–SE 0,70 (VIF 49 / 27 / 11). Conclusão: **um único EAR**, ou o EAR ponderado do SIN.
- A eliminação backward até VIF < 5 removeu, nesta ordem: cap_ufv (247), cap_eol (134), export_ne (33), ear_ne (8,4), tempo (6,6), ear_se (5,2). Sobraram fc_eol, carga, carga_liq_min, hidro, térmica, ear_n e ear_s, todos com VIF ≤ 3,7.
- **Janela FV (29 meses):** mesmo sem `fc_eol`, EAR NE / SE ficam em 63 / 48. Com 29 observações e ≥ 5 regressoras, o modelo FV mensal é **inviável**. **O modelo FV precisa ser diário.**

**Diário NE (abr/24–ago/26, n = 882):**
- `carga_liq_pot` = carga − potencial renovável. É a versão **não endógena** da carga líquida, porque usa o potencial e não a geração já cortada. Mas ela é combinação linear de carga + FC × capacidade (VIF 844). **Use essa variável OU os seus componentes, nunca os dois.**
- Conjunto final com todos os VIFs < 3: `cap_vre` 1,1 · `fc_eol` 1,5 · `fc_ufv` 1,4 · `carga` 2,7 · `hidro` 1,5 · `ear_se` 1,7 · `sábado` 1,2 · `domingo` 1,9.
- Correlação com a taxa ENE (EOL / UFV): domingo +0,44 / +0,50 · cap_vre +0,50 / +0,45 · carga −0,35 / −0,42 · fc_eol +0,27 / +0,25 · EAR em torno de 0.

> ⚠️ **Cautela causal:** `hidro_ne` e `termica_ne` são decisões de despacho tomadas em conjunto com o curtailment (simultaneidade). A correlação de −0,49 entre hidro NE e a taxa **não** prova efeito causal.

## 7. Teste da quebra de safra FV (Q-02)
| | FC mai–dez/2024 (safra antiga) | FC mai–dez/2025 | Diferença | t pareado, p |
|---|---|---|---|---|
| UFV NE | 26,5% | 27,8% | −1,2 p.p. | 0,003 |
| UFV SE | 23,9% | 27,2% | −3,3 p.p. | < 0,001 |
| **Placebo** UFV NE (jan–ago 2025 × 2026, ambas na safra nova) | | | −0,2 p.p. | 0,82 |
| **Placebo** UFV SE | | | +0,5 p.p. | 0,56 |
| **Controle climático** EOL NE (mai–dez 2024 × 2025) | | | −4,9 p.p. | 0,06 |

**Leitura:** o placebo reforça a quebra, porque a safra nova é estável entre anos. No SE, −12% relativo é grande demais para ser clima. No NE, parte da diferença pode vir de 2024 ter sido um ano mais fraco, como o controle eólico sugere. **Mitigação para a modelagem:** dummy `flag_safra_antiga` e uma análise de sensibilidade excluindo mai–dez/2024.

## Recomendações para a modelagem
1. **Alvo:** taxa ENE diária, com modelo hurdle ou beta. Não usar OLS nem log(1+x).
2. **Resolução diária:** é obrigatória para a FV e recomendada para a EOL, por causa do efeito semanal e da colinearidade no mensal.
3. **Regressoras:** um único indicador de escala (`cap_vre`, ou `cap_vre/carga`), FC do recurso de cada fonte, carga, um EAR, dummies de sábado, domingo e feriado, `flag_safra_antiga`. **Excluir:** exportação (endógena), tempo junto com capacidade.
4. **Validação:** temporal (rolling origin), nunca k-fold aleatório, por causa da autocorrelação e da tendência.
5. **Pendências de dados:** calendário de feriados nacionais; eventualmente, a série de MMGD, que reduz a carga medida ao meio-dia e é um motor provável do ENE diurno.
