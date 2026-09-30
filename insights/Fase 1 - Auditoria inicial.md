---
tags: [fase1, auditoria, qualidade]
data: 2026-09-22
---
# Fase 1: Auditoria inicial

## Estado encontrado
`data_raw/` tinha apenas a restrição **fotovoltaica** (`RESTRICAO_COFF_FOTOVOLTAICA_2024_04` a `2026_09`, 30 arquivos, 2.938.320 linhas). Os arquivos são idênticos, byte a byte, à versão do bucket ONS em 22/09/2026.

## Verificações feitas (FV)
| Teste | Resultado |
|---|---|
| Grade semi-horária completa | ✅ todos os slots presentes. Set/2026 vai até 21/09 23:30. |
| Registros fora do mês do arquivo | ✅ 0 |
| Duplicatas (linha e chave `id_ons`+`din_instante`) | ✅ 0 |
| Razão preenchida ⇔ `val_geracaolimitada` preenchida | ✅ 100%, depois de normalizar `''` para nulo |
| GNRa oficial × proxy `max(ref − ger, 0)` | ✅ erro 0 em 601.176 linhas |
| Subsistemas | apenas NE e SE/CO |
| Curtailment ENE, abr/24–set/26 | 16,19 TWh. Origem 100% `SIS`, concentrado das 7h às 16h. |

## Problemas identificados
1. **Quebra de schema, mai–dez/2024:** só 15 colunas, sem GNRa nem `num_minutos_*`. Ver [[Quebras metodológicas ONS#Q-02]].
2. **Nulo com duas codificações:** `''` em mai–dez/2024 e `<NA>` no resto.
3. **Caixa inconsistente:** "NORDESTE" e "Nordeste" convivem. 65 `id_ons` têm mais de um `nom_usina`. **A chave é sempre o `id_ons`.**
4. Casos menores: 42 linhas com GNRa preenchido e razão nula; 16 valores negativos de `val_geracao`; `val_disponibilidade` máxima de 7.779 MW (outlier ainda não investigado); 39 pares (mês, usina) incompletos.

## Q1
A FV **não existe** na fonte antes de abr/2024 (HTTP 404 e ausência no CKAN). → Decisão D1 em [[00 - Índice]].
