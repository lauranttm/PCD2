# Fontes
**

taxa de inadimplência: [https://dadosabertos.bcb.gov.br/dataset/26400-taxa-de-inadimplencia-de-pessoa-juridica-por-origem-dos-recursos-e-modalidade-de-credito---pe](https://dadosabertos.bcb.gov.br/dataset/26400-taxa-de-inadimplencia-de-pessoa-juridica-por-origem-dos-recursos-e-modalidade-de-credito---pe)

INDICADOR SEMANAL DO ETANOL HIDRATADO COMBUSTÍVEL CEPEA/ESALQ - SÃO PAULO, Indicador Semanal do Etanol Anidro CEPEA/ESALQ - São Paulo,  
Indicador Semanal do Etanol Hidratado Outros Fins CEPEA/ESALQ - São Paulo:  
[https://cepea.org.br/br/consultas-ao-banco-de-dados-do-site.aspx](https://cepea.org.br/br/consultas-ao-banco-de-dados-do-site.aspx)

INDICADOR DO AÇÚCAR CRISTAL BRANCO CEPEA/ESALQ - SÃO PAULO  
Indicador do Açúcar Cristal Empacotado CEPEA/ESALQ - São Paulo  
Indicador do Açúcar Refinado Amorfo CEPEA/ESALQ - São Paulo  
[https://cepea.org.br/br/consultas-ao-banco-de-dados-do-site.aspx](https://cepea.org.br/br/consultas-ao-banco-de-dados-do-site.aspx)  
  
Relatórios de insumos:  
[https://sistemas.conab.gov.br/consulta-precos-insumos/home](https://sistemas.conab.gov.br/consulta-precos-insumos/home)

custo:  
[https://sucroenergetico.revistaopinioes.com.br/pt-br/revista/detalhes/19-competitividade-e-custo-de-producao-da-cana-de-/](https://sucroenergetico.revistaopinioes.com.br/pt-br/revista/detalhes/19-competitividade-e-custo-de-producao-da-cana-de-/)

[https://portaldeinformacoes.conab.gov.br/precos-agropecuarios-serie-historica.html](https://portaldeinformacoes.conab.gov.br/precos-agropecuarios-serie-historica.html)

taxa selic: [https://www.bcb.gov.br/controleinflacao/historicotaxasjuros](https://www.bcb.gov.br/controleinflacao/historicotaxasjuros)

[https://www.serasaexperian.com.br/conteudos/inadimplencia-no-agronegocio-2026/](https://www.serasaexperian.com.br/conteudos/inadimplencia-no-agronegocio-2026/)

**

# Descrição

 dataset_mensal_com_lags.csv é o mesmo dataset acima, mais 21 colunas extras (_lag6, _lag12,
  _lag18) que são cópias defasadas das 7 variáveis macro/preço — explico a lógica no final.


 #Índice: mes 
	  um índice mensal artificial (pd.date_range("2010-01-01", "2026-08-01", 
	  freq="MS"), 200 linhas), criado do zero no notebook, não vem de nenhuma fonte. Todas as outras colunas são "encaixadas" nesse índice via merge(..., on="mes", how="left") - ou seja, onde a fonte original não tem dado pra aquele mês, a célula fica vazia (NaN), nada é
	  inventado.

#selic_meta_perc_aa
	 taxa_selic - Sheet1.csv - https://www.bcb.gov.br/controleinflacao/historicotaxasjuros 
	 função no etl.py: load_selic -> selic_mensal
	 Frequência original: Por reunião do Copom (irregular, ~a cada 45 dias)
	 Limpeza/transformação: Datas convertidas (dd/mm/yyyy), números com vírgula->ponto. Depois reamostrado para mensal: preenche cada dia entre reuniões com a última meta vigente (ffill), aí tira a média de cada mês. É como "quanto tempo cada taxa vigorou naquele mês".

#cambio_usd_brl_venda
	  Arquivo de origem (data/raw/...): cambio_usd_brl_sgs1_parte1.csv + parte2.csv (API SGS/BCB, série 1) - https://dadosabertos.bcb.gov.br/dataset/10813-taxa-de-cambio---livre---dolar-americano-compra/resource/f02d92bd-bf7d-4bfe-b1c3-06938f7012c2 
	  Função no etl.py: load_cambio
	  Frequência original: Diário
	  Limpeza/transformação: Os 2 arquivos (baixados em 2 chamadas por causa do limite de ~10 anos  por request) são concatenados; vírgula→ponto; resample para média  mensal.

#juros_credito_rural_perc_aa 
	  Arquivo de origem (data/raw/...): juros_credito_rural_sgs20759.json (API SGS/BCB, série
	  20759) - https://dadosabertos.bcb.gov.br/dataset/20759-taxa-media-de-juros-das-operacoes-de-credito-com-recursos-direcionados---pessoas-juridicas---
	  Função no etl.py: load_juros_credito_rural
	  Frequência original: Mensal
	  Limpeza/transformação: Só parse de JSON e conversão de tipo sem transformação de
	  frequência. É o "custo real do crédito rural", diferente da Selic pura.

  #ipca_perc
	  Arquivo de origem (data/raw/...): indice.csv - https://www.dadosdemercado.com.br/indices/ipca
	  Função no etl.py: load_ipca
	  Frequência original: Mensal
	  Limpeza/transformação: Formato era "wide" (uma coluna por mês, uma linha por ano, valores tipo "0,33%"). Foi transformado de wide ->long (melt), removido o % e convertida
	  vírgula -> ponto.
  
  #brent_fechamento_usd
	  Arquivo de origem (data/raw/...): RBRTEd.xls (EIA, série RBRTE) - https://www.eia.gov/dnav/pet/hist_xls/RBRTEd.xls
	  Função no etl.py: load_brent
	  Frequência original: Diário
	  Limpeza/transformação: Fonte trocada nesta sessão. A fonte original (investing.com, export
	  manual) tinha só 23 dias de amostra no arquivo bruto — ficava quase toda vazia (só jul/ago
	  de 2026). Trocada pela EIA ("Europe Brent Spot Price FOB"), que não exige API key e cobre
	  1987-05-20 até hoje sem nulos. Lida da aba "Data 1" (header na linha 3). Resample mensal
	  (média). Cobertura final no dataset mensal: 2010-01 a 2026-08 (n=200), igual a
	  selic/câmbio. Arquivo antigo do investing.com e a função `load_brent_investing` foram
	  removidos do repositório (git rm) já que não são mais usados.
	  Motivo de manter: Brent afeta o setor via 2 canais indiretos — custo (diesel/frete, via
	  paridade de preço da Petrobras) e receita (substituição etanol↔gasolina, mesma paridade).
	  Checagem de colinearidade (VIF, seção 12 do notebook) com câmbio/etanol — que passam pelo
	  mesmo mecanismo: 1.80 em lag12/Alvo A (baixo, o menor da lista) e 5.52 em lag6/Alvo B
	  (moderado, mas menor que câmbio/açúcar/etanol nesse mesmo lag). Ou seja, adiciona sinal
	  próprio sem virar redundante — mantida como feature.
  #preco_cana_reais_ton
	  Arquivo de origem (data/raw/...): HistoricoPrecoPorUF.csv - https://portaldeinformacoes.conab.gov.br/home
	  Função no etl.py: load_preco_cana_uf
	  Frequência original: Mensal 
	  Limpeza/transformação: Coluna de data original era tipo "NOV-2015" - parseei mês abreviado + ano manualmente. Preço convertido de pt-BR.

#acucar_cristal_empacotado_reais
	  Arquivo de origem (data/raw/...): cepea-consulta-20260813144622.xls - https://cepea.org.br/br/consultas-ao-banco-de-dados-do-site.aspx
	  Função no etl.py: load_cepea (via load_todos_cepea)
	  Frequência original: Mensal (esse indicador específico; outros CEPEA são semanais ou anuais)
	  Limpeza/transformação: Arquivo .xls tem cabeçalho "corrompido" (exports do CEPEA não abrem no pandas.read_excel normal) — lido via xlrd bruto, célula por célula. As 4 primeiras linhas (título/nota/fonte/cabeçalho) são descartadas manualmente.

  #etanol_hidratado_combustivel_reais
	  Arquivo de origem (data/raw/...): cepea-consulta-20260813143958.xls - https://cepea.org.br/br/consultas-ao-banco-de-dados-do-site.aspx
	  Função no etl.py: idem acima
	  Frequência original: Semanal no arquivo original
	  Limpeza/transformação: Mesmo parser; como é semanal, o resample mensal faz média de ~4
	  valores por mês.
	  Conferido nesta sessão: é preço de MERCADO, não custo de produção. Cabeçalho do arquivo
	  bruto confirma: "INDICADOR SEMANAL DO ETANOL HIDRATADO COMBUSTÍVEL CEPEA/ESALQ - SÃO
	  PAULO", "À vista R$", nota "Sem frete, sem ICMS" — é o preço à vista recebido pelo
	  produtor na venda (R$/litro), não o custo de produzir. Isso importa porque a comparação
	  direta com brent_fechamento_usd (petróleo, também preço de mercado) é metodologicamente
	  válida: preço vs. preço, não custo vs. preço.

 #indice_custo_insumos [ATUALIZADO 2026-09-03 — substituiu preco_ureia_sp + preco_glifosato_sp]
  Arquivo de origem (data/raw/...): os 14 Relatorio_Insumos_SP_20260813_*.csv (CONAB) -
  https://sistemas.conab.gov.br/consulta-precos-insumos/home
  Função no etl.py: load_todos_insumos (filtra 4 componentes por Produto, ver notebook 02
  seção 2, célula do índice)
  Frequência original: Mensal
  Limpeza/transformação: Índice ponderado (z-score, média simples ignorando componente sem
  dado no mês) de 4 componentes: URÉIA, GLIFOSATO (agregando as 5 variantes/marcas -
  GLIFOSATO, GLIFOSATO 480 G/L, ATANOR, NORTOX, ZAPP QI 620 -, média mensal entre elas em vez
  de só "NORTOX"), 2,4-D e ÓLEO MINERAL (agregando IHAROL + OPPA + genérico ÓLEO MINERAL, que
  cobrem períodos diferentes). Padronizado porque as unidades são bem diferentes (R$/tonelada
  de uréia vs. R$/litro dos demais) - sem padronizar, a uréia dominaria o índice só por ter
  valores na casa dos milhares.
  Ideia de origem: levantamento manual da Laura no site da Ihara (ihara.com.br) dos produtos
  recomendados p/ cana-de-açúcar e seus princípios ativos - usado para checar quais desses
  princípios ativos aparecem nos relatórios CONAB já baixados. Achados: GLIFOSATO (várias
  marcas) e 2,4-D batem direto; IHAROL é literalmente um produto Ihara (óleo mineral). A
  maioria dos fungicidas/inseticidas mais novos da lista (Piroxasulfona, Amicarbazona,
  Dinotefuram, Tebufenozida etc.) não existe nos relatórios CONAB-SP - não são uma fonte boa
  pra esses produtos, ficam fora do índice por enquanto.
  Bug de dado corrigido nesta sessão: Relatorio_Insumos_SP_20260813_1454.csv e _1455.csv são
  arquivos idênticos (mesmo conteúdo) - sem dedup, qualquer produto que caísse neles (inclui o
  IHAROL) era contado em dobro. `load_todos_insumos()` agora já faz `drop_duplicates()`
  internamente.
  Ressalva importante: 2,4-D só tem dado CONAB de 2018-2023 e óleo mineral de ~2010-2023 -
  nenhum dos dois cobre 2024 em diante, que é justamente o período do Alvo A. Na prática, de
  2024 em diante o índice pondera só uréia e glifosato (que cobrem até hoje) - mesma cobertura
  de antes pra esse período, mais rico pra trás. Resultado real após reexecutar: R² melhorou
  nos dois alvos (Ridge Alvo A: 0.35 -> 0.44; Ridge Alvo B: 0.19 -> 0.30) e o índice ficou
  estatisticamente significativo no Alvo B (p=0.014, OLS lag12) - não era antes.
  
  #chuva_media_mm_polos_canavieiros
	  Arquivo de origem (data/raw/...): inmet_estacoes_sp/dados_A7XX_.csv (7 das 43 estações) -  https://bdmep.inmet.gov.br/
	  Função no etl.py: load_estacao_inmet (via load_todas_estacoes_inmet, filtrado)
	  Frequência original: Mensal (já nativo do INMET) 
	  Limpeza/transformação: Cada arquivo de estação tem 9 linhas de metadado + 1 linha em branco + dados - pulei as 10 linhas e extraí metadado (nome/código) à parte. Filtrei manualmente  para 7 estações (Piracicaba, Barretos, Bebedouro, São Carlos, Ituverava, Barra Bonita, Pradópolis) dentre as 43 disponíveis, por serem polos canavieiros — as outras 36 foram descartadas para não virar ruído. Tirei a média entre essas 7 a cada mês.

  #alvo_rj_requerida_agropecuaria
	  Arquivo de origem (data/raw/...): serasa/falencias-e-recuperacoes-abr26.xlsx, aba "Total de  CNPJs Setor" - blob:https://www.serasaexperian.com.br/
	  Função no etl.py: load_serasa_falencias_recuperacoes_setor
	  Frequência original: Mensal (nativo)
	  Limpeza/transformação: Cabeçalho ocupa 3 linhas sobrepostas (tipo de processo / situação / setor) - reconstruí os nomes de coluna combinando as 3 linhas manualmente. Fiquei só com a combinação "Recuperações Judiciais" × "Requeridas" × "Agropecuária". Este é o #Alvo_A - só tem dado de 2024-01 em diante (a fonte não existe antes disso).

#alvo_inadimplencia_credito_rural
	  Arquivo de origem (data/raw/...): taxa_inadimplencia.csv (API SGS/BCB, série 26400)
	  Função no etl.py: load_inadimplencia - https://dadosabertos.bcb.gov.br/dataset/26400-taxa-de-inadimplencia-de-pessoa-juridica-por-origem-dos-recursos-e-modalidade-de-credito---pe
	  Frequência original: Trimestral
	  Limpeza/transformação: Sem transformação de frequência (fica trimestral mesmo dentro da coluna mensal - só os meses de fechamento de trimestre têm valor, os outros dois meses de cada trimestre ficam NaN). Este é o #Alvo_B - a fonte parou de publicar em 2023-04

#custo_total_reais_ha
	  Arquivo de origem (data/raw/...): serie-historica-custos-cana-de-acucar-2008-a-2025.xls,
	  abas de Piracicaba (2023/2024/2025) - https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/custos-de-producao/arquivos-custo-de-producao/agricolas/serie-historica-custos-cana-de-acucar-2008-a-2025.xls/view
	  Função no etl.py: load_custos_conab_sp
	  Frequência original: Anual (por safra/ano-relatório)
	  Limpeza/transformação: De 121 abas do arquivo (uma por município-ano), filtrei só as de SP e localizei a linha "CUSTO TOTAL" em cada uma (o layout de colunas muda ano a ano, mas essa linha e a 2ª coluna - R$/ha bruto - se mantiveram estáveis). Só existe Piracicaba 2023-2025 nesse dataset (Penápolis também existe no etl.py mas não entrou no merge - só peguei Piracicaba). O valor anual é repetido nos 12 meses daquele ano (join simples por ano) - é uma simplificação grosseira, não captura variação dentro do ano. #revisar 

  As colunas de lag (só no _com_lags.csv)

  Para 7 das colunas acima — as consideradas "macro/preço" ( #selic_meta_perc_aa ,
  #cambio_usd_brl_venda , #juros_credito_rural_perc_aa , #acucar_cristal_empacotado_reais ,
  #etanol_hidratado_combustivel_reais , #brent_fechamento_usd , #indice_custo_insumos ) — foram criadas 3 cópias defasadas cada, via df[col].shift(l):
  - _lag6: valor de 6 meses atrás
  - _lag12: valor de 12 meses atrás
  - _lag18: valor de 18 meses atrás

  Ou seja, na linha mes=2024-01-01, a coluna selic_meta_perc_aa_lag12 traz o valor de
  selic_meta_perc_aa de 2023-01-01. Isso é puramente mecânico (.shift() do pandas) — nenhuma
  limpeza adicional, só desloca no tempo. Os dois alvos ( #alvo_rj_requerida_agropecuaria ,
  #alvo_inadimplencia_credito_rural ) e o custo de produção não foram defasados - ficam nos
  valores "contemporâneos", contra os quais as versões defasadas das macro são comparadas nas regressões.
  
  #revisão
  1. [FEITO 2026-09-03] Ureia + 1 herbicida como "índice de custo de insumo" era uma escolha
     simplificada. Substituído por um índice ponderado (z-score) de 4 componentes CONAB:
     ureia, glifosato (agregando as 5 variantes/marcas), 2,4-D e óleo mineral (ver
     #indice_custo_insumos acima) — reduz de 2 para 1 feature em VARS_PARA_LAG (menos
     dimensionalidade, não mais), consistente com a decisão original de não aumentar N de
     features individuais. Fungicidas/inseticidas mais recentes (levantados a partir do
     catálogo Ihara) não existem nos relatórios CONAB-SP disponíveis — não dá pra incluí-los
     sem outra fonte.
  2. 7 de 43 estações climáticas foi uma escolha manual baseada em conhecimento geral de polos canavieiros, não em dado de produção - vale cruzar com canadeacar-valor-da-produo-2024.csv (que tem valor de produção por município) pra validar/ajustar essa lista. [ainda pendente]
  3. [DECIDIDO 2026-08-20] Custo de produção só de Piracicaba — Penápolis existe no etl.py mas
     não entrou nesse merge. Decisão: não incluir Penápolis nem manter Piracicaba como feature
     de modelagem. `custo_total_reais_ha` tem só 3 valores únicos (2023/2024/2025, repetidos
     12x cada) — variância zero dentro do ano — e já não entra em VARS_PARA_LAG no notebook
     (nunca foi usada nas regressões). Extração também é frágil (depende de achar a linha
     "CUSTO TOTAL" num layout que muda ano a ano). Fica só como coluna de contexto no CSV, fora
     do pipeline de modelagem.
  4. [ESCLARECIDO 2026-08-20] alvo_inadimplencia_credito_rural fica com 2 de cada 3 meses
     vazios (é trimestral "espalhada" num índice mensal) - isso é esperado, e o .dropna() antes
     de regredir já restringe a amostra aos meses trimestrais reais sem interpolação/
     vazamento — só é confuso de ler. Resample formal para trimestral é o plano documentado na
     seção 13 do notebook (03_modelagem.ipynb vai tratar o Alvo B como série trimestral,
     incluindo um VAR trimestral) — ainda não implementado, é o próximo passo natural.

  ## Log de progresso (para continuar na próxima sessão)

  **2026-08-20/21:**
  - Corrigido bug de ambiente: o notebook `02_limpeza_e_merge.ipynb` estava configurado para
    rodar no kernel Jupyter de outro projeto (`calculadora_oxxo`, outro repositório na máquina)
    em vez do `.venv` deste projeto. Kernel corrigido para `python3` (o do `.venv` local).
  - `brent_fechamento_usd`: fonte trocada de investing.com (23 dias, inutilizável) para EIA/
    RBRTE (diária desde 1987, sem API key). Cobertura no dataset final: n=200 (2010-01 a
    2026-08), igual a selic/câmbio. Adicionada a `VARS_PARA_LAG` — entra agora nas regressões,
    VIF e varredura de lags. VIF baixo/moderado (1.80 em lag12/A, 5.52 em lag6/B) — não é
    redundante com câmbio/etanol, mantida como feature.
  - `etanol_hidratado_combustivel_reais` confirmado como preço de mercado (CEPEA, "À vista R$",
    sem frete/ICMS), não custo de produção — comparação com Brent é preço vs. preço, válida.
  - Arquivo antigo `data/raw/Dados Históricos - Petróleo Brent Futuros.csv` removido (git rm) e
    a função legada `load_brent_investing` removida do `etl.py`.
  - Notebook `02_limpeza_e_merge.ipynb` reexecutado do zero; `dataset_mensal.csv` e
    `dataset_mensal_com_lags.csv` regenerados com a nova coluna de Brent.
  - Decisões registradas nos itens #revisão 1, 3 e 4 acima (ureia/herbicida mantido, custo de
    produção descartado como feature, alvo trimestral com plano confirmado).
  - Essas decisões também estão na memória do Claude (`decisoes_features_dataset_mensal.md`),
    para persistir entre sessões de conversa mesmo sem reabrir este arquivo.

  **2026-09-03:**
  - Índice de custo de insumos ampliado: ver item #revisão 1 e #indice_custo_insumos acima.
    `preco_ureia_sp`/`preco_glifosato_sp` saem de VARS_PARA_LAG, entra `indice_custo_insumos`
    (junto com `brent_fechamento_usd`, que já tinha entrado na sessão anterior mas ainda não
    tinha sido propagado pro notebook 03). Corrigido bug de dado: dois arquivos CONAB
    duplicados (`_1454.csv`/`_1455.csv`) inflavam a contagem de qualquer produto que caísse
    neles — `load_todos_insumos()` agora deduplica internamente.
  - Notebooks 02 e 03 reexecutados do zero com o dataset atualizado. Resultado real: R² subiu
    nos dois alvos (Ridge Alvo A: 0.35 → 0.44; Ridge Alvo B: 0.19 → 0.30) e o índice de
    insumos ficou estatisticamente significativo no Alvo B (p=0.014, OLS lag12) — não estava
    antes. No Lasso (`03_modelagem.ipynb`), o modelo ficou mais esparso (só
    `selic_meta_perc_aa_lag12` sobrevive, R² caiu de 0.23 para 0.09) — indício de que parte do
    R² anterior vinha de colinearidade entre ureia/glifosato sendo capturada duas vezes.
  - `03_modelagem.ipynb` (Lasso sobre pool de lags + VAR trimestral do Alvo B) já estava
    prototipado desde 2026-08-19, mas não constava no log/memória — só foi sincronizado com o
    dataset atual nesta sessão.
  - Ideia de origem: Laura levantou manualmente no site da Ihara os produtos recomendados para
    cana e seus princípios ativos; cruzamos essa lista contra os relatórios CONAB já baixados
    para decidir quais componentes entram no índice (ver #indice_custo_insumos).

  **Próximos passos sugeridos:**
  - Validar a lista de 7 estações climáticas contra dado de produção por município (item
    #revisão 2, ainda pendente).
  - Produção/área plantada como controle de oferta — ainda não explorado.
  - Se sobrar tempo: teste de cointegração (Johansen) entre Selic/câmbio no VAR trimestral,
    para decidir formalmente entre VAR em nível, diferenciado ou VECM (ver seção 4 do notebook
    03) — não urgente para o escopo do trabalho de curso.







