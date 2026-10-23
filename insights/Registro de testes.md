---
tags: [governanca, multiplicidade, pre-registro, hold-out, plano-pos-auditoria]
data: 2026-10-15
tarefa: G1 (plano pós-auditoria)
---
# Registro de testes e orçamento de α

> Tarefa G1 do [plano pós-auditoria](https://claude.ai/code/artifact/c753883a-a1e1-4cd8-b9f2-42954ec53960). Resolve C3 e as perguntas 16 e 81 da [auditoria](https://claude.ai/code/artifact/f1e19191-513b-4649-92aa-c9d60e6be459).
> **Regra:** toda hipótese nova cita aqui, ANTES de rodar, a janela em que será julgada e quanto α consome. Esta nota só cresce: linhas antigas nunca são editadas.

## 1. Janelas de avaliação
| Janela | Período | Status | Uso permitido |
|---|---|---|---|
| Desenvolvimento | 2021-10-01 a 2026-08-31 | **gasta** (usada por sabatinas e H1–H5) | só análises exploratórias; nenhuma decisão nova se apoia nela |
| Hold-out único | 2026-09-01 até o último dia com alvo publicado na data da A1 | **reservada** | uma única avaliação do v2.0 congelado e dos baselines (A1, B1) |
| Prospectiva | do congelamento de cada mudança em diante | aberta | única janela que decide hipóteses novas |

## 2. Congelamento do v2.0 (G2, 15/10/2026)
- Tag git **`v2.0-congelado`** → commit `9aca170bcda77dceb85149486e4847def5a13cae`.
- O v2.0 não é um arquivo de modelo fixo: ele retreina a cada 7 dias. O que fica congelado é o **código** e o **protocolo** (CQR + ACI, γ = 0,005, gap 1 d, passo 7 d).
- sha256 dos módulos que definem o modelo:

| Arquivo | sha256 |
|---|---|
| `comum.py` | `565f975f00e4f8b28862e243d36999261134c58d0dd774b475aad646722fde09` |
| `alvo_features.py` | `868264e9017e384f3dbdf5b79b5ee450362966325ac9f8ff64c0809c0eb7e605` |
| `tratamento.py` | `493744a42cbeab51bc019b71d08d273a784b36e57ef52bff78cfe0392f09ad92` |
| `tratamento_macro.py` | `fc9ce7f88143809607597f3fb31e25431b0125a760b4e13bd91e1a45012910c2` |
| `modelagem_probabilistica.py` | `5436f1a7852a560db4ebc01e7cd78d6825a25d0159881ec1786e5b5c33e7fe3d` |
| `modelagem_walkforward.py` | `547004f7b4470c0ea99e40637832f59f6071624a96ba918c4b93e1d8ff471998` |
| `h1_carga_residual.py` | `dc0045d4bdde1a6e9e8c9601f6ce2b5cca4a18a1bfdac4e6e5dd47e326de0fd6` |
| `producao_modelo.py` | `e5d25d3769cb5a54330556d0f1e71e64d44adc1e111836db1cb47a073d7a5ee5` |
| `producao_diaria.py` | `096479cc49460b97a08b3926538de21bff91cf3479ac34b2d0e5a9321abfde3d` |

## 3. Inventário dos testes já feitos (todos na janela de desenvolvimento)
Contagem a partir dos CSVs em `data_clean/eda/` (uma linha = uma comparação formal).

| Etapa | Data | Comparações | Arquivo |
|---|---|---|---|
| Sabatina de pré-modelagem: diagnóstico de loss | 23/09 | 44 | `diagnostico_loss_diebold_mariano.csv` |
| Sabatina de arquitetura: walk-forward (3 iterações) | 24/09 | 92 | `wf_diebold_mariano{,_it4,_final}.csv` |
| Sabatina de arquitetura: OOD congelado (3 iterações) | 24/09 | 144 | `ood_diebold_mariano{,_it4,_final}.csv` |
| Sabatina causal: walk-forward + OOD (teste de sinal em 8 cortes) | 25/09 | 14 + 5 | `causal_wf_metricas.csv`, `causal_ood_inferencia.csv` |
| Advogado do Diabo: critérios C1–C5 (2 iterações) | 25/09 | 11 | `prob_veredito_criterios{,_it2}.csv` |
| H1 a H4 (K1 e K2, EOL e UFV) | 30/09–01/10 | 16 | `h{1..4}_veredito.csv` |
| H5 (critérios V e K + descritivos, EOL e UFV) | 14/10 | 16 | `h5_veredito.csv` |
| Sensibilidades (H1 republicações, H5 reescritos) | 30/09, 14/10 | 14 | `h1_sensibilidade_revisao.csv`, `h5_sensibilidade_reescritos.csv` |
| **Total** | | **≈ 356** | |

**Leitura:** as sabatinas foram exploratórias (escolha de arquitetura), sem pré-registro de decisão única. Só H1–H5 tiveram critérios pré-registrados. Ainda assim, todas usaram a mesma janela, e é isso que motiva o hold-out.

## 4. Correção global retroativa (Holm) sobre os testes decisórios H1–H5
Família: o teste K1/V de MAE de cada hipótese e de cada série (14 testes). α = 0,05.

| Teste | t | p | p (Holm) | Significativo após Holm |
|---|---|---|---|---|
| H1 K1 EOL | −5,61 | < 0,0001 | < 0,0001 | sim |
| H5 M1 vs M0 UFV | −4,59 | < 0,0001 | 0,0001 | sim |
| H5 M1 vs B1 EOL | −4,39 | < 0,0001 | 0,0001 | sim |
| H5 M0 vs B1 EOL | −4,29 | < 0,0001 | 0,0002 | sim |
| H1 K1 UFV | −3,50 | 0,0005 | 0,0046 | sim |
| H5 M0 vs B1 UFV (modelo pior) | +2,15 | 0,031 | 0,28 | não |
| H4 K1 EOL | +1,68 | 0,094 | 0,75 | não |
| H3 K1 UFV | +1,52 | 0,13 | 0,89 | não |
| H3 K1 EOL | +1,47 | 0,14 | 0,89 | não |
| H2 K1 UFV | −1,46 | 0,14 | 0,89 | não |
| H2 K1 EOL | +1,17 | 0,24 | 0,96 | não |
| H5 M1 vs B1 UFV | +0,60 | 0,55 | 1,00 | não |
| H5 M1 vs M0 EOL | −0,52 | 0,60 | 1,00 | não |
| H4 K1 UFV | +0,01 | 0,99 | 1,00 | não |

**Conclusões que sobrevivem à correção:** H1 nas duas séries e a vantagem do v2.0 sobre o ONS calibrado na EOL. A piora do v2.0 contra o ONS na UFV **deixa de ser significativa** após Holm; a conclusão "o modelo não agrega valor na UFV" continua de pé, porque ela vem de o modelo **não vencer** o ONS, e não de ser significativamente pior.

## 5. Orçamento de α do ciclo novo
- **Hold-out (A1 + B1):** avaliação **confirmatória por consistência**, não por significância (~43 dias). Critérios na seção 6. Não consome α.
- **Janela prospectiva:** cada série (EOL, UFV) é uma família. Dentro dela, Holm sobre as hipóteses pré-registradas no ciclo. Plano atual: **F1, M4 e M1** (m = 3 por série). Uma hipótese nova entra na família por esta nota, antes de rodar.
- **Exploratório:** tudo o que rodar na janela de desenvolvimento (A2, A4–A8, M8, sensibilidades) é rotulado "exploratório" e não decide nada.

## 6. Pré-registro da A1 + B1 (hold-out único) — 15/10/2026, antes de qualquer dado do hold-out ser lido
- **Modelo:** v2.0 na tag `v2.0-congelado`, sem nenhuma alteração. Mesmo protocolo do walk-forward oficial (`walk_forward_aci`, extra = feature H1).
- **Dados:** ETL nova em diretório próprio (`holdout_2026-10/`), nunca sobre `data_raw/` ou `data_clean/`.
- **Janela:** de 2026-09-01 até o último dia com alvo apto na data da execução.
- **Braços:** v2.0, P0 (persistência de 7 dias disponíveis), climatologia (quantis da taxa nos 365 dias finais do treino), B0 (ONS bruto) e B1 (ONS calibrado da H5).
- **Paridade:** as previsões do v2.0 até 2026-08-31 têm de reproduzir `prob_wf_aci_H1_*` (tolerância 1e-9). Sem paridade, a A1 é inválida.
- **Critérios de consistência (EOL e UFV):**
  1. **Ordem:** a ordem de MAE entre v2.0, B0 e B1 é a mesma da janela de desenvolvimento (EOL: v2.0 < B0 ≈ B1; UFV: B0 < B1 < v2.0).
  2. **EOL:** MAE do v2.0 abaixo do B0.
  3. **Cobertura de 90% do v2.0** entre 81% e 99% (IC binomial de 95% com ~43 dias).
  4. **Contra a persistência:** MAE do v2.0 abaixo do P0.
- **Decisão fixada antes:** se o critério 1 ou o 2 falhar na EOL, o v2.0 perde o status de modelo oficial até a janela prospectiva decidir. DM e IC por bootstrap são reportados, mas não decidem (amostra pequena).

## 7. Resultado da A1 + B1 (15/10/2026) — pré-condição de paridade FALHOU
**Execução:** `src/a1_holdout.py`, estado `holdout_2026-10/`, código idêntico à tag (`git diff v2.0-congelado -- src` vazio, fora o script novo). Hold-out: 2026-09-01 a 2026-10-13, 43 dias por série.

**Paridade (critério pré-registrado): falhou.** Máx |dif| de 0,082 (EOL) e 0,057 (UFV) nas previsões até 31/08.
- **Diagnóstico:** o alvo é idêntico. A diferença vem de **revisões dos dados de entrada pelo ONS** entre a safra do backtest (30/09) e a de hoje: `cap_eol_mw` (até 17,4 MW), `ear_pct` (até 0,024 p.p.), ENA e `vento_ms` (até 0,003). A primeira data afetada é 2023-09-26 (EOL).
- **Efeito nas métricas da janela de desenvolvimento:** desprezível. MAE EOL 0,0590 → 0,0595; UFV 0,1093 → 0,1098; cobertura igual (±0,2 p.p.). Diferença média da mediana: 0,005 (EOL) e 0,006 (UFV).
- **Leitura:** o critério foi mal especificado. Ele deveria exigir paridade de **código** com os mesmos dados (já comprovada pelo `teste_producao_paridade.py`, 28/28), e não de dados entre safras. Pela letra do pré-registro, a A1 é **inválida**. Qualquer emenda foi escrita **depois** de ver os resultados abaixo e tem de ser decidida pela usuária.

**Resultados (safra atual dos dados; rotulados "condicionais à emenda"):**

| | v2.0 | B0 (ONS bruto) | B1 (ONS calibrado) | P0 | Climatologia | Cobertura v2.0 |
|---|---|---|---|---|---|---|
| EOL MAE | 0,060 | 0,063 | **0,047** | 0,075 | 0,076 | 97,7% |
| UFV MAE | 0,114 | **0,050** | 0,051 | 0,166 | 0,175 | 88,4% |

| Critério | EOL | UFV |
|---|---|---|
| 1. Mesma ordem da janela de desenvolvimento | ❌ B1 < v2.0 < B0 (era v2.0 < B0 ≈ B1) | ✅ B0 < B1 < v2.0 |
| 2. v2.0 < B0 (EOL) | ✅ por pouco (IC 95% da diferença: −0,025 a +0,023) | — |
| 3. Cobertura de 90% em [81%, 99%] | ✅ 97,7% (larga demais) | ✅ 88,4% |
| 4. v2.0 < P0 | ✅ | ✅ |

- Nenhuma diferença do v2.0 contra B0 ou B1 é significativa na EOL (DM p ≥ 0,22). Na UFV, o v2.0 é significativamente pior que o ONS (p < 0,001), como na H5.
- **Decisão pré-registrada aplicada:** o critério 1 falhou na EOL → **o v2.0 perde o status de modelo oficial até a janela prospectiva decidir.** Esta decisão vale nas duas leituras (A1 inválida ou válida com emenda), porque nenhuma delas dá evidência a favor do v2.0 sobre o ONS no hold-out.

## 8. Emenda do critério de paridade (15/10/2026, decidida pela usuária DEPOIS de ver os resultados da A1)
- **Emenda:** o critério de paridade da A1 passa a ser **paridade de código** (mesmo código da tag, com os mesmos dados, já comprovada pelo `teste_producao_paridade.py`, 28/28), mais uma **tolerância de safra**: a diferença de MAE na janela de desenvolvimento entre a safra do backtest e a safra atual deve ficar abaixo de 2%. Medido: +0,8% (EOL) e +0,5% (UFV) → atendido.
- **Rótulo obrigatório:** "A1 válida com emenda pós-resultado". Toda citação dos números da seção 7 carrega esse rótulo.
- **Por que não é ajuste a nosso favor:** a emenda não muda a decisão pré-registrada (o v2.0 perde o status de oficial), e os resultados que ela valida são desfavoráveis ao modelo.
- **Lição para os próximos pré-registros:** paridade é sempre de código com os mesmos dados; revisões de safra do ONS têm tolerância fixada antes.

**Status após a A1:** o v2.0 deixa de ser o modelo oficial. O candidato provisório para D+1 é **"ONS calibrado (B1) + faixa conformal"** nas duas fontes, até a janela prospectiva decidir.

## 9. Família prospectiva atualizada (15/10/2026, antes de abrir a janela prospectiva)
Família por série (EOL, UFV), Holm, α = 0,05. Adversário de todas: **B1** (ONS calibrado + faixa), que passa a ser o modelo de referência.

| Hipótese | Descrição | Tarefa |
|---|---|---|
| P1 | v2.0 + `taxa_ons` como feature (M1 da H5) | nova, motivada pela A1 |
| P2 | H1 completa: folga sobre o mínimo hidráulico | F1 |
| P3 | Modelo único do SIN | M4 |
| P4 | Arquitetura sem a Ridge degenerada | M1 |

m = 4 por série. A janela prospectiva começa no dia seguinte ao congelamento de cada hipótese, que será registrado aqui com data e commit.

## 10. A3 (exploratória) e esclarecimento do critério da A2 — 15/10/2026, ANTES de rodar a A2
- **A3 concluída** ([[A3 - Troca de rótulo]]): quebra **mista**. A física domina em 2024→2025; em 2025→2026 o total fica estável e o ENE cresce às custas da CNF (substituição de 3 a 8 p.p. por semestre).
- **Esclarecimento da regra da A2** (o texto do plano dizia "composição sem quebra", o que não faz sentido para uma soma): o alvo **total** vira o alvo oficial se o seu **skill de CRPS contra a climatologia do próprio alvo** for **igual ou maior** que o do alvo só ENE, na janela 2025-01 a 2026-08, nas duas fontes avaliadas separadamente. A A3 é contexto, não critério.
- **Implementação da A2:** mesmo protocolo do v2.0 (preparação ex-ante, CQR + ACI, origem semanal, gap 1 d), num laço próprio que guarda todos os quantis para calcular o CRPS. Alvos: ENE (referência), ENE + CNF e total (ENE + CNF + REL). Rótulo: exploratório (janela de desenvolvimento).

## 11. Resultado da A2 (exploratória) — 15/10/2026
Skill de CRPS contra a climatologia: EOL ENE +0,181 × total +0,119; UFV ENE +0,137 × total −1,032. **O total não vira oficial** em nenhuma fonte; o alvo só ENE continua. O total só volta como candidato se a F2 trouxer variáveis de transmissão, com novo pré-registro. Detalhes: [[A2 - Alvo total contra só ENE]].

## 12. B2 (15/10/2026)
Desfecho (b): a restrição prevista por motivo só existe no SINtegre (login). A proxy B0 fica justificada: na EOL, o `val_programado` coincide com o PDO final (razão mediana 0,993 em 14 dias). Pendência opcional: conta no SINtegre. Detalhes: [[B2 - Previsão oficial de ENE]].
- **Adendo da B2 (15/10/2026):** o RDE do SINtegre foi verificado em dois dias; é qualitativo, sem restrição numérica de eólica e solar. A B2 fecha no desfecho (b) com verificação direta.

## 13. B3 (15/10/2026) e troca do adversário da janela prospectiva — ANTES de abrir a janela
- Mapeamento da H5: concordância de 89,6% (falha a meta de 95%); solares do norte de MG estavam no NE. Mapeamento v2 corrige; razão previsão/potencial na UFV vai a 1,05.
- Sensibilidade (exploratória): as conclusões da H5 se mantêm na UFV. Na EOL, contra o **B0 v2 escalado**, o v2.0 tem MAE 14% menor, mas **não significativo** (p = 0,13).
- **Troca registrada antes de qualquer dado prospectivo:** o adversário das hipóteses P1–P4 (seção 9) passa de B1 para **B0 v2 escalado + faixa conformal**, o baseline do ONS mais forte encontrado. Detalhes: [[B3 - Universo e mapeamento da H5]].

## 14. Pré-registro da P2 (F1: H1 completa) e protocolo da janela prospectiva — 15/10/2026
Escrito **antes** de qualquer avaliação de desempenho da feature (nem na janela de desenvolvimento).

**Feature** (`src/f1_folga_hidro.py`):
`folga_minhidro_min_frac(D) = min_p [carga_prog − MMGD_est − prev_EOL+UFV − inflex_térmica_SIN] / carga_prog − 0,296`
- Carga programada, MMGD estimada e previsão eólica + solar: idênticas à H1.
- Inflexibilidade térmica: soma de `val_inflexibilidade` das térmicas do **PDO público** de D (`programacao_diaria`). Cobertura de 744 dias desde 2024-10-01 (falta 1). Publicação: mediana ~20h20 de D−1 em 2026; 90% até 23h30 (`data_clean/eda/f1_pdo_publicacao.csv`).
- Reserva: sem o PDO de D na emissão, usa o PDO disponível mais recente, no mesmo patamar.
- **Mínimo hidráulico = 29,6% da carga** (regra do RT DGL-ONS 0189/2025). É uma constante: para o LightGBM, a informação nova da P2 é **só a inflexibilidade térmica**.
- No modelo, a folga **substitui** a feature da H1 no estágio 2. O resto do v2.0 fica idêntico.

**Descartes formais (perguntas 54 e 55):**
- Número mínimo de máquinas hidrelétricas no SE/CO: o PDO público não traz mínimo por usina hidrelétrica (a inflexibilidade hidrelétrica é zero em todas as linhas). Sem dado público.
- Proxy do CAG (reserva de regulação): nenhum dos 98 conjuntos públicos do ONS traz reserva programada (verificado na B2). Sem dado público.

**Protocolo da janela prospectiva (vale para P1–P4):**
- **Início:** 2026-10-16, o dia seguinte ao congelamento (commit deste registro). Nenhum dado posterior a 2026-10-15 foi visto por nenhuma hipótese.
- **Avaliação única** em **2027-04-15** (≥ 180 dias). Antes disso, **só** um controle de cobertura aos 90 dias (2027-01-14), sem decisão.
- **Dados:** os mesmos arquivos que a esteira teria às 23h30 de D−1. Os arquivos reescritos depois de D (republicações do ONS) são marcados e entram numa análise de sensibilidade, como na H1.
- **Critérios por série** (EOL NE e UFV NE), Holm sobre P1–P4 (m = 4):
  - **K (entra no modelo):** contra o v2.0 (M0): K1 MAE menor com p < 0,05 (Holm); K2 Winkler sem piora significativa; K3 cobertura de 90% entre 88% e 92%.
  - **V (vence o ONS):** contra o adversário **B0 v2 escalado + faixa conformal** (seção 13): MAE menor com p < 0,05 (Holm), **ou** MAE empatado com Winkler significativamente menor e cobertura entre 88% e 92%.
- **Leitura fixada antes:** se nenhuma P passar em V numa série, o produto D+1 dessa série é o sinal do ONS escalado com a nossa faixa, e o modelo próprio é descontinuado nela.
- **Integridade da P2 (15/10/2026, sem desempenho):** 732 dias com a feature (2024-10-01 a 2026-10-15); inflexibilidade térmica média de 4.756 MW; o PDO de 2025-03-26 não existe no bucket. **Correlação com a feature da H1 = 0,992.** Expectativa registrada antes da avaliação: a informação nova é pequena, e a P2 provavelmente terá pouco poder.
- **Congelamento da P2:** commit deste registro. A janela prospectiva da P2 começa em **2026-10-16**.

## 15. Arquivador diário e congelamento da P1 — 15/10/2026, antes de qualquer dado prospectivo
**Arquivador** (`src/arquivador_ons.py`, cron às 21h00, 23h35 e 08h00 na máquina da usuária): guarda, com data e hora da coleta, a previsão × programado e o PDO de D e de hoje, o balanço DESSEM de D, a restrição eólica e solar do mês, o EAR do ano e a carga (programada de D, verificada de ontem e hoje). Só grava cópia nova quando o sha256 muda; o manifesto (`arquivo_ons/manifesto.csv`) registra toda checagem. **Limitação:** só roda com a máquina ligada; coletas perdidas ficam registradas como lacuna.

**P1 congelada** (`src/p1_taxa_ons.py`): v2.0 idêntico + `taxa_ons_v2` como feature extra do estágio 2.
- `taxa_ons_v2(D) = Σ max(previsão − programado, 0) / Σ previsão` nas usinas mapeadas no NE, por fonte, com o **mapeamento v2** versionado em `congelados/h5_mapa_usinas_pdp_v2.parquet` (sha256 `9a0f679585533ba7adaf741e40e4a4de41bf9a8c2e5ce5207d507613f1113185`).
- Usinas novas, sem mapeamento, são ignoradas; a cobertura de energia mapeada é reportada na avaliação.
- Dia sem as 48 meias horas: NaN.
- Avaliação pelo protocolo da seção 14 (janela 2026-10-16 → 2027-04-15; K contra o v2.0 e V contra o ONS escalado; Holm, m = 4).
- Expectativa registrada antes: na H5, esta combinação (com o mapeamento antigo) não melhorou o MAE da eólica e melhorou a solar em 12% contra o v2.0, mas não venceu o ONS.

## 16. Congelamento de P3, P4 e do script de avaliação — 15/10/2026, antes de qualquer dado prospectivo
Especificações confirmadas pela usuária em 15/10/2026:
- **P3 = modelo agrupado:** um só modelo com EOL NE e UFV NE empilhadas (+ indicador de fonte), mesmas features do v2.0 (união dos blocos de clima; o que não se aplica fica NaN). CQR e ACI **separados por fonte**.
- **P4 = estágio linear físico:** o estágio 1 (Ridge degenerada) é trocado por MQ ponderado numa única variável física, a feature da H1; sem a feature, vale a média ponderada do treino. LightGBM nos resíduos.
- **Adversário (ADV):** ONS escalado diariamente (Σy/Σtaxa_ons_v2 até D−2, mín. 30 dias) + faixa conformal dos resíduos dos últimos 120 dias, com ACI diário.

**Pré-registro em código:** `src/prospectiva.py` define M0, P1–P4, ADV e a avaliação K/V com Holm. Ele **se recusa** a rodar o controle antes de 2027-01-14 e a avaliação antes de 2027-04-15. Teste de integridade feito hoje (só formas, sem métricas): P3 e P4 produzem quantis finitos e monótonos.

sha256 no congelamento:
```
2cfca2ce7b0bd229895d258ee7fb976b71c96b03f4af2800bd01148d1c3c5445 prospectiva.py
c0ceee07b699e08368f15a8608d99c40e5dadcaaded08540c0190011393216d4 f1_folga_hidro.py
5333f5db012b79e99ef5ac4236c96b887257537453c1bcd8683e473fb01d1d6a p1_taxa_ons.py
6d2d8e837846f95b1385ec2f056295f99f0cd93fe40373014c5b92f9e8a67acb arquivador_ons.py
```

**Roteiro da avaliação (2027-04-15), nesta ordem:**
1. Estado novo (`PCD2_RAW`/`PCD2_CLEAN` em `prospectiva_2027-04/`), com cópia de `data_raw/`, ETL completa (`etl_ons`, `etl_complementar`) e `f1_folga_hidro.py --baixar`.
2. `prospectiva.py --safra`: troca a previsão × programado e o PDO de cada D pela versão arquivada até 23h30 de D−1.
3. `tratamento` → `tratamento_macro` → `alvo_features` → feature da H1 → `f1_folga_hidro.py` → `p1_taxa_ons.py` (com o mapa de `congelados/`).
4. `prospectiva.py --avaliar` → `data_clean/eda/prospectiva_veredito.csv`.
5. Sensibilidade: repetir sem os dias marcados como "sem safra da véspera" em `prospectiva_safra.csv`.

**Família completa congelada:** P1, P2, P3 e P4. A janela prospectiva de todas começa em **2026-10-16**.

## 17. F2 (exploratória) — 15/10/2026
Regra de leitura fixada antes de rodar. Resultado: **alívio real da rede** em 2025→2026 (teto de exportação do NE +16% nos mesmos meses; horas só-ENE com exportação no teto ≤ 0,6% em todos os anos). O C1 não se sustenta para esse período. Variáveis de transmissão: descarte formal para o alvo ENE. Detalhes: [[F2 - Exportação do NE e a troca de motivo]].

## 18. N2 (exploratória) — 15/10/2026
O ENE custa R$ 12–24 milhões por ano a uma carteira de 500 MW no NE (71–87% da energia cortada com o PLD no piso). Numa decisão de manutenção oportunista com aviso de um dia, o valor máximo da informação é de ~R$ 0,1 milhão por ano, e o v2.0, o ONS escalado e o calendário ficam praticamente empatados. C10 confirmado para D+1. Detalhes: [[N2 - Valor em reais]].

## 19. H6.1 e H6.2 — 15/10/2026
- H6.1: a nota da H5 foi corrigida (dizia que o ONS não publica nada além de D+1).
- H6.2: o RT DGL-ONS 0189/2025 projetou, para 2026, cortes energéticos de 468 MWmed (eólica) e 377 MWmed (solar) no SIN; o realizado de jan–set/2026 foi de 1.824 e 1.265 MWmed (3,9× e 3,4×). **Há espaço para a H6.**
- **Previsão registrada antes de qualquer dado de 2027:** o realizado de 2027 ficará acima da projeção mensal do PEN 2026 na maioria dos meses.
- Detalhes: [[H6 - Baselines de longo prazo do ONS]].

## 20. H6.3 em desenvolvimento — 16/10/2026 (não congelada)
Balanço horário calibrado do SIN. Retroteste 2025 → 2026 (jan–set), sem informação de 2026 além da estrutural: erro anual de −1%, MAPE mensal de 37%, 6 de 9 meses na faixa de 90% (RT 0189 do ONS: −72%). Projeção preliminar de 2027: 4.643 MWmed de média (v4), contra 1.447 do PEN 2026. Iterações v0–v4 registradas na nota (uma corrigiu um vazamento). Em 16/10, a premissa de solar do PEN foi corrigida de ~21 para 22,6–23,5 GW (curva digitalizada) e a capacidade passou a seguir o crescimento relativo do PEN mês a mês; o atraso de registro da MMGD na ANEEL também foi corrigido. A sensibilidade de capacidade (4.129–4.784) não muda a conclusão. Congelamento previsto para dez/2026. Detalhes: [[H6.3 - Balanço horário calibrado (desenvolvimento)]].

## 21. H6.3: retroteste com carga projetada — 22/10/2026 (desenvolvimento, não congelada)
O retroteste de 2026 usava o crescimento **realizado** da carga de 2026 (+3,4% em jan–set), um pequeno vazamento. Passa a usar o crescimento **projetado** pelo PLAN 2026-2030 (dez/2025): +4,6% em 2026. Resultado: erro anual de −2% (era −0%), MAPE mensal de 35% (era 37%), 6 de 9 meses na faixa (igual). O RT 0189 do ONS, no mesmo alvo (energético + confiabilidade), errou −75%. Detalhes: [[H6.3 - Balanço horário calibrado (desenvolvimento)]].
- **Adendo (22/10/2026):** retroteste em modo "previsão completa" (premissas de capacidade do PAR/PEL 2025 e MMGD extrapolada, disponíveis no fim de 2025): +1%, MAPE 37%, 5 de 9. A persistência (mesmo mês de 2025) tem MAPE de 23%: no mês a mês ela vence o balanço; na média anual erra −20%. Exploratório, antes do congelamento.
