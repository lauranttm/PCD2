---
tags: [fase3, tratamento]
data: 2026-09-22
script: src/tratamento.py
---
# Fase 3: Tratamento e estruturação

```bash
.venv/bin/python src/tratamento.py     # ~1,5 min; log em data_raw/_logs/tratamento_*.log
```
Saídas: `data_clean/`, 16 Parquets (zstd), 212 MB. Variáveis descritas em [[Dicionário de Dados]].

## Asserções embutidas no pipeline (todas passaram)
| Verificação | Resultado |
|---|---|
| Unicidade `(fonte, id_ons, din_instante)` depois do dedup exato | ✅ (1.440 cópias removidas) |
| Razão preenchida ⇔ limitação | ✅ |
| Proxy de GNRa × oficial | ✅ erro máx. 2,3e-13 MW (n = 3,43 mi) |
| GNRa > 0 fora de restrição | ✅ nenhum caso |
| Conservação de massa (base → diário → mensal) | ✅ 81,898596 TWh nos três níveis |
| Capacidade do cadastro coberta pelo universo da restrição | ✅ 100% dos MW |
| Identidade do balanço | ✅ resíduo mediano de 0,00 MW |
| Coerência interna do EAR | ✅ |

## Decisões metodológicas
1. **Alvo = GNRa com `cod_razaorestricao == "ENE"`.** As razões CNF, REL e SEM_RAZAO ficam em **colunas separadas**, não descartadas. Elas são necessárias para o teste contra o benchmark da Volt, que soma todas as razões, e para controle.
2. **Agregação por energia (MWh)**, não por média de potência, somada às métricas intradiárias (pico, horas com ENE, centróide horário) e a uma **tabela de perfil intradiário**. Assim a forma do dia da FV não se perde.
3. **Taxa de curtailment** sobre o potencial `ger + GNRa` em vez de `val_geracaoreferencia`, que é inconsistente fora de restrição.
4. **Denominador de capacidade `cap_regra_ons_mw`**, construído para replicar a regra do ONS para o numerador. Ele elimina a correlação espúria entre o FC e a fração em teste, que era de +0,26 na UFV NE. Ver [[Dicionário de Dados#5. `capacidade_diaria` / `capacidade_mensal` série cumulativa]].
5. **NaN ≠ 0:** a ausência de base ou de usinas é NaN, e a falta de restrição é 0.

## Achados
- **Volume** (out/21–ago/26, todas as razões): EOL 55,81 TWh, UFV 22,26 TWh, total **78,07 TWh**. Só ENE: EOL 26,91 TWh, UFV 15,03 TWh.
- **O curtailment eólico também é diurno:** o centróide horário médio do ENE é 11,2 h para a EOL e 11,3 h para a UFV. Em princípio, a restrição energética da eólica é causada pela sobreoferta **solar** do meio-dia, e não por excesso de vento. É uma hipótese central a testar na Fase 4, com a carga líquida horária.
- **Perfil UFV NE em ago/2026:** entre 9h30 e 12h30, 38–43% do potencial é cortado (≈ 3,4–3,9 GW de 9,1 GW).
- **Taxa diária máxima de ENE:** 75% na UFV NE, 80% na UFV SE e 41% na EOL NE.
- A capacidade vai de 18,8 → 33,8 GW na EOL e de 3,95 → 22,4 GW na UFV (out/21 → set/26, operação comercial, universo ONS Tipo I/II).
