"""H2: previsão meteorológica numérica ex-ante contra a persistência de D−2 (30/09/2026).

PRÉ-REGISTRO (escrito e confirmado pela usuária ANTES de chamar a API e de rodar; não alterar depois):
  Hipótese: acrescentar previsões numéricas ex-ante (ECMWF, previous_day2, agregadas no NE) melhora o
  modelo em relação à baseline oficial (H0 + carga_residual_sin_min_frac da H1).

  Fonte: Open-Meteo Previous Runs API, modelo ecmwf_ifs025, variáveis horárias wind_speed_100m (m/s) e
  shortwave_radiation (W/m²), sufixo _previous_day2 (previsão emitida ≥ 48 h antes da hora válida: todas as
  horas de D vêm de rodadas iniciadas até 00Z de D−1, disponíveis bem antes das 20h30 de D−1).
  Fuso America/Sao_Paulo. Valor diário = média das 24 horas de D; dia com qualquer hora nula = NaN.
  Histórico do ECMWF na API: desde abr/2024. Antes disso, NaN.

  Agregação espacial (fixada antes de ver qualquer previsão):
    Usinas: SIGA/ANEEL (snapshot baixado em 30/09/2026), UF do subsistema NE (comum.mapa_uf_subsistema),
      fase "Operação", entrada em operação ≤ 2024-12-31 (antes da janela de teste), coordenadas válidas
      (sem 0,0; dentro de lat −35..6, lon −75..−30). Células de 0,25° (arredondamento), ordenadas por
      potência fiscalizada; fica o MENOR conjunto que soma ≥ 80% da potência. Peso = potência da célula.
    GD: um ponto por UF do NE (capital), peso = potência instalada de GD solar da UF (cadastro ANEEL).
  Features ACRESCENTADAS (a persistência de D−2 continua no modelo):
    prev_vento100_ne_ms   vento a 100 m nas células EOL          -> EOL e UFV (no lugar do papel de vento_ne_ms)
    prev_ghi_ufv_ne_wm2   radiação global nas células UFV        -> UFV
    prev_ghi_gd_ne_wm2    radiação global nas capitais (peso GD) -> EOL e UFV (análogo de fc_mmgd)
  Entram só no estágio 2 (LightGBM, NaN nativo). A feature da H1 fica congelada.

  Protocolo: o mesmo walk-forward ex-ante (CQR + ACI) da H1. H0 = baseline oficial (tem de reproduzir
  prob_wf_aci_H1_* exatamente); H2 = H0 + features acima. Comparação pareada em 2025-01-01..2026-08-31.
  Critérios (idênticos à H1, por série; a feature entra só na série que passar nos três):
    K1  MAE da mediana menor, Diebold–Mariano (HAC, 7 defasagens) p < 0,05
    K2  Winkler 90% com queda pontual e sem piora significativa (não t > 1,96)
    K3  cobertura de 90% ∈ [88%, 92%]
  Secundárias (sem peso): S1 quantil 5% = 0 em dia com corte; S2 AUC da mediana para dia com corte.

Uso:
  .venv/bin/python src/h2_clima_previsto.py --baixar   # SIGA já em data_raw/aneel_siga; chama a API
  .venv/bin/python src/h2_clima_previsto.py            # features + walk-forward H0/H2 + veredito
"""
from __future__ import annotations

import sys
import time

import numpy as np
import pandas as pd
import requests

from comum import CLEAN, EDA, RAW, mapa_uf_subsistema, setup_logging
from h1_carga_residual import FEATURE as FEATURE_H1, comparar
from modelagem_probabilistica import dados, walk_forward_aci

log = setup_logging("h2_clima_previsto")
URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
MODELO, INI, FIM = "ecmwf_ifs025", "2024-04-01", "2026-08-31"
VARS = ["wind_speed_100m_previous_day2", "shortwave_radiation_previous_day2"]
PASTA = RAW / "openmeteo_previous_runs"
CORTE_OPERACAO = pd.Timestamp("2024-12-31")
COBERTURA = 0.80
CAPITAIS = {"BA": (-12.97, -38.51), "SE": (-10.91, -37.07), "AL": (-9.67, -35.74), "PE": (-8.05, -34.88),
            "PB": (-7.12, -34.86), "RN": (-5.79, -35.21), "CE": (-3.73, -38.52), "PI": (-5.09, -42.80)}
