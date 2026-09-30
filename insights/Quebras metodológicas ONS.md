---
tags: [metodologia, risco, gnra]
atualizado: 2026-09-23 (sabatina pré-modelagem)
---
# Quebras metodológicas da fonte (ONS)

> Registro vivo. Cada quebra traz a **evidência**, o **impacto** e a **mitigação**. As mitigações marcadas ⏳ serão implementadas e testadas nas Fases 3 e 4.

## Q-01: Redefinição dos campos e introdução do GNRa (set/2026)
**Evidência documental** (diff entre o dicionário arquivado na Wayback em **14/10/2025** e o vigente, com `Last-Modified` de **03 a 08/09/2026**):
- `val_geracaonaorealizadaapurada` (**GNRa**) **não constava** no dicionário de out/2025 e foi **incluído** com a definição: *"estimativa de geração frustrada (...) diferença entre a geração de referência e a geração verificada (se menor que zero, GNRa = 0), nos períodos em que houve limitação de geração"*.
- `val_geracao`: passou de *"Valor da Geração, em MWmed"* para *"Geração verificada (...) São considerados conjuntos que possuem **pelo menos uma usina em operação comercial**. Nesses casos, **a geração das usinas em operação em teste é considerada**. (...) SCADA (...) pode ser **alterado pelo agente em pós-operação**"*.
- `val_disponibilidade`: passou a ser *"Disponibilidade **Eletromecânica** Verificada das usinas em **operação comercial**"*.
- `val_geracaolimitada`: ganhou semântica explícita. **Nulo** significa sem limitação e **zero** significa ordem de desligamento.
- `val_geracaoreferencia`: ganhou referência explícita à **RO-AO.BR.13 (MPO)**.
- Foram criados os campos `num_minutos_{rel,cnf,ene,restricao}`, `id/nom_pontoconexao` e `nom_agenteoperador`.

**Evidência nos dados:** a série eólica inteira (60 meses) e a FV de abr/2024 e 2025–2026 foram **republicadas entre 08 e 22/09/2026** no schema novo.

**Impacto:**
- Números calculados antes de set/2026 (inclusive, possivelmente, pela Volt Robotics) podem ter usado outra safra.
- A inclusão da geração em teste pode alterar `val_geracao`, e portanto o GNRa, em conjuntos que estão em comissionamento.

