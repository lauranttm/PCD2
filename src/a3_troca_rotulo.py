"""A3 (plano pós-auditoria): datar a troca de rótulo entre ENE e os outros motivos de corte (C1).

Pergunta: a "quebra de 2025" no ENE é física (mais sobreoferta), de rótulo (o ONS passou a classificar como ENE
o que antes era confiabilidade/indisponibilidade) ou mista?

Lógica da identificação, fixada antes de rodar:
  * séries semanais no NE, por fonte: taxa total (ENE + CNF + REL, % do potencial), taxa ENE e fração ENE/total;
  * troca de RÓTULO pura  -> a fração ENE/total quebra e a taxa total NÃO quebra na mesma data (IC sobreposto);
  * mudança FÍSICA pura    -> a taxa total quebra e a fração não quebra;
  * MISTA                  -> as duas quebram na mesma data.
Métodos: Bai-Perron (média por partes, programação dinâmica exata, segmento mínimo de 8 semanas, até 5 quebras,
número escolhido por BIC), IC 95% das datas por block bootstrap dos resíduos (blocos de 4 semanas, 500 réplicas,
número de quebras fixo) e teste OLS-CUSUM de estabilidade (statsmodels). As datas são cruzadas com os marcos
regulatórios e de rede. Análise DESCRITIVA (sem decisão de modelo), sobre a safra de dados do hold-out
(holdout_2026-10/, até 13/10/2026), que é a mais recente.
Também mede, desde set/2025 (quando o texto dsc_restricao passa a existir), a fração da energia cortada que cita
uma intervenção (SGI), por motivo: isso diz se o SGI explica o corte quando o alvo é o total.

Uso:
  .venv/bin/python src/a3_troca_rotulo.py
"""
from __future__ import annotations

import glob
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.stats.diagnostic import breaks_cusumolsresid

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "holdout_2026-10" / "clean"
RAW = ROOT / "holdout_2026-10" / "raw"
SAIDA = ROOT / "data_clean" / "eda"
H_MIN, M_MAX, BLOCO, N_BOOT = 8, 5, 4, 500
MARCOS = {
    "apagão de 15/08/2023 e corte dos limites de exportação": "2023-08-15",
    "limite NE elevado para 10,8 GW": "2023-09-27",
    "SEPs +1.000 MW de intercâmbio NE (anúncio)": "2025-04-28",
    "NT-ONS DOP 0022/2025 (gestão de excedentes)": "2025-08-19",
    "texto dsc_restricao passa a existir": "2025-09-01",
    "Lei 15.269/2025 (compensação só CNF/REL)": "2025-11-25",
    "Portaria MME 140/2026": "2026-07-21",
}


def semanal() -> pd.DataFrame:
    s = pd.read_parquet(CLEAN / "curtailment_semihorario.parquet",
                        columns=["fonte", "id_subsistema", "din_instante", "gnra_ene_mwmed", "gnra_cnf_mwmed",
                                 "gnra_rel_mwmed", "potencial_mwmed"])
    s = s[s.id_subsistema == "NE"]
    s["semana"] = s.din_instante.dt.to_period("W-SUN").dt.start_time
    g = s.groupby(["fonte", "semana"])[["gnra_ene_mwmed", "gnra_cnf_mwmed", "gnra_rel_mwmed", "potencial_mwmed"]].sum()
    n = s.groupby(["fonte", "semana"]).size()
    g = g[n >= 7 * 48 * 0.9]  # só semanas completas (uma linha por meia hora)
    tot = g[["gnra_ene_mwmed", "gnra_cnf_mwmed", "gnra_rel_mwmed"]].sum(axis=1)
    out = pd.DataFrame({"taxa_total": tot / g.potencial_mwmed, "taxa_ene": g.gnra_ene_mwmed / g.potencial_mwmed,
                        "frac_ene": (g.gnra_ene_mwmed / tot).where(tot / g.potencial_mwmed > 0.005)})
    return out.reset_index()


def dp_quebras(y: np.ndarray, m_max: int, h: int) -> dict[int, tuple[float, list[int]]]:
    """Bai-Perron por programação dinâmica (vetorizada): para cada m, as quebras que minimizam a SSR."""
    n = len(y)
    cs, cs2 = np.concatenate([[0], np.cumsum(y)]), np.concatenate([[0], np.cumsum(y ** 2)])
    idx = np.arange(n + 1)

    def ssr(i, j):  # segmento [i, j), i vetor
        return cs2[j] - cs2[i] - (cs[j] - cs[i]) ** 2 / (j - i)

    custo = np.full(n + 1, np.inf)
    custo[h:] = ssr(np.zeros(n + 1 - h, dtype=int), idx[h:])
    caminhos = {0: {j: [] for j in range(h, n + 1)}}
    res = {0: (custo[n], [])}
    for m in range(1, m_max + 1):
        novo, cam = np.full(n + 1, np.inf), {}
        for j in range((m + 1) * h, n + 1):
            k = np.arange(m * h, j - h + 1)
            v = custo[k] + ssr(k, np.full(len(k), j))
            if len(v) and np.isfinite(v).any():
                b = int(k[np.argmin(v)])
                novo[j], cam[j] = v.min(), caminhos[m - 1][b] + [b]
        custo, caminhos[m] = novo, cam
        if n in cam:
            res[m] = (custo[n], cam[n])
    return res


