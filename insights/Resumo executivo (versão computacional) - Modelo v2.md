---
title: "Previsão do curtailment ENE: resumo executivo (modelo v2.0)"
date: 2026-10-01
lang: pt-BR
---

# Resumo executivo: modelo v2.0

**Objetivo:** prever na noite de D−1 a fração da energia eólica e solar do Nordeste que será cortada por sobreoferta (ENE) em D, com uma faixa de incerteza de 90%. O ENE é um fenômeno do **sistema inteiro** e de **limiar**, cuja frequência mudou bruscamente: de 13% para 70% dos dias na eólica, entre o período antes de 2025 e 2025–2026.

## Arquitetura final

- **Alvo:** taxa diária de corte (corte ÷ energia disponível), com peso pela energia em jogo. A taxa evita o viés de capacidade instalada.
- **Modelo:** 7 LightGBM quantílicos (5% a 95%) sobre um nível de referência linear, que vira a média recente porque extrapolar a capacidade em linha reta erra mais.
- **Incerteza:** calibração conformal (CQR) ajustada semanalmente (ACI).
- **Validação:** walk-forward com treino até D−2, retreino semanal e comparação pareada com teste de Diebold-Mariano.
- **Produção:** a mesma base de código do backtest, com paridade de 28 em 28 dias. Roda das 20h às 23h30 e tem regras explícitas para dado ausente.

## Resultados (jan/2025–ago/2026, comparação pareada)

| Série | Modelo | Erro da mediana | Winkler 90% | Cobertura 90% |
|---|---|---|---|---|
| Eólica NE | anterior | 0,0713 | 0,2693 | 90,3% |
| Eólica NE | **v2.0** | **0,0590** (−17,3%) | **0,2484** (−7,8%) | **91,0%** |
| Solar NE | anterior | 0,1207 | 0,5512 | 88,9% |
| Solar NE | **v2.0** | **0,1093** (−9,5%) | **0,5080** (−7,8%) | **89,1%** |

Ganhos significativos (p < 0,001), mantidos após a correção para 8 testes múltiplos.

## Principais decisões

| Decisão | O quê | Por quê |
|---|---|---|
| ✅ Entrou | **carga residual do SIN** (H1): carga programada − telhados − previsão eólica/solar do ONS, no momento mais apertado do dia | sinal nacional para um problema nacional; cai às 11h, a hora do corte; auditado contra vazamento |
| ✅ Regra | só dados **ex-ante**: medições de D−2 e programação publicada em D−1 | os dados de D−1 só saem em D; o clima do próprio dia inflava o desempenho em ~20% |
| ❌ Removido | `fc_potencial`, `carga_liq_pot` | continham o alvo |
| ❌ Removido | `val_programado` do ONS | já desconta o corte decidido pelo operador |
| ❌ Rejeitado | previsão do tempo ECMWF (H2) | prevê bem o clima, mas não melhora o corte depois do balanço nacional |
| ❌ Rejeitado | modelo em duas etapas (H3) | a distribuição do alvo mudou do treino para o teste; o classificador gerou 20–24% de falsos zeros |
| ❌ Rejeitado | esquecimento dos dados antigos (H4) | o nível do corte oscila; pesar o recente persegue o pico e piorou a eólica em 8% |
| ⏹️ Parado | novos testes de arquitetura | o erro restante é o nível do regime; seguir testando variantes seria p-hacking |

**Próximo foco:** hospedar a esteira (GitHub Actions + *bucket*) e buscar dados estruturais novos (transmissão, procedimentos do ONS) que expliquem o nível do regime.
