---
tags: [plano-pos-auditoria, negocio, pld, valor-da-informacao, exploratorio]
data: 2026-10-15
scripts: [src/n2_valor.py]
tarefa: N2 (resolve C10 e as perguntas 2, 3, 25 e 68; dá a primeira resposta à 13)
---
# N2: quanto vale, em reais, prever o ENE na véspera?

> Desenho fixado no cabeçalho do script antes de rodar. Exploratório. PLD horário do submercado NE (CCEE, dados abertos), carteira hipotética de 500 MW com a mesma taxa de ENE do NE (rateio proporcional).

## Resposta curta
**O dinheiro em jogo é grande; o valor de prever o ENE um dia antes é pequeno.**
- O ENE custa a uma carteira eólica de 500 MW no NE cerca de **R$ 24 milhões em 2025**, sem compensação (Lei 15.269/2025).
- O PLD horário é definido na véspera e a energia não entregue é liquidada a esse preço. **A previsão não reduz esse custo.**
- Numa decisão operacional concreta (manutenção oportunista com um dia de aviso), a melhor previsão possível vale **~R$ 0,1 milhão por ano** para 500 MW. O v2.0 vale o mesmo que olhar o calendário ou o sinal do ONS.

## 1. Dinheiro em jogo (500 MW, NE)
| Fonte | Ano | Energia cortada por ENE | % do potencial | Custo ao PLD horário | PLD médio nas horas de corte | PLD médio diurno | Corte com PLD no piso |
|---|---|---|---|---|---|---|---|
| Eólica | 2025 | 210,8 GWh | 9,9% | **R$ 23,7 mi** | R$ 112/MWh | R$ 145/MWh | 71% |
| Eólica | 2026 (jan–ago) | 153,3 GWh | 12,2% | **R$ 12,5 mi** | R$ 82/MWh | R$ 147/MWh | 81% |
| Solar | 2025 | 186,3 GWh | 15,5% | **R$ 16,8 mi** | R$ 90/MWh | R$ 145/MWh | 82% |
| Solar | 2026 (jan–ago) | 157,2 GWh | 20,1% | **R$ 11,3 mi** | R$ 72/MWh | R$ 147/MWh | 87% |

- **O achado C10 se confirma em parte:** de 71% a 87% da energia cortada por ENE ocorre com o PLD no **piso** (R$ 58,60 em 2025; R$ 57,31 em 2026). O preço médio nas horas de corte fica 23% a 51% abaixo do preço médio diurno.
- **Mas o custo não é pequeno:** mesmo com preço baixo, o volume é alto. São R$ 12–24 milhões por ano para 500 MW, sem compensação.

## 2. Valor de uma decisão: manutenção oportunista (2 dias por mês, 10% da carteira, aviso de 1 dia)
Ganho anual sobre escolher os dias por sorteio, para 500 MW:

| Sinal usado na véspera | Eólica NE | Solar NE |
|---|---|---|
| Oráculo (taxa real; limite superior) | R$ 101 mil | R$ 128 mil |
| **v2.0** | R$ 59 mil | R$ 115 mil |
| ONS escalado (adversário) | R$ 57 mil | R$ 92 mil |
| Calendário (domingos e feriados, sem previsão) | R$ 59 mil | **R$ 139 mil** |

- **Na eólica,** v2.0, ONS e calendário capturam ~58% do valor máximo, e a diferença entre eles é de **R$ 2,5 mil por ano**.
- **Na solar,** o calendário vence todos, inclusive a política com informação perfeita. A regra de limiar online não é ótima, e o efeito domingo da solar (39% contra 8%) já carrega quase todo o sinal.
- **Ordem de grandeza:** o valor máximo da informação de D+1 nesta decisão é de ~0,5% do custo anual do ENE.

## Leitura para o projeto
1. **C10 (valor econômico questionável): confirmado** para o horizonte D+1. O produto não reduz o custo de liquidação, e a decisão operacional testada tem valor pequeno e já capturado pelo calendário.
2. **Pergunta 13 (erro aceitável):** nesta decisão, nem a previsão perfeita passa de ~R$ 0,1 milhão por ano para 500 MW. Não há MAE que torne o D+1 economicamente relevante aqui.
3. **Onde o valor pode estar** (não testado): decisões com antecedência maior, como contratos, PPAs, planejamento de manutenção mensal e avaliação de projetos novos. Isso reforça o **H6 (horizonte longo)** e o valor do produto como **estimativa de risco** (faixa), não como previsão pontual de amanhã.

## Premissas e limites
- **O PLD horário é calculado na véspera (DESSEM) e liquida a energia não entregue.** É a premissa central; não foi verificada nesta tarefa contra o regulamento da CCEE.
- A carteira hipotética assume a mesma taxa de corte do NE em cada meia hora (rateio proporcional da NT 0022).
- A política de manutenção é estilizada. Contratos bilaterais, baterias e a negociação de PPAs não foram modelados.
- O período inclui set–out/2026 (hold-out da A1), já usado uma vez.

## Reprodução
```bash
.venv/bin/python src/n2_valor.py   # requer o estado holdout_2026-10/ e o PLD horário em raw/macro/pld_horario/
```
Saídas: `data_clean/eda/n2_dinheiro_em_jogo.csv`, `data_clean/eda/n2_valor_decisao.csv`.