**Quantificação (sabatina):** comparei a safra antiga da Wayback (EOL 2024 capturada em 29/04/2025) com a atual, linha a linha. O GNRa mudou **+0,86%**, quase tudo por revisão da referência, e só 17 semi-horas mudaram de razão. **O impacto material da republicação em 2024 é pequeno.** Ver [[Sabatina e Revisão (pré-modelagem)#2. As divergências com a Volt Robotics foram resolvidas]].

**Mitigação:**
- ✅ Congelar a safra: o manifesto guarda sha256 e `Last-Modified` de cada arquivo. Toda análise cita a data de coleta (22/09/2026).
- ✅ O GNRa foi recalculado de forma independente (`max(ref − ger, 0)` sob limitação) e **bate 100%** com o campo oficial. A definição operacional é, portanto, transparente e reproduzível.
- ✅ A safra de cada linha fica na coluna `safra` de `restricao_semihoraria` (Fase 3).
- ✅ **Efeito sobre o denominador:** como `val_geracao` passou a incluir a geração em teste, a capacidade só em operação comercial infla o FC. Isso é mitigado com `cap_regra_ons_mw` (ver Q-06).

## Q-02: Safra mista na FV (mai–dez/2024)
**Evidência:** os 8 arquivos FV de mai–dez/2024 (e os `_detail` correspondentes) têm `Last-Modified` de **13/02/2025** e o **schema antigo**: 15 colunas no arquivo por conjunto e 12 no `_detail`. Faltam GNRa, `num_minutos_*` e `dsc_restricao`, e a ausência de restrição vem como `''` em vez de nulo. Os meses vizinhos (abr/2024 e 2025+) foram reprocessados em set/2026.

**Impacto:** esses 8 meses podem seguir a **regra antiga** de `val_geracao` e `val_geracaoreferencia` (Q-01). Isso cria uma possível quebra de nível **dentro** da série FV, em jan/2025 e em abr↔mai/2024.

**Mitigação:**
- ✅ GNRa reconstruído pelo proxy validado (erro 0 nos meses que têm os dois campos).
- ✅ A flag `flag_safra_antiga` foi criada em todas as tabelas de curtailment (Fase 3). São 713.376 linhas.
- ✅ Testado na Fase 4: o FC potencial de mai–dez/2024 é menor que o dos mesmos meses de 2025 (NE −1,2 p.p., p = 0,003; SE −3,3 p.p., p < 0,001). O placebo 2025 × 2026 não mostra diferença (p = 0,82 / 0,56), e o controle eólico sugere que parte do efeito no NE é clima. ~~A quebra é plausível, sobretudo no SE.~~ **Rebaixada na sabatina:** no único mês FV com as duas safras (abr/2024), a regra nova mudou o GNRa em só 1,7%, e a safra antiga de mai–dez/2024 é idêntica à capturada em out/2025. A diferença de FC não pode vir de uma mudança de regra dessa ordem. O mais provável é clima ou composição do parque. A dummy fica como controle inofensivo. Ver [[Fase 4 - EDA e Sanidade#7. Teste da quebra de safra FV (Q-02)]].
- ⏳ Monitorar: rodar o ETL de novo detecta automaticamente quando o ONS republicar esses meses (o tamanho muda).

## Q-03: `dsc_restricao` só existe a partir de set/2025
Declarado no próprio dicionário. Não serve como variável na série completa, apenas para análise qualitativa do período recente.

## Q-04: Erro no dicionário da eólica `_detail` (versão de 04/09/2026)
O dicionário vigente do `restricao_coff_eolica_detail` descreve os campos do arquivo **por conjunto** (GNRa, `val_geracaolimitada` etc.), que **não existem** no arquivo `_detail`. O arquivo tem `val_ventoverificado`, `val_geracaoestimada`, `flg_*` etc. Parece um erro de publicação do ONS.
**Mitigação:** usar a versão arquivada na Wayback em **09/05/2026** (`data_raw/restricao_coff_eolica_detail/_dicionario_versoes/`), que corresponde às colunas reais.

## Q-05: FV inexistente antes de abr/2024
Não é uma quebra da série, é a ausência dela. Ver a decisão D1 em [[00 - Índice]].

## Q-06: A geração em teste entra no numerador, mas não na capacidade comercial
**Evidência:** com a capacidade em operação comercial, o FC potencial da UFV NE se correlaciona **+0,26** com a fração da capacidade em teste. Na EOL SE, no mês de entrada, o FC chega a 10,6.
**Mitigação:** ✅ `cap_regra_ons_mw` replica a regra do numerador (grupo com ≥1 unidade comercial, contando também as unidades em teste). A correlação cai para −0,01 (UFV NE). Esse é o denominador recomendado para taxas e fatores de capacidade.

## Q-07: Capacidade é um snapshot, não um histórico
**Evidência:** `capacidade-geracao` traz o cadastro de 22/09/2026. Só há 3 desativações, e elas são incoerentes: Belmonte 1-1 foi "desativada" em 03/05/2023 e entrou em operação em 05/12/2023. `val_potenciaefetiva` é o valor vigente.
**Impacto:** viés de sobrevivência (usinas descomissionadas antes de 2026 somem do passado) e repotenciações retroativas. No universo Tipo I/II, eólica e solar, o viés tende a ser pequeno, porque o parque é jovem.
**Mitigação:** ✅ a desativação incoerente é ignorada (3 unidades, 50 MW). ✅ Fase 4: o FC do recurso eólico **sobe** de 41% para 48% no período. O viés de sobrevivência produziria o contrário (capacidade passada subestimada, FC passado inflado), e os FCs são estáveis e plausíveis. Não há evidência de viés material.

## Q-08: "Potência efetiva" descrita como "Nominal"
O campo se chama `val_potenciaefetiva`, mas o dicionário o descreve como *"Potência Nominal da Unidade Geradora, conforme documento normativo da ANEEL"*. O dicionário também lista um `id_ons` que não existe no arquivo. O valor é usado como está, e a ambiguidade fica declarada.

## Q-09: 288 CEGs mudaram de conjunto no período
**Evidência:** `id_ons_conjuntousina` varia ao longo dos meses no `_detail`, o que mostra que o ONS reorganizou conjuntos.
**Impacto:** só afeta a data de "grupo ativo" usada em `cap_regra_ons_mw`. O pipeline usa o mapeamento **mais recente**, e o efeito é limitado aos meses de entrada.
**Mitigação:** ⏳ se virar relevante, fazer o mapeamento variável no tempo.

## Q-10: Tipos inconsistentes na fonte (balanço e EAR 2021–2022)
Os valores numéricos vêm como **string** (`'0E-8'`, `'4433.04700000'`), e as datas do EAR vêm como string em todos os anos. ✅ A conversão é explícita, com asserção de 0 falhas.

## Q-11: Geração de referência ausente codificada como zero
**Evidência (Fase 4):** 134.380 semi-horas restritas têm `val_geracaoreferencia = 0` com geração média de 43 MW (77% acima de 1 MW; na FV, ao meio-dia). Como GNRa = max(ref − ger, 0), elas saem com **GNRa = 0 artificial**. A fração cai com o tempo: EOL 19–29% das semi-horas restritas em 2021–22 → < 1% em 2026. O `_detail` tem a mesma lacuna (Σ estimada = ref, razão de 1,000).
**Impacto:** subestimação de **0,32 a 0,93 TWh** (0,4–1,2% do total), concentrada em EOL 2022 (até 3,4%) e FV 2024 (até 5,7%). É **direcional**: infla levemente a tendência de crescimento.
**Mitigação:** ✅ o problema está quantificado (`src/validacao_detail.py` e a análise na nota da Fase 4). ⏳ Na modelagem: reportar a banda de incerteza (método B) e a sensibilidade excluindo 2021–22. O valor oficial **não** é substituído pela imputação.

## Q-12: Qualidade variável da medição meteorológica no `_detail`
Até **42% de medições de vento inválidas** (EOL, mar/2022), contra 4% em set/2025. A FV tem irradiâncias de até 2.995 W/m², acima do máximo físico na superfície (~1.400). A flag de invalidade muda de tipo entre safras (bool/Int32). O dicionário antigo diz "m³/s" para o vento: é **m/s**.
**Mitigação:** ✅ `recurso_diario` usa só leituras válidas com irradiância ≤ 1.500 W/m². Uma usina-dia só entra com ≥ 50% de leituras válidas. A média é ponderada pela potência.

## Q-13: A "carga" e a "solar" do balanço incluem a MMGD
`carga` do balanço ≈ `val_cargaglobal` da API (corr 0,9985). A solar do balanço menos a UFV centralizada ≈ MMGD estimada (corr 0,77; ~4,2 GW ao meio-dia no NE). **Impacto:** a carga das Fases 3–4 superestima a demanda que o sistema centralizado precisa atender, justamente ao meio-dia.
**Mitigação:** ✅ a carga sem MMGD vem da API (`carga_mmgd_*`).

## Q-14: Cadastro de GD da ANEEL sem data de conexão
O cadastro principal só tem `DthAtualizaCadastralEmpreend`, a última alteração. Usá-lo empurraria capacidade antiga para o presente. **Mitigação:** ✅ `DatConexao` do arquivo técnico FV (join por código; 0% sem data). **Residual:** é um snapshot, com sobrevivência e cadastros retroativos (leve *look-ahead*).

## Q-15: Na API de carga do ONS, `SE` não é o Sudeste
`cod_areacarga=SE` é uma área de ~500 MW (Sergipe). O Sudeste/Centro-Oeste é `SECO`, e `SIN` retorna zeros. **Mitigação:** ✅ mapeamento explícito N/NE/S/SECO, documentado no código.

## Q-16: Usina individual e membro de conjunto no mesmo instante (`_detail`)
A mesma usina aparece duas vezes no mesmo instante: RNESF4 como individual e dentro de `CJU_RNMNR` (out/2021). Qualquer deduplicação do `_detail` precisa incluir `id_ons_conjuntousina` na chave. A v2 do `validacao_detail.py` introduziu esse bug e ele foi corrigido.

## Q-17 a Q-20: fontes externas (sabatina causal)
- **Q-17 (CCEE):** o `pld_media_diaria` tem dias repetidos (19/01–20/02/2023), idênticos. ✅ Dedup com prova de identidade e asserção de chave única depois de cada merge.
- **Q-18 (ANEEL):** o CSV de bandeiras é UTF-8. ✅ Decodificação explícita, e o mapa de categorias falha se aparecer categoria desconhecida.
- **Q-19 (ONS ENA):** os anos antigos vêm como string. ✅ Conversão estrita.
- **Q-20 (BCB SGS):** HTML com status 200 de forma intermitente. ✅ Retentativa com validação de JSON.
- **Q-21 (ONS CMO semi-horário):** é o valor **programado** (DESSEM), já publicado para D+1. Fica **no piso** (≤ R$ 1/MWh) em 66% dos dias no NE, o que satura a variável.
