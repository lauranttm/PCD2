# PCD2: curtailment de eólica e solar no Brasil (ONS)

Projeto da disciplina SSC0957 (Prática em Ciência de Dados II). Prevê o corte de geração eólica e solar (curtailment) com dados abertos do ONS. A fase do dia seguinte (modelo v2.0) está encerrada; o foco atual é o corte mensal do SIN em 2027 por um balanço horário calibrado (`src/h6_balanco.py`), comparado com as projeções do ONS (PEN 2026, PAR/PEL 2025).

- **Visão geral:** `relatorio_curtailment_ons.html` (relatório contínuo) e `apresentacao_curtailment_ons.html` (slides).
- **Onde paramos:** `insights/Ponto de retomada.md`.
- **Decisões, testes e quebras da fonte:** vault Obsidian em `insights/` (comece por `00 - Índice.md` e `Registro de testes.md`).

## Configurar em outra máquina

```bash
git clone git@github.com:lauranttm/PCD2.git && cd PCD2
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Os dados não ficam no git (o maior arquivo tem ~200 MB). Restaure o pacote de dados na raiz do projeto, com as pastas:

| Pasta | O que é | Pode ser refeita? |
|---|---|---|
| `holdout_2026-10/` | safra de 13/10/2026; é a que a H6.3 lê (`holdout_2026-10/clean/`) | só em parte: o ONS republica meses antigos |
| `arquivo_ons/` | cópias diárias dos insumos do ONS para a janela prospectiva | **não**: cada coleta só existe naquela data |
| `data_raw/`, `data_clean/` | safra do backtest do v2.0 | só em parte; a proveniência está em `data_raw/_manifest.csv` |
| `data_clean_backtest_2026-09-30/` | retrato congelado do backtest do v2.0 | não |

Sem o pacote, dá para baixar uma safra nova (`src/etl_ons.py`, `src/tratamento.py`), mas os números não vão bater exatamente com os registrados.

## Rodar o modelo atual

```bash
.venv/bin/python src/h6_balanco.py --projetar                # projeção preliminar de 2027
.venv/bin/python src/h6_balanco.py --retroteste --completo   # teste de 2026 com as premissas do fim de 2025
.venv/bin/python src/h6_balanco.py --retroteste              # teste de 2026 com a capacidade real (só o método)
```

## Arquivador diário (janela prospectiva até 15/04/2027)

`src/arquivador_ons.py` guarda, três vezes ao dia, os insumos do ONS que existiam na véspera de cada dia. Ele deve rodar em **uma única máquina**, pelo cron (21h00, 23h35 e 08h00):

```
0 21 * * * cd <caminho>/PCD2 && <caminho>/PCD2/.venv/bin/python <caminho>/PCD2/src/arquivador_ons.py >> <caminho>/PCD2/arquivo_ons/cron.log 2>&1
```

O escopo antigo do projeto (agronegócio) foi arquivado fora do git, em `old/`, e continua disponível no histórico.
