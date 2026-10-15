---
tags: [plano-pos-auditoria, transmissao, exportacao, rotulo, exploratorio]
data: 2026-10-15
scripts: [src/f2_exportacao.py]
tarefa: F2 (resolve as perguntas 56, 57, 61 e 75 e fecha a dúvida da A3 sobre o C1)
---
# F2: a queda da confiabilidade em 2026 foi alívio real da rede ou troca de rótulo?

> Contexto: [[A3 - Troca de rótulo]] mostrou que, de 2025 para 2026, o corte total ficou estável enquanto o ENE subiu e a confiabilidade caiu. Esta nota testa qual das duas explicações vale. Regra de leitura fixada antes de rodar (docstring do script).

## Resposta: **alívio real da rede**, não troca de rótulo
Exportação líquida do NE nas horas de corte (10h–15h), **mesmos meses** de cada ano (jul a 13/out):

| Ano | Teto de exportação (p99) | p90 | Corte ENE | Corte por confiabilidade + indisponibilidade | Horas só-ENE com exportação no teto | Horas só-confiabilidade com exportação no teto |
|---|---|---|---|---|---|---|
| 2023 | 12,6 GW | 9,9 GW | 0,4 TWh | 1,1 TWh | 0% | 7,6% |
| 2024 | 11,3 GW | 11,1 GW | 1,8 TWh | 4,3 TWh | 0% | 26,3% |
| 2025 | 12,0 GW | 10,0 GW | 10,7 TWh | 2,9 TWh | 0,6% | 5,7% |
| 2026 | **13,9 GW** | **11,7 GW** | 13,2 TWh | **0,7 TWh** | 0,3% | 25,0% |

- **De 2025 para 2026, o teto de exportação subiu ~16%** (12,0 → 13,9 GW; o p90 subiu 17%). Ao mesmo tempo, o corte por confiabilidade caiu 74% e o ENE subiu 22%.
- **Nas horas de corte só por ENE, a exportação quase nunca está no teto** (0–0,6% em todos os anos). Nessas horas, a rede não é o gargalo: falta carga no sistema inteiro. O rótulo ENE corresponde à física.
- **A leitura física da substituição:** com mais capacidade de exportação, a energia que antes era cortada no NE por limite de rede passa a chegar ao resto do SIN. Isso aumenta a sobreoferta sistêmica, que é cortada como ENE. A troca de motivo é a consequência esperada de um alívio de transmissão, não um artefato de classificação.
- **2024 era a era da rede:** 26% das horas só-confiabilidade tinham a exportação no teto, depois dos limites reduzidos no apagão de agosto/2023.

**Ressalvas:**
- O p99 da exportação observada é uma *proxy* do limite. A exportação só chega ao limite quando há necessidade, mas a saturação de 25% nas horas de confiabilidade em 2026 mostra que o teto novo é usado de fato.
- A data exata das ampliações de limite pelo ONS não foi confirmada em fonte oficial nesta tarefa. Há notícia de ampliação do limite NE → SE/CO com novas linhas, sem data verificada.

## Consequências
1. **O C1 (troca de rótulo) não se sustenta para 2025→2026.** A substituição ENE ↔ confiabilidade é física. O alvo só ENE continua válido sem correção de regime por rótulo. A M3 (dummy de regime) perde parte da motivação.
2. **Descarte formal das variáveis de transmissão para o alvo ENE (perguntas 56, 57 e 61):** nas horas de ENE a exportação não está saturada (≤ 0,6%), então limites de exportação, fluxos FNESE, sensibilidades do SACI e elos do Xingu não explicam o ENE além do balanço do sistema. Elas só seriam úteis para um alvo de corte total (A2), que não foi adotado.
3. **Pergunta 75 (SGI explica 0% do ENE):** é física, não efeito de classificação. As horas de ENE não têm a rede como restrição ativa.
4. **Para o produto:** mais capacidade de exportação no NE **aumenta** o ENE sistêmico. Novas linhas de transmissão não reduzem esse corte; só o deslocam de motivo. Isso é relevante para o horizonte longo (H6).

## Reprodução
```bash
.venv/bin/python src/f2_exportacao.py   # semestres; a comparação jul–13/out está no registro desta nota
```
Saída: `data_clean/eda/f2_exportacao_semestres.csv`.
