---
tags: [plano-pos-auditoria, mapeamento, universo, baseline-externo, exploratorio]
data: 2026-10-15
scripts: [src/b3_universo_ons.py, src/b3_sensibilidade_h5.py]
tarefa: B3 (resolve C12 e as perguntas 38, 39 e 40 da auditoria)
---
# B3: universo de usinas e mapeamento da H5

> Critérios do plano: concordância do mapeamento ≥ 95% da energia; razão previsão do ONS / potencial na UFV entre 0,85 e 1,15 depois da correção; causa da piora do B1 identificada.

## Resultado
| Critério | Resultado |
|---|---|
| Concordância do mapeamento da H5 com o PDO | ❌ **89,6%** da energia (meta: 95%) |
| Razão previsão / potencial na UFV, depois da correção | ✅ **1,05** (era 1,54) |
| Causa da piora do B1 | ✅ identificada: o método (isotônica por quantil em faixas), não a janela |

## 1. O erro do mapeamento da H5
- **Grandes conjuntos solares do norte de Minas Gerais** (Janaúba, Vista Alegre, Hélio Valgas, Jaíba, Lar do Sol, Sol do Cerrado, Pirapora, Paracatu, Draco, Barro Alto) são do subsistema **SE** no PDO oficial. O mapeamento por correlação os pôs no **NE**, porque o perfil de irradiância deles é igual ao das solares do NE. Isso explica a razão de 1,54 na UFV. Errei ao supor, na H5, que "um erro entre vizinhos geográficos não muda o resultado": o vizinho estava do outro lado da fronteira entre subsistemas.
- **Mapeamento v2** (`h5_mapa_usinas_pdp_v2.parquet`): subsistema pelo **nome** (PDO público ou dataset de restrição, casado dentro da mesma fonte) quando há casamento; senão, o da correlação. 39 códigos mudaram de subsistema (6,7% da energia), sendo 4,5 TWh de solar NE → SE.
- O casamento por nome cobre 80% da energia (258 de 340 códigos). Um falso positivo foi evitado: "Babilônia" existe como eólica e como solar, por isso o casamento é feito dentro da mesma fonte.
- **O PDO solar inclui a MMGD** agregada por barra ("MMGD Fotovoltaica Totalizada na Barra …"). É por isso que, na B2, a comparação PDO × programado não fechava na solar.

## 2. As conclusões da H5 mudam? (janela 2025-01 a 2026-08, exploratório)
| | EOL | UFV |
|---|---|---|
| MAE v2.0 (M0) | 0,0589 | 0,1096 |
| MAE B0 (mapeamento antigo) | 0,0713 | 0,0820 |
| MAE B0 (mapeamento v2) | 0,0712 | 0,0812 |
| **MAE B0 v2 escalado** | **0,0682** | 0,0813 |
| MAE B1 v2 (isotônica, método da H5) | 0,0725 | 0,0910 |
| M0 contra B0 v2 (DM) | −17%, p = 0,03 | +35%, p < 0,001 |
| **M0 contra B0 v2 escalado (DM)** | **−14%, p = 0,13** | +35%, p < 0,001 |

- **A correção do mapeamento quase não muda o B0** (−0,1% a −1%). Faz sentido: o ENE é rateado no SIN inteiro, então a taxa das solares de MG é praticamente a mesma das do NE.
- **UFV:** a conclusão da H5 se mantém. O sinal do ONS vence o v2.0 com folga.
- **EOL:** contra um ONS **simplesmente escalado**, a vantagem do v2.0 cai para 14% e **deixa de ser significativa** (p = 0,13). Somado à A1, em que o ONS calibrado ficou à frente no hold-out, a vantagem do v2.0 na eólica é frágil.

## 3. Por que o B1 saiu pior que o B0
| Calibração (MAE, mapeamento v2) | EOL | UFV |
|---|---|---|
| B0 bruto | 0,0705 | 0,0962 |
| Escala em janela expansível | **0,0675** | **0,0847** |
| Escala em janela móvel de 180 d | 0,0767 | 0,0977 |

*(Esta tabela usa todos os dias com sinal, não só os dias pareados da H5; os números absolutos diferem um pouco da tabela anterior.)*
- Uma **escala multiplicativa simples em janela expansível** melhora o B0 em 4% (EOL) e 12% (UFV). A janela móvel piora, então o problema **não** é o B1 carregar um regime antigo.
- O B1 da H5 (τ-quantis em faixas + PAVA) é que é ruim como mediana: com muitos dias de corte pequeno, as faixas iniciais têm mediana zero e achatam a curva. **A causa é o método escolhido**, não a calibração em si.

## Decisão
1. O **mapeamento v2** substitui o da H5 em tudo o que vier daqui para frente.
2. O **adversário da janela prospectiva** passa a ser o **B0 v2 escalado** (escala multiplicativa em janela expansível, gap de 2 d) **+ faixa conformal**, no lugar do B1, por ser o baseline do ONS mais forte encontrado. A troca é registrada **antes** de abrir a janela prospectiva e só deixa a régua mais exigente para o nosso modelo.
