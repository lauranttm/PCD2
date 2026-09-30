---
tags: [baseline, operacional, walk-forward, ex-ante, correcao]
data: 2026-09-28
scripts: [src/modelagem_probabilistica.py]
---
# Baseline operacional limpa (EAR em D−2)

> Anterior: [[Sabatina do Advogado do Diabo]]. É uma **correção**, não uma hipótese nova. Serve de referência para o próximo ciclo.

## O que foi corrigido
- Na [[Sabatina Causal]], o EAR passou de D−1 para D−2, porque o EAR de D−1 ainda não está apurado quando a programação de D é feita em D−1.
- O walk-forward probabilístico (`walk_forward_aci`) ainda usava `ear_pct_lag1` e `ear_se_pct_lag1`, um look-ahead leve.
- Agora ele usa `ear_pct_lag2` e `ear_se_pct_lag2` (mapa `EAR_D2`).
- Validação: `ear_pct_lag2` = EAR(t−2) em 100% dos dias.
- **Os modos fora da amostra não mudaram:**
  - `oraculo` é oráculo por definição;
  - em `planejamento` e `cenario_pde`, os análogos substituem todo o bloco de curto prazo, EAR incluído.

## Resultado (mesmos 1.403 dias EOL e 530 dias UFV, NE, comparação pareada)
| Série | Cobertura 90% (antes → agora) | Últimos 12 m | Winkler 90% | MAE da mediana | C4 |
|---|---|---|---|---|---|
| EOL NE | 89,4% → **89,3%** | 90,7% → 90,4% | 0,1968 → 0,1964 | 0,0453 → 0,0455 | ✅ |
| UFV NE | 88,7% → **88,9%** | 90,2% → 90,4% | 0,5499 → 0,5512 | 0,1203 → 0,1207 | ✅ |

- **Diebold-Mariano (HAC, 7 defasagens):**
  - MAE da mediana: EOL +0,4% (p = 0,40), UFV +0,3% (p = 0,59);
  - Winkler: EOL −0,2% (p = 0,88), UFV +0,2% (p = 0,78).
- A classificação dentro/fora do intervalo coincide em 97–99% dos dias, e a correlação entre as medianas é de 0,996–0,997.
- **Leitura:** o look-ahead do EAR não inflava o resultado. As conclusões da [[Sabatina do Advogado do Diabo]] ficam de pé.

## Esta é a baseline oficial do próximo ciclo
Saídas: `data_clean/eda/prob_wf_aci*.{csv,parquet}`. A versão antiga foi preservada em `data_clean/eda/v1_ear_lag1__*`.
```bash
.venv/bin/python src/modelagem_probabilistica.py --wf   # só o walk-forward (~4 min)
```
