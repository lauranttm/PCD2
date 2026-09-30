---
tags: [benchmark, sanidade]
fonte: https://www.opovo.com.br/noticias/economia/2026/09/17/curtailment-cortes-de-energia-renovavel-dariam-para-abastecer-fortaleza-sao-paulo-e-rio-de-janeiro.html
acesso: 2026-09-22
---
# Benchmark: Volt Robotics (via O Povo, 17/09/2026)

| Métrica | Valor citado |
|---|---|
| Volume total cortado | **73,4 milhões de MWh** (= 73,4 TWh) |
| Período | **out/2021 a ago/2026** |
| Fontes | eólica + solar (a matéria não dá o valor de cada fonte) |
| Razões | **todas**. "Excesso de geração" (≈ ENE) respondeu por 67% em 2026, 49% em 2025 e 21% em 2024 |
| Concentração | Nordeste = 95% das limitações |
| Dias críticos | 51 dias com mais de 60% de restrição e 12 dias com mais de 80% |
| Média jan–ago/2026 | "3.853 MWh" (a unidade provavelmente é MWmed, a verificar) |
| Perdas | R$ 8,6 a 13,1 bi (out/21–ago/26) |

## Implicações para o teste de sanidade (Fase 4)
- A soma a comparar é o **GNRa de todas as razões (ENE + CNF + REL)**, eólica + FV, até **31/08/2026**. Set/2026 fica de fora.
- A matéria não informa se a Volt usou o GNRa do ONS ou metodologia própria, nem a **safra** dos dados. O ONS republicou a série em set/2026 (ver [[Quebras metodológicas ONS]]). Por isso, uma divergência de alguns pontos percentuais **não prova** erro de agregação.
- Prévia na Fase 2, sem tratamento: eólica ≈ 55,8 TWh (todas as razões) e FV ≈ 22,3 TWh, total ≈ 78 TWh (**+6% sobre o benchmark**). A investigação detalhada fica para a Fase 4.

## Resultado do teste (Fase 4, 23/09/2026)
Até ago/2026 são 78,07 TWh (+6,4%). **Até jul/2026 são 72,45 TWh (−1,3%)**, e os 73,4 TWh são atingidos em 06/08/2026. O arquivo de ago/2026 do ONS foi modificado em 22/09, depois da matéria de 17/09. **Não há evidência de falha de agregação:** a dupla contagem foi descartada via `_detail`, e o viés de referência ausente vai no sentido oposto. Detalhes em [[Fase 4 - EDA e Sanidade#1. Teste de sanidade × Volt Robotics]].

## Resolução das divergências (sabatina, 23/09/2026)
- **% ENE 21/49/67%** = janela **jan–ago** de cada ano. Reproduzido: 21,2 / 50,3 / 68,6%.
- **Dias críticos 51/12**: melhor definição encontrada é SIN, todas as razões, pico horário da taxa, jan–ago/2026 (50/12). Ressalva: 12 de 240 definições passam no critério.
- **A safra não explica a diferença:** a republicação de set/2026 mudou 2024 em +0,86%.