EXTRA = {"EOL": ("prev_vento100_ne_ms", "prev_ghi_gd_ne_wm2"),
         "UFV": ("prev_ghi_ufv_ne_wm2", "prev_vento100_ne_ms", "prev_ghi_gd_ne_wm2")}


# =========================================================================== pontos

def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.str.replace(".", "", regex=False).str.replace(",", "."), errors="coerce")


def celulas(tipo: str) -> pd.DataFrame:
    s = pd.read_csv(RAW / "aneel_siga" / "siga-empreendimentos-geracao.csv", sep=";", dtype=str, encoding="utf-8")
    s["kw"], s["lat"], s["lon"] = _num(s.MdaPotenciaFiscalizadaKw), _num(s.NumCoordNEmpreendimento), _num(s.NumCoordEEmpreendimento)
    s["op"] = pd.to_datetime(s.DatEntradaOperacao, errors="coerce")
    ok = (s.SigTipoGeracao.eq(tipo) & s.SigUFPrincipal.map(mapa_uf_subsistema()).eq("NE")
          & s.DscFaseUsina.str.startswith("Opera") & (s.op <= CORTE_OPERACAO)
          & s.lat.between(-35, 6) & s.lon.between(-75, -30) & (s.lat != 0) & (s.lon != 0))
    x = s[ok]
    g = (x.assign(lat=(x.lat / 0.25).round() * 0.25, lon=(x.lon / 0.25).round() * 0.25)
         .groupby(["lat", "lon"]).kw.sum().sort_values(ascending=False).reset_index())
    k = int((g.kw.cumsum() / g.kw.sum() < COBERTURA).sum()) + 1
    sel = g.head(k).assign(peso=lambda d: d.kw / d.kw.sum(), grupo=tipo)
    log.info("%s NE: %d usinas válidas (%d excluídas por coordenada), %.1f GW, %d células; %d cobrem %.1f%%",
             tipo, ok.sum(), int((s.SigTipoGeracao.eq(tipo) & s.SigUFPrincipal.map(mapa_uf_subsistema()).eq("NE")
                                  & s.DscFaseUsina.str.startswith("Opera") & (s.op <= CORTE_OPERACAO) & ~ok).sum()),
             g.kw.sum() / 1e6, len(g), k, 100 * g.kw.head(k).sum() / g.kw.sum())
    return sel[["grupo", "lat", "lon", "peso"]]


def pontos_gd() -> pd.DataFrame:
    g = pd.read_parquet(RAW / "aneel_gd" / "empreendimento-geracao-distribuida.parquet",
                        columns=["SigUF", "SigTipoGeracao", "MdaPotenciaInstaladaKW"])
    g = g[g.SigUF.isin(CAPITAIS.keys()) & g.SigTipoGeracao.astype(str).str.upper().str.startswith("UFV")]
    kw = pd.to_numeric(g.MdaPotenciaInstaladaKW.astype(str).str.replace(",", "."), errors="coerce").groupby(g.SigUF).sum()
    p = pd.DataFrame([{"grupo": "GD", "uf": uf, "lat": la, "lon": lo, "peso": kw.get(uf, 0.0)} for uf, (la, lo) in CAPITAIS.items()])
    p["peso"] /= p.peso.sum()
    log.info("GD NE: pesos por UF %s", p.set_index("uf").peso.round(3).to_dict())
    return p[["grupo", "lat", "lon", "peso"]]


def pontos() -> pd.DataFrame:
    p = pd.concat([celulas("EOL"), celulas("UFV"), pontos_gd()], ignore_index=True)
    p.to_csv(PASTA / "pontos.csv", index=False)
    return p


# =========================================================================== API

