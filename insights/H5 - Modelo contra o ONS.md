---
tags: [hipotese, pre-registro, baseline-externo, ons, val_programado, walk-forward, resultado-misto]
data: 2026-10-14
scripts: [src/h5_publicacao_programado.py, src/h5_mapa_usinas_pdp.py, src/h5_baseline_ons.py, src/h5_ons_vs_modelo.py]
---
# H5: o modelo agrega valor sobre o corte que o ONS já programa na véspera?

> Anterior: [[H4 - Decaimento temporal]]. Modelo avaliado: **v2.0 = H0 + H1** ([[Relatório consolidado - Modelo v2]]).

## Por que esta hipótese existe
Pergunta da usuária em 08/10: *"qual a importância de prever D+1, se o ONS já relata isso?"*. O arquivo `programacao_x_previsao` de D traz a previsão (`val_previsao`, já usada na H1) e o programado (`val_programado`). A diferença entre os dois é o corte que o DESSEM já decidiu na véspera. Todo o ciclo H1–H4 tinha comparado o modelo **só com versões dele mesmo**, nunca com essa informação pública. Isso era uma lacuna de validação.

O `val_programado` tinha sido **proibido** na H1 como "vazamento pela decisão do operador". Ele só seria vazamento se não estivesse disponível na emissão (23h30 de D−1), e isso nunca tinha sido medido.

## Passo 1: quando o arquivo de D é publicado (`h5_publicacao_programado.py`)
Foi usado o `LastModified` dos 742 arquivos no S3 do ONS, de out/2024 a out/2026. O bucket **não tem versionamento** (`VersionId = null`), então só a última gravação é visível. A tabela usa os 642 arquivos nunca reescritos depois de D:

| Ano | Mediana | Até 22h de D−1 | Até 23h30 de D−1 | Depois da 0h de D |
|---|---|---|---|---|
| 2024 (out–dez) | ~22h | 49% | 81% | 16% |
| 2025 | ~20h40 | 77% | 92% | 6% |
| 2026 | ~20h20 | 85% | **96%** | 1% |

- O atraso vem caindo. Nos últimos 30 dias, a mediana ficou em ~19h50 e todos os arquivos saíram antes da 0h.
- **Conclusão:** `val_programado` é **informação ex-ante legítima**. Nos ~4% de dias atrasados, cai no modo degradado (NaN), como já acontece com a feature da H1, que vem do mesmo arquivo.
- **Republicações:** 100 arquivos foram reescritos mais de 24 h depois de D, quase todos em **lotes de reprocessamento** (64 em 13/02/2025, 17 em 19/11/2024, 10 em 25/10/2024). Não parecem correções do dia a dia. Nenhum mudou desde a coleta de 30/09.
- **Não observável:** revisão durante a noite (entre a 1ª publicação e a 0h). Medir isso exige um coletor horário daqui para frente.

## Preparação
- **Mapa usina PDP → fonte/subsistema** (`h5_mapa_usinas_pdp.py`): o arquivo não traz fonte nem subsistema, e os nomes do PDP não batem com os da restrição. Cada código foi associado à unidade do dataset de restrição com maior correlação entre previsão e referência, em 6 meses de amostra. 340 códigos foram mapeados. Ficou sem mapeamento 0,08% da energia, e não houve nenhuma incoerência de perfil noturno (UFV ≈ 0 à noite).
- **Sinal do ONS** (`h5_baseline_ons.py`): `taxa_ons(D) = Σ max(previsão − programado, 0) / Σ previsão`, no NE, por fonte. É 100% ex-ante.
- **Limitação:** na UFV, a previsão do ONS é ~1,5× o potencial do nosso alvo, porque o PDP cobre mais usinas solares do que o dataset de restrição. Na EOL, a razão é ~0,9. Como o sinal é uma **taxa**, a diferença de universo pesa pouco.

## Pré-registro (confirmado pela usuária em 14/10, antes de qualquer comparação)
- **B0, ONS bruto:** q50 = taxa_ons. Só descritivo, porque inclui REL/CNF e cobre ~metade do corte.
- **B1, ONS calibrado (adversário):** isotônica por quantil sobre taxa_ons, com dados até D−2 desde 2024-10 e CQR + ACI idênticos ao v2.0.
- **M0:** v2.0. **M1:** v2.0 + taxa_ons como feature do estágio 2.
- **Critério V ("agrega valor sobre o ONS", X contra B1):** MAE menor com p < 0,05, **ou** MAE empatado com Winkler significativamente menor e cobertura entre 88% e 92%.
- **Critério K (M1 contra M0):** K1–K3 da H1.
- **Leitura fixada antes:** se nem M0 nem M1 passarem V, o ONS basta em D+1 e o valor migra para horizontes longos (H6).
- **Nota de implementação:** a 1ª execução usou LightGBM quantílico monotônico e falhou antes de produzir qualquer resultado, porque o LightGBM não aceita `monotone_constraints` com objetivo quantil. A versão final usa τ-quantis ponderados em faixas + PAVA, que é a mesma especificação.

