---
tags: [producao, esteira, engenharia-de-dados, paridade, aci]
data: 2026-10-01
scripts: [src/producao_diaria.py, src/producao_modelo.py, src/teste_producao_paridade.py]
---
# Esteira de produção do modelo v2.0

> Modelo: [[Relatório consolidado - Modelo v2]]. Decisões da usuária (01/10):
> - execução por **GitHub Actions** com cron (ou VM + Docker, se faltar recurso), sem Airflow;
> - estado num **bucket de objetos**; por enquanto, numa pasta local configurável;
> - saída em **Parquet append-only + notificação por webhook**;
> - prazo de emissão às **23h30 de D−1**.

## Princípio: a produção roda o mesmo código do backtest
A esteira não reimplementa features nem modelo:
1. ETL incremental;
2. **a mesma cadeia de tratamento** (`tratamento` → `tratamento_macro` → `alvo_features` → feature da H1), com a janela estendida até D;
3. **a mesma preparação ex-ante** (`preparar_exante`, extraída do `walk_forward_aci`);
4. **o mesmo protocolo de retreino e ACI**: origem a cada 7 dias, CQR com treino até t0 − 2, α_t atualizado só na origem.

### Teste de paridade (`src/teste_producao_paridade.py`)
- A esteira, rodada no passado, prevê dia a dia as semanas seguintes a 4 origens: EOL em mar/2025 e ago/2026, UFV em jun/2025 e ago/2026.
- Ela usa só o conjunto de informação de D−1, o retreino na origem e o ACI reconstruído.
- **28 de 28 dias idênticos** a `prob_wf_aci_H1_*` (tolerância 1e-12), inclusive o α_t.

## Mudanças no código compartilhado (todas verificadas bit a bit contra o backtest)
| Mudança | Por quê | Verificação |
|---|---|---|
| `RidgePadronizada` e `PrevisorQuantis` (classes no lugar de lambdas) | permitir salvar o modelo em disco (~3,7 MB por série) | walk-forward oficial idêntico (1.403 e 530 dias) |
| `preparar_exante()` extraída do `walk_forward_aci` | produção e backtest usam a mesma transformação | idem |
| `comum.FIM_JANELA`/`FIM_BENCH`/`RAW`/`CLEAN` lidos de `PCD2_*` | a janela avança todo dia, e o estado da produção fica separado | padrões inalterados; `dados()` idêntico |
| grade de datas do `alvo_features` estendida até o fim da janela | D e D−1 não têm carga verificada, mas precisam de linha de features | `dados()` idêntico (2.671 linhas) |
| `etl_ons --desde AAAA-MM` | atualização diária só revalida os arquivos recentes (13 s) | — |

## Latência dos insumos (medida em 01/10)
| Insumo | Publicação | Na noite de D−1 |
|---|---|---|
| Restrição/_detail (vento, irradiância, ENE realizado), EAR | todo dia, ~19h, com dados até o dia anterior | ✅ D−2 |
| Carga verificada + MMGD (API) | quase em tempo real | ✅ |
| Previsão × programado (ONS) | 1ª publicação às **18h22** (medido para 02/10); ~20h30 é a mediana da *última modificação*, que inclui republicações | ✅ até 23h30 |
| Carga programada de D | **9h52 de D−1** (medido para 02/10, área NE) | ✅ |

## Teste de ponta a ponta (estado descartável, 01/10)
- **D = 01/10:** todas as etapas ok em **~4 min** (ETL 11 s, cargas 154 s, tratamento 51 s), com pico de **5,8 GB** de RAM. Saíram as previsões completas:
  - EOL: mediana 14,4%, intervalo [1,2%; 30,2%];
  - UFV: mediana 30,3%, intervalo [7,3%; 46,9%].
- **Reexecução:** não reemite ("já emitida").
- **D = 02/10 de manhã:** sem o dado de D−2, a esteira **recusa prever** e notifica a falha.
- **Previsão degradada** (feature H1 = NaN): emite quantis pelo ramo padrão do LightGBM.

## Pendências e riscos conhecidos
1. **Infraestrutura:** o workflow do GitHub Actions (cron às 20h de Brasília = 23h UTC) e o bucket (credencial nos secrets) ainda não existem. O estado é local, em `estado_producao/` (fora do git).
2. **Cobertura da previsão degradada não validada:** o histórico só tem 13 dias sem a previsão do ONS.
3. **Lacuna no histórico do ACI:** a semente é o walk-forward até 31/08/2026. Setembro de 2026 não tem previsões, então o α_t não se atualiza nesse mês.
4. **`alvo_features` interrompe a execução** se algum dia apto ficar com feature ausente, por exemplo com a carga verificada atrasada em relação ao ONS. Em produção, isso vira "falha" e é notificado.
5. **Revisões do ONS:** a atualização de 01/10 revisou o EAR do SE em até 0,0025 pp. O retrato de dados do backtest foi preservado em `data_clean_backtest_2026-09-30/` e restaurado em `data_clean/`. **Erro meu:** rodei a primeira atualização sobre o `data_raw` do projeto; a separação por `PCD2_RAW`/`PCD2_CLEAN` evita que isso se repita.
6. **A carga programada baixa o histórico inteiro** a cada execução (154 s). Pode virar incremental.

## Uso
```bash
.venv/bin/python src/producao_diaria.py --inicializar       # 1ª vez: copia data_raw e semeia o ACI
.venv/bin/python src/producao_diaria.py                     # noite de D−1 (espera até os insumos ou 23h30)
PCD2_DATA_ALVO=2026-10-01 PCD2_SEM_ESPERA=1 .venv/bin/python src/producao_diaria.py   # reprocessar um dia
.venv/bin/python src/teste_producao_paridade.py             # paridade com o walk-forward (~4 min)
```