def baixar() -> int:
    PASTA.mkdir(parents=True, exist_ok=True)
    p = pontos()
    uniq = p[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
    sess = requests.Session()
    for i, r in uniq.iterrows():
        f = PASTA / f"p_{r.lat:+.2f}_{r.lon:+.2f}.parquet"
        if f.exists():
            continue
        for tent in range(6):
            resp = sess.get(URL, params={"latitude": r.lat, "longitude": r.lon, "hourly": ",".join(VARS),
                                         "models": MODELO, "start_date": INI, "end_date": FIM,
                                         "timezone": "America/Sao_Paulo", "wind_speed_unit": "ms"}, timeout=120)
            if resp.status_code == 429:
                log.warning("limite da API (429): pausa de %d s", 60 * (tent + 1))
                time.sleep(60 * (tent + 1))
                continue
            resp.raise_for_status()
            h = resp.json()["hourly"]
            pd.DataFrame({"time": pd.to_datetime(h["time"]), "vento": h[VARS[0]], "ghi": h[VARS[1]]}).to_parquet(f, index=False)
            break
        else:
            raise RuntimeError(f"API falhou em {r.lat},{r.lon}")
        log.info("ponto %d/%d (%+.2f, %+.2f) salvo", i + 1, len(uniq), r.lat, r.lon)
        time.sleep(6)
    return 0


# =========================================================================== features

def montar_features() -> pd.DataFrame:
    p = pd.read_csv(PASTA / "pontos.csv")
    series = {}
    for (la, lo), _ in p.groupby(["lat", "lon"]):
        h = pd.read_parquet(PASTA / f"p_{la:+.2f}_{lo:+.2f}.parquet")
        h["data"] = h.time.dt.normalize()
        d = h.groupby("data").agg(vento=("vento", "mean"), ghi=("ghi", "mean"),
                                  nulos=("vento", lambda s: s.isna().sum()), nulos_g=("ghi", lambda s: s.isna().sum()),
                                  n=("vento", "size"))
        ok = (d.nulos == 0) & (d.nulos_g == 0) & (d.n == 24)
        series[(la, lo)] = d[["vento", "ghi"]].where(ok, axis=0)

    def agregado(grupo: str, var: str) -> pd.Series:
        g = p[p.grupo == grupo]
        M = pd.concat({(r.lat, r.lon): series[(r.lat, r.lon)][var] * r.peso for r in g.itertuples()}, axis=1)
        return M.sum(axis=1, min_count=len(g))  # qualquer ponto ausente no dia -> NaN

    f = pd.DataFrame({"prev_vento100_ne_ms": agregado("EOL", "vento"), "prev_ghi_ufv_ne_wm2": agregado("UFV", "ghi"),
                      "prev_ghi_gd_ne_wm2": agregado("GD", "ghi")})
    f.index.name = "data"
    f = f.reset_index()
    log.info("features H2: %s a %s; dias completos por feature: %s", f.data.min().date(), f.data.max().date(),
             f.drop(columns="data").notna().sum().to_dict())
    f.to_parquet(CLEAN / "feature_clima_previsto_ne.parquet", index=False)
    return f


# =========================================================================== main

def main() -> int:
    f = montar_features()
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE_H1]]
    res = []
    for fonte in ("EOL", "UFV"):
        d = dados(fonte, "NE").merge(h1, on="data", how="left").merge(f, on="data", how="left")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE_H1,), tag="H2_0")
        walk_forward_aci(d, fonte, "NE", extra=(FEATURE_H1,) + EXTRA[fonte], tag="H2")
        r0 = pd.read_parquet(EDA / f"prob_wf_aci_H2_0_{fonte}_NE.parquet")
        r1 = pd.read_parquet(EDA / f"prob_wf_aci_H2_{fonte}_NE.parquet")
        base = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet")  # baseline oficial (H0 + H1)
        assert len(base) == len(r0) and np.allclose(base[["q50", "lo", "hi"]], r0[["q50", "lo", "hi"]]), \
            "H0 da H2 não reproduz a baseline oficial"
        r0["feat"] = r0.data.map(f.set_index("data")[EXTRA[fonte][0]])
        r1["feat"] = r0.feat
        res.append(comparar(fonte, r0, r1))
    R = pd.DataFrame(res)
    R.to_csv(EDA / "h2_veredito.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("H2 VEREDITO (critérios pré-registrados, idênticos à H1):\n%s", R.T.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(baixar() if "--baixar" in sys.argv else main())
