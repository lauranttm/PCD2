---
tags: [plano-pos-auditoria, alvo, crps, exploratorio]
data: 2026-10-15
scripts: [src/a2_alvo_total.py]
tarefa: A2 (resolve C1 e a pergunta 51 da auditoria)
---
# A2: alvo "corte total" contra alvo "só ENE"

> Regra escrita antes de rodar ([[Registro de testes]], seção 10): o total vira o alvo oficial se o seu skill de CRPS contra a climatologia for ≥ ao do alvo só ENE, em cada fonte. Exploratório (janela de desenvolvimento 2025-01 a 2026-08). Contexto: [[A3 - Troca de rótulo]].

## Resultado: o alvo só ENE continua oficial nas duas fontes
| Fonte | Alvo | Média do alvo | Skill CRPS vs climatologia | Skill MAE | Cobertura 90% |
|---|---|---|---|---|---|
| EOL | **ENE** | 0,108 | **+0,181** | +0,304 | 91,0% |
| EOL | ENE + CNF | 0,175 | +0,056 | +0,237 | 90,3% |
| EOL | Total | 0,201 | +0,119 | +0,245 | 92,9% |
| UFV | **ENE** | 0,192 | **+0,137** | +0,283 | 89,1% |
| UFV | ENE + CNF | 0,243 | −1,044 | −0,427 | 87,4% |
| UFV | Total | 0,259 | −1,032 | −0,472 | 87,4% |

- **Checagem do laço:** o braço só ENE reproduz exatamente o v2.0 oficial (`prob_wf_aci_H1_*`, diferença máxima 0).
- **UFV com alvo total é pior que a climatologia**, por viés: em 2025 S1 a mediana prevista é 0,48 para um total realizado de 0,19. O treino da UFV começa em abr/2024 e inclui o pico de confiabilidade de 2024 S2 (CNF de 10% do potencial). O modelo não tem variável de transmissão para saber quando esse pico acaba, e extrapola.

## Leitura
1. **Com as variáveis atuais, o alvo total é menos previsível que o ENE.** A parte de confiabilidade (CNF) depende de limites de fluxo e de eventos de rede que o modelo não enxerga.
2. **A comparação é justa só para o modelo atual.** As features foram escolhidas para o ENE (balanço do SIN). Um alvo total exige as variáveis de transmissão da **F2**. Pelo critério, o total não vira oficial agora; ele volta a ser candidato **somente** se a F2 trouxer variáveis de transmissão, com novo pré-registro.
3. **O C1 continua parcialmente aberto.** O alvo só ENE carrega a substituição de motivo de 2025→2026 (A3). Mitigações no plano: dummy de regime (M3) e a separação física × rótulo pelos limites de exportação (F2).
4. **Nota de negócio:** pela Lei 15.269/2025, CNF e REL podem ser compensados e o ENE não. Para quem gera, o ENE é justamente a parte do corte sem compensação. Isso reforça manter o ENE como alvo de produto.

## Reprodução
```bash
.venv/bin/python src/a2_alvo_total.py   # ~3 min
```
Saídas: `data_clean/eda/a2_veredito.csv`, `data_clean/eda/a2_wf_{ENE,ENE+CNF,TOTAL}_{EOL,UFV}.parquet`.
