"""Núcleo da esteira de produção do modelo v2.0 (H0 + carga_residual_sin_min_frac), sem I/O de rede.

Reproduz EXATAMENTE o protocolo validado no walk-forward (modelagem_probabilistica.walk_forward_aci):
  * retreino a cada 7 dias (origem t0): CQR ajustado com o treino até t0 − 2;
  * ACI: α_t só é atualizado na origem, com os dias previstos cujo resultado já é conhecido (≤ t0 − 2);
  * entre origens, a inferência diária usa o modelo e o α_t da última origem.
O teste de paridade (src/teste_producao_paridade.py) roda estas funções no passado e confere bit a bit
contra prob_wf_aci_H1_*.
"""
from __future__ import annotations

import os
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from comum import ROOT
from h1_carga_residual import FEATURE
from modelagem_probabilistica import GAP, MIN_TREINO, STEP, TAUS, cqr, intervalo, preparar_exante

ESTADO = Path(os.environ.get("PCD2_ESTADO", ROOT / "estado_producao"))
GAMMA, ALVO_ALPHA, ALPHA_INICIAL = 0.005, 0.10, 0.10  # iguais ao walk_forward_aci
COLS_Q = [f"q{int(round(t * 100)):02d}" for t in TAUS]


# =========================================================================== conjunto de informação de D−1

def montar_d(historico: pd.DataFrame, features: pd.DataFrame, D: pd.Timestamp) -> pd.DataFrame:
    """Linhas com alvo conhecido até D−2 + linhas de D−1 e D só com features (alvo NaN).

    `historico`: saída de modelagem_probabilistica.dados() já com a feature da H1.
    `features`: linhas de features (mesmas colunas) para as datas sem alvo; precisa conter D−1 e D.
    D−1 entra porque as transformações ex-ante por linha (anomalia da carga programada: shift(7)) contam
    linhas; sem D−1 o deslocamento de D sairia diferente do backtest.
    """
    h = historico[historico.data <= D - pd.Timedelta(days=GAP + 1)]
    novos = features[features.data.isin([D - pd.Timedelta(days=1), D])].assign(y_taxa_ene=np.nan, w_exposicao=np.nan,
                                                                                potencial_mwh=np.nan)
    return pd.concat([h, novos], ignore_index=True).sort_values("data").reset_index(drop=True)


def origens(dprep: pd.DataFrame, fonte: str, ate: pd.Timestamp) -> pd.DatetimeIndex:
    """Grade de origens do walk-forward (a cada 7 dias desde o início + treino mínimo)."""
    inicio = dprep.data.min() + pd.Timedelta(days=MIN_TREINO[fonte])
    return pd.date_range(inicio, ate, freq=f"{STEP}D")


# =========================================================================== ACI

def atualizar_aci(alpha_t: float, prev: pd.DataFrame, realizado: pd.Series, t0: pd.Timestamp) -> tuple[float, pd.DataFrame]:
    """Uma origem do ACI: consome, em ordem, as previsões ainda não usadas com data ≤ t0 − 2 e alvo conhecido.

    `prev`: previsões da série (colunas data, lo, hi, usado). `realizado`: y por data (dias aptos).
    Previsões de dias que não viraram aptos são marcadas como usadas sem atualizar (o walk-forward nunca as teve).
    """
    prev = prev.copy()
    limite = t0 - pd.Timedelta(days=GAP + 1)
    for i in prev.index[(~prev.usado) & (prev.data <= limite)]:
        y = realizado.get(prev.at[i, "data"], np.nan)
        if not np.isnan(y):
            dentro = prev.at[i, "lo"] <= y <= prev.at[i, "hi"]
            alpha_t = alpha_t + GAMMA * (ALVO_ALPHA - (0 if dentro else 1))
        prev.at[i, "usado"] = True
    return alpha_t, prev


def reconstruir_aci(prev: pd.DataFrame, realizado: pd.Series, grade: pd.DatetimeIndex) -> tuple[float, pd.DataFrame]:
    """Reproduz a trajetória do α_t do walk-forward sobre um histórico de previsões, origem a origem."""
    alpha_t = ALPHA_INICIAL
    prev = prev.assign(usado=False)
    for t0 in grade:
        alpha_t, prev = atualizar_aci(alpha_t, prev, realizado, t0)
    return alpha_t, prev


# =========================================================================== retreino e inferência

def treinar(dprep: pd.DataFrame, s1: list[str], s2: list[str], t0: pd.Timestamp) -> dict:
    tr = dprep[(dprep.data <= t0 - pd.Timedelta(days=GAP + 1)) & dprep.y_taxa_ene.notna()]
    prever, esc, a = cqr(tr, s1, s2)
    return {"prever": prever, "esc": esc, "alpha_ridge": a, "origem": t0, "treino_fim": tr.data.max(), "n_treino": len(tr)}


def prever_dia(modelo: dict, alpha_t: float, linha: pd.DataFrame) -> dict:
    Q = modelo["prever"](linha)
    lo, hi = intervalo(Q, modelo["esc"], 0.05, 0.95, alpha=float(np.clip(alpha_t, 0.001, 0.999)))
    return {**dict(zip(COLS_Q, Q[0])), "lo": float(lo[0]), "hi": float(hi[0]), "q50": float(Q[0, TAUS.index(0.5)]),
            "alpha_t": alpha_t}


def preparar(d: pd.DataFrame, fonte: str):
    return preparar_exante(d, fonte, (FEATURE,))


# =========================================================================== persistência

def caminho_modelo(fonte: str) -> Path:
    return ESTADO / "modelo" / f"{fonte}_NE.pkl"


def carregar_modelo(fonte: str) -> dict | None:
    p = caminho_modelo(fonte)
    return pickle.loads(p.read_bytes()) if p.exists() else None


def salvar_modelo(fonte: str, modelo: dict) -> None:
    p = caminho_modelo(fonte)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(modelo))
    tmp.replace(p)  # escrita atômica: uma falha no meio não corrompe o modelo vigente


def caminho_previsoes() -> Path:
    return ESTADO / "previsoes.parquet"


def ler_previsoes() -> pd.DataFrame:
    p = caminho_previsoes()
    return pd.read_parquet(p) if p.exists() else pd.DataFrame()


def gravar_previsoes(df: pd.DataFrame) -> None:
    p = caminho_previsoes()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    df.to_parquet(tmp, index=False)
    tmp.replace(p)
