---
title: "Previsão probabilística do curtailment ENE: resumo executivo técnico (modelo v2.0)"
date: 2026-10-01
lang: pt-BR
---

# Resumo executivo técnico: modelo v2.0

**Objetivo.** Prever, na noite de D−1, a distribuição da taxa diária de *constrained-off* por razão energética, $y_d = \mathrm{GNRa}^{\mathrm{ENE}}_d / P_d$, para EOL NE e UFV NE, com dados abertos do ONS (out/2021–set/2026). O ENE é um fenômeno **sistêmico e de limiar**: sobreoferta do SIN inteiro, não gargalo NE→SE. Nos dias de corte, a exportação do NE fica *mais longe* do teto. A série é fortemente **não estacionária**: os dias sem corte na EOL NE foram de 87% (antes de 2025) para 30% (2025–2026).

**Arquitetura final.**
- **Modelo:** LightGBM quantílico ($\tau = 0{,}05,\dots,0{,}95$) sobre um nível de referência Ridge. A CV temporal escolhe $\alpha \approx 10^6$–$10^7$: o bloco estrutural tem VIF de até 123 e $\rho \ge 0{,}98$ com o tempo, e extrapolá-lo linearmente erra mais do que usar o nível médio.
- **Calibração:** CQR (120 dias) + ACI ($\gamma = 0{,}005$).
- **Protocolo:** walk-forward com janela expansiva, retreino semanal e *gap* de 1 dia.
- **Conjunto de informação estritamente ex-ante:** recurso e EAR em D−2, carga **programada** de D e a feature da H1.
- **Features removidas por vazamento:** `fc_potencial` e `carga_liq_pot` (contêm $P$) e `val_programado` do ONS (embute o corte decidido pelo DESSEM).

**Resultados** (comparação pareada, 01/2025–08/2026; 608 dias EOL, 530 UFV):

| Série | Modelo | MAE da mediana (ponderado) | Winkler 90% | Cobertura 90% |
|---|---|---|---|---|
| EOL NE | baseline | 0,0713 | 0,2693 | 90,3% |
| EOL NE | **v2.0 (H0 + H1)** | **0,0590** (−17,3%; DM $t = -5{,}6$) | **0,2484** (−7,8%) | **91,0%** |
| UFV NE | baseline | 0,1207 | 0,5512 | 88,9% |
| UFV NE | **v2.0 (H0 + H1)** | **0,1093** (−9,5%; DM $t = -3{,}5$) | **0,5080** (−7,8%) | **89,1%** |

**H1, aceita (carga residual prevista do SIN):**
$x_d = \min_p \bigl(C^{\mathrm{prog}}_{d,p} - \hat M_{d,p} - \hat G^{\mathrm{EOL+UFV}}_{d,p}\bigr)/C^{\mathrm{prog}}_{d,p}$, com a previsão do ONS publicada em D−1.
- **Passa em Bonferroni** ($\alpha/8 = 0{,}00625$) nas duas séries.
- **O mínimo intradiário cai às 11h00–11h30**, coincidente com o centróide do ENE.
- **Robusta** à exclusão dos 81 arquivos republicados.
- **A previsão é anterior ao corte:** ela é explicada pelo potencial ($R^2 = 0{,}90$), não pela geração ($0{,}73$).

**Hipóteses rejeitadas**, todas com critérios pré-registrados (K1: DM $p<0{,}05$ no MAE; K2: Winkler cai sem piora significativa; K3: cobertura entre 88% e 92%) e especificação única:
- **H2, previsão ECMWF (`previous_day2`, 76 células SIGA + capitais):** prevê o recurso muito melhor que a persistência (vento: $r = 0{,}96$ contra $0{,}69$), mas o MAE muda +1,2% e −1,1% ($p \ge 0{,}14$). Dado o balanço do SIN, o recurso regional não acrescenta informação. A feature da H1 não é "clima mastigado": o ECMWF explica só 38% dela.
- **H3, hurdle (classificador × magnitude, quantis de mistura):** reduz o falso positivo da mediana (100% → 34% na EOL), mas cria 20–24% de falsos zeros; o MAE muda +4,5% e +9,3% ($p \approx 0{,}13$). Mecanismo: *prior probability shift*. Treinado com $\pi \approx 0{,}13$ e testado com $\pi' \approx 0{,}70$, o classificador fica com $\hat p$ viesado (−11 a −33 p.p. em 2025), e a mediana da mistura zera quando $\hat p < 0{,}5$. O viés some em 2026.
- **H4, decaimento exponencial ($h = 180$ dias):** o Winkler da EOL **piora 8,4%** ($t = 3{,}9$); a UFV melhora o Winkler (−5,5%) com MAE igual. O viés da mediana troca de sinal entre 2025 (−) e 2026 S1 (+): pesar o recente persegue um nível que oscila. A dissonância sazonal (com $h = 180$, a estação oposta pesa mais que a mesma estação do ano anterior) é uma explicação plausível, não testada isoladamente.

**Por que encerrar o ciclo e colocar a v2.0 em produção.**
- Três intervenções de natureza distinta (informação local, forma do modelo, ponderação temporal) falharam com o **mesmo resíduo**: o nível do regime. Novas variantes inflariam a taxa de falsas descobertas.
- A esteira de produção roda **o mesmo código do backtest**, com paridade de 28 de 28 dias (tolerância de $10^{-12}$). A janela vai das 20h00 às 23h30 de D−1, e há regras explícitas para dado ausente: feature NaN = previsão degradada; sem dado de D−2 = sem previsão.

**Limitações.**
- Não serve para planejamento de longo prazo: com a estrutura do PDE, as bandas não calibram nem superam a climatologia.
- A avaliação cobre só 20 meses.
- A cobertura das previsões degradadas não está validada.

**Próximos ciclos:** só com sinais estruturais novos que expliquem o nível do regime (por exemplo, entrada de linhas de transmissão, procedimentos do ONS, inflexibilidade térmica), avaliados com os mesmos critérios.