def ajustar(y: np.ndarray) -> tuple[int, list[int], dict]:
    res = dp_quebras(y, M_MAX, H_MIN)
    n = len(y)
    bic = {m: n * np.log(s / n) + (2 * m + 1) * np.log(n) for m, (s, _) in res.items()}
    m = min(bic, key=bic.get)
    return m, res[m][1], bic


def ic_bootstrap(y: np.ndarray, quebras: list[int]) -> list[tuple[int, int]]:
    if not quebras:
        return []
    lim = [0] + quebras + [len(y)]
    media = np.concatenate([np.full(b - a, y[a:b].mean()) for a, b in zip(lim[:-1], lim[1:])])
    resid = y - media
    rng = np.random.default_rng(0)
    n, k = len(y), int(np.ceil(len(y) / BLOCO))
    datas = []
    for _ in range(N_BOOT):
        ini = rng.integers(0, n - BLOCO + 1, k)
        r = np.concatenate([resid[s:s + BLOCO] for s in ini])[:n]
        res = dp_quebras(media + r, len(quebras), H_MIN)
        if len(quebras) in res:
            datas.append(res[len(quebras)][1])
    d = np.array(datas)
    return [(int(np.quantile(d[:, i], 0.025)), int(np.quantile(d[:, i], 0.975))) for i in range(len(quebras))]


def quebras_serie(df: pd.DataFrame, fonte: str, col: str) -> tuple[list[dict], dict]:
    s = df[(df.fonte == fonte)].dropna(subset=[col]).reset_index(drop=True)
    y = s[col].to_numpy()
    m, qb, bic = ajustar(y)
    ics = ic_bootstrap(y, qb)
    lim = [0] + qb + [len(y)]
    linhas = []
    for i, (q, (lo, hi)) in enumerate(zip(qb, ics)):
        linhas.append({"fonte": fonte, "serie": col, "quebra": i + 1, "data": s.semana[q].date(),
                       "ic95_ini": s.semana[lo].date(), "ic95_fim": s.semana[min(hi, len(s) - 1)].date(),
                       "media_antes": y[lim[i]:q].mean(), "media_depois": y[q:lim[i + 2]].mean()})
    cus = breaks_cusumolsresid(y - y.mean(), ddof=1)
    return linhas, {"fonte": fonte, "serie": col, "n_semanas": len(y), "n_quebras_bic": m,
                    "cusum_stat": float(cus[0]), "cusum_p": float(cus[1])}


def sgi_mensal() -> pd.DataFrame:
    """Desde set/2025: fração da energia cortada (proxy max(ref − ger, 0) onde limitada não é nula) que cita SGI."""
    partes = []
    for fonte, pasta in (("EOL", "restricao_coff_eolica"), ("UFV", "Dados_Restricao_Operação_ConstrainedOff_Usinas_Fotovoltaicas")):
        for f in sorted(glob.glob(str(RAW / pasta / "*.parquet"))):
            if f[-15:-8] < "2025_09":
                continue
            t = pd.read_parquet(f, columns=["id_subsistema", "din_instante", "val_geracao", "val_geracaolimitada",
                                            "val_geracaoreferencia", "cod_razaorestricao", "dsc_restricao"])
            t = t[(t.id_subsistema == "NE") & t.val_geracaolimitada.notna()]
            t["e"] = (pd.to_numeric(t.val_geracaoreferencia, errors="coerce")
                      - pd.to_numeric(t.val_geracao, errors="coerce")).clip(lower=0) * 0.5
            t["sgi"] = t.dsc_restricao.astype(str).str.contains(r"\bsgi\b|interven", case=False, regex=True)
            t["fonte"], t["mes"] = fonte, pd.to_datetime(t.din_instante).dt.to_period("M").astype(str)
            partes.append(t[["fonte", "mes", "cod_razaorestricao", "e", "sgi"]])
    d = pd.concat(partes)
    g = d.groupby(["fonte", "cod_razaorestricao"]).apply(
        lambda x: pd.Series({"gwh": x.e.sum() / 1e3, "frac_cita_sgi": x.e[x.sgi].sum() / x.e.sum()}), include_groups=False)
    tot = d.groupby("fonte").apply(lambda x: x.e[x.sgi].sum() / x.e.sum(), include_groups=False).rename("frac_total_cita_sgi")
    return g.reset_index().merge(tot.reset_index(), on="fonte")


def main() -> int:
    df = semanal()
    qs, cs = [], []
    for fonte in ("EOL", "UFV"):
        for col in ("taxa_total", "taxa_ene", "frac_ene"):
            q, c = quebras_serie(df, fonte, col)
            qs += q
            cs.append(c)
    Q, C = pd.DataFrame(qs), pd.DataFrame(cs)
    marcos = pd.Series({k: pd.Timestamp(v) for k, v in MARCOS.items()})
    Q["marco_dentro_ic"] = [", ".join(k for k, v in marcos.items() if pd.Timestamp(a) <= v <= pd.Timestamp(b) + pd.Timedelta(days=6))
                            for a, b in zip(Q.ic95_ini, Q.ic95_fim)]
    S = sgi_mensal()
    Q.to_csv(SAIDA / "a3_quebras.csv", index=False)
    C.to_csv(SAIDA / "a3_cusum.csv", index=False)
    S.to_csv(SAIDA / "a3_sgi.csv", index=False)
    df.to_csv(SAIDA / "a3_series_semanais.csv", index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 80)
    print("QUEBRAS (Bai-Perron, BIC):\n", Q.round(4).to_string(index=False))
    print("\nCUSUM:\n", C.round(4).to_string(index=False))
    print("\nSGI (desde set/2025):\n", S.round(3).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
