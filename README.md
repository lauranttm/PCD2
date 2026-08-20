# PCD2

Projeto de regressão para explicar/prever a inadimplência e os pedidos de
recuperação judicial no setor sucroenergético (usinas de açúcar) do interior
de São Paulo, a partir de Selic, câmbio, preço de commodities e custo de
insumos — com defasagens (lags) nas variáveis macroeconômicas.

## Estrutura

```
data/
  raw/         dados exatamente como baixados das fontes originais
  processed/   dados já limpos/mesclados, gerados pelos notebooks
notebooks/
  01_exploracao.ipynb       primeiro reconhecimento de cada fonte
  02_limpeza_e_merge.ipynb  gera o dataset mensal único (target + features + lags)
  03_modelagem.ipynb        OLS / Ridge / Lasso / VAR
  04_simulador.ipynb        protótipo do simulador (Streamlit)
src/
  etl.py       um parser por fonte bruta (load_selic, load_cepea, load_custos_conab_sp etc.)
```

## Ambiente

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Fontes de dados

Ver anotações do projeto para a lista completa de fontes e a tese do modelo
(Selic/câmbio/preço de commodity/custo de insumo defasados prevendo
inadimplência/recuperação judicial com 12-18 meses de antecedência).
