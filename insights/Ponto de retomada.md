# Ponto de retomada

> Atualizado em 22/10/2026. Último commit: `0862b7e` (sem push). Para retomar, peça ao Claude: **"leia insights/Ponto de retomada.md e siga de onde paramos"**.

## Onde estamos
**H6.3: balanço horário calibrado, em desenvolvimento** ([[H6.3 - Balanço horário calibrado (desenvolvimento)]]).
- Código: `src/h6_balanco.py --retroteste` / `--projetar` (~2–3 min cada).
- Versão atual: **v4**. O retroteste de 2026 (jan–set) erra −0% no ano, com MAPE mensal de 37% e 6 de 9 meses na faixa. A projeção preliminar de 2027 é **4.643 MWmed** (faixa de 2.955 a 6.477), contra **1.447** do PEN 2026.
- Feito em 16/10 (item 3): a premissa de solar do PEN foi corrigida (curvas digitalizadas em `congelados/pen2026_capacidade_mensal.csv`), as capacidades seguem a **opção A** (crescimento relativo do PEN mês a mês) e o atraso de registro da MMGD na ANEEL foi corrigido.

## Próximo passo (aguardando a usuária)
Confirmar a **proposta de congelamento e avaliação** que está no fim da nota da H6.3:
1. Dados até nov/2026; φ em 12 meses móveis (dez/2025–nov/2026), sem tendência; anos-base 2024–2026.
2. Selagem com script com trava de data, hash, tag e seção no Registro de testes.
3. Avaliação em jan/2028: teste de sinal unilateral do |erro| mensal contra o PEN (primário); erro anual, cobertura ≥ 9/12 e a previsão registrada na H6 (secundários); safra fixa em 31/01/2028; controle sem decisão em jul/2027.

Depois de confirmada: escrever o código de congelamento (com trava de data, só roda a partir de dez/2026) e o roteiro de avaliação. **A execução do congelamento fica para dez/2026**, com dados até nov/2026.

## Feito em 21–22/10 (sem commit)
- Apresentação nova em `apresentacao_curtailment_ons.html` (substitui o .pptx) e dois docs no Claude: "Guia dos slides" e "Hipóteses testadas".
- H6.3 **v4.1**: o retroteste usa a carga projetada do PLAN 2026-2030 (dez/2025) no lugar da realizada → erro anual −2%, MAPE 35%, 6 de 9 meses na faixa.
- Retroteste em dois modos (`--retroteste` e `--retroteste --completo`): previsão completa com premissas do fim de 2025 dá +1% na média, MAPE 37%, 5 de 9. **A persistência (mesmo mês de 2025) tem MAPE de 23%: vence o balanço no mês a mês.** Ideia a pré-registrar antes de dez/2026: nível do balanço + forma mensal do ano anterior.
- Relatório contínuo em `relatorio_curtailment_ons.html` (substitui a apresentação para leitura).
- Achado: o **PAR/PEL 2025** (dez/2025) projetou ~3.100 MWmed para 2026 (−21% no total; −6% no energético). O "fator de 3 a 4" vale só para o RT 0189. Para 2027, PAR/PEL ~3.480 contra PEN 1.447. Decisão da usuária: o PAR/PEL 2025 entra como segundo baseline (anual) da avaliação da H6.3. Ver o adendo na nota da H6.

## Outras tarefas abertas (plano pós-auditoria)
- A4–A9, N1, N3–N6 (ver o doc do plano de 46 tarefas e o PDF `Plano de ação pós-auditoria — Curtailment ONS.pdf` na raiz).
- Ressalva para a avaliação de abr/2027: o mesmo atraso da MMGD da ANEEL afeta as features de capacidade de MMGD da H1, do v2.0 e da prospectiva (congeladas, não mexer; só anotar).
- Deck do orientador: o slide "quebra2025" ainda diz "pode ser rótulo ou alívio" (a F2 concluiu que é alívio real).

## Rotina ao religar o computador
1. **Arquivador** (`src/arquivador_ons.py`, cron às 21h00, 23h35 e 08h00): com o computador desligado ou suspenso, as execuções se perdem e a safra da véspera daqueles dias fica sem cópia. A `prospectiva.py` marca esses dias como "sem safra da véspera". Ao religar, rode à mão:
   `.venv/bin/python src/arquivador_ons.py` e confira `tail arquivo_ons/cron.log` e `arquivo_ons/manifesto.csv`.
   - Perdida até agora: a execução das 08h00 de 16/10 (máquina suspensa).
2. `git status`: devem aparecer como não versionados só os 2 PDFs e o .pptx da raiz.
3. **Não** rodar ETL sobre `data_raw/` e `data_clean/` (o retrato do backtest está em `data_clean_backtest_2026-09-30/`, e o H6 lê de `holdout_2026-10/clean/`).

## Datas marcadas
| Data | O quê |
|---|---|
| dez/2026 | congelar a H6.3 (dados até nov/2026) |
| 2027-01-14 | controle de cobertura da prospectiva (`prospectiva.py --controle`, sem decisão) |
| 2027-04-15 | avaliação única da prospectiva P1–P4 (roteiro na seção 16 do [[Registro de testes]]) |
| jul/2027 | controle da H6.3 (sem decisão) |
| jan/2028 | avaliação da H6.3 contra o PEN 2026 |