## Resultado (janela 2025-01 a 2026-08)
MAE da mediana, ponderado pela energia potencial:

| | M0 (v2.0) | M1 (v2.0 + ONS) | B1 (ONS calibrado) | B0 (ONS bruto) |
|---|---|---|---|---|
| **EOL NE** (597 dias) | **0,0589** | **0,0585** | 0,0726 | 0,0713 |
| **UFV NE** (520 dias) | 0,1096 | 0,0970 | 0,0926 | **0,0820** |

| Teste | EOL | UFV |
|---|---|---|
| **V: M0 contra B1** | ✅ MAE −19%, p < 0,001 | ❌ MAE **+18%** (pior), p = 0,03; Winkler pior (p = 0,03) |
| **V: M1 contra B1** | ✅ MAE −19%, p < 0,001; Winkler −10% (p = 0,03) | ❌ MAE +5%, p = 0,55; Winkler +7%, n.s. |
| **K: M1 contra M0** | ❌ MAE igual (p = 0,60); Winkler **−3,7%** (p = 0,004) | ✅ MAE −12% (p < 0,001); Winkler −7% (p < 0,001) |
| M0 contra B0 (descritivo) | MAE −17%, p = 0,03 | MAE **+34%** (pior), p < 0,001 |
| AUC dia com corte: M0 / B1 / B0 | **0,80** / 0,67 / 0,69 | 0,76 / 0,76 / 0,76 |
| Cobertura 90%: M0 / M1 / B1 | 91,5% / 91,5% / 92,3% | 89,4% / 89,2% / 90,8% |

**Sensibilidade sem os 100 dias reescritos:** as conclusões de V e K se mantêm. Na EOL, M0 contra B0 cai para p = 0,09 (marginal). Na UFV, B0 continua o melhor.

## Leitura
- **EOL: o modelo tem valor próprio em D+1.** Ele erra ~19% menos que o ONS calibrado e ~17% menos que o bruto, com ganho em 2025 e em 2026, e discrimina muito melhor os dias de corte (AUC 0,80 contra 0,69). Isso é coerente com o achado da H1: a diferença previsão − programado explica só ~metade do ENE eólico; o resto é decidido em tempo real, onde o modelo enxerga o recurso e o balanço do SIN.
- **UFV: o ONS já entrega a informação.** O v2.0 é pior que o sinal do ONS, e mesmo com o sinal como feature (M1) não o supera. Provavelmente o corte solar é mais "programável": diurno, com padrão regular e decidido no DESSEM.
- **Surpresa (post hoc):** o **ONS calibrado ficou pior que o bruto**. Na UFV a diferença é significativa (p < 0,001); na EOL, empate. A calibração com janela expansível desde out/2024 carrega a relação de um regime anterior e piora o sinal, que já está na escala certa. Na prática, **a régua exigente era o B0**. Isso não muda as conclusões: o v2.0 também vence o B0 na EOL, e o B0 vence todos os braços na UFV.
- **M1 na EOL:** o sinal do ONS não melhora a mediana, mas estreita a faixa com significância. Não entra pelo pré-registro (K1 falhou).

## Decisão
- **EOL:** o v2.0 continua sendo o modelo D+1, com valor demonstrado sobre o ONS. `taxa_ons` **não entra** (K falhou).
- **UFV:** pelo critério pré-registrado, **o modelo não se justifica em D+1**. O produto honesto para a solar é o **sinal do ONS**; a faixa de incerteza do M1 é a única contribuição possível, e mesmo ela empata com o B1.
- **Próximo:** a pergunta da usuária sobre horizontes mais longos (**H6**, de D+2 a D+7 ou mensal) passa a ser prioridade, principalmente para a UFV. ~~já que o ONS não publica nada além de D+1~~ **Correção (15/10/2026, H6.1):** a afirmação estava errada. O ONS publica projeções de longo prazo (PEN 2026, com curtailment mensal de 2027 a 2030; RT DGL-ONS 0189/2025, com 2026 a 2029) e avisos de acionamento do Plano de Gestão de Excedentes. A H6 tem de vencer esses baselines; ver [[H6 - Baselines de longo prazo do ONS]].
- **A corrigir na documentação:** os relatórios do v2.0 chamam `val_programado` de "vazamento". Isso estava errado; o correto é "não usado por decisão de desenho". O dado é ex-ante em ~96% dos dias.

## Reprodução
```bash
.venv/bin/python src/h5_publicacao_programado.py   # passo 1 (~1 min, S3 do ONS)
.venv/bin/python src/h5_mapa_usinas_pdp.py         # mapa PDP → fonte/subsistema
.venv/bin/python src/h5_baseline_ons.py            # taxa_ons por fonte, NE
.venv/bin/python src/h5_ons_vs_modelo.py           # B1, M1 e veredito (~3 min)
```
Saídas: `data_clean/eda/h5_publicacao_*.csv`, `data_clean/eda/h5_veredito.csv`, `data_clean/eda/h5_sensibilidade_reescritos.csv`, `data_clean/eda/prob_wf_aci_H5_*`, `data_clean/modelagem/h5_*.parquet`.
