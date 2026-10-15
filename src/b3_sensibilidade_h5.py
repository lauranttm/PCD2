"""B3, parte 2: mapeamento corrigido (v2) e sensibilidade das conclusões da H5 (exploratório).

Mapeamento v2: subsistema pelo NOME (PDO público ou dataset de restrição, casado dentro da mesma fonte; ver
b3_universo_ons.py) quando houver casamento; senão, o da H5 (correlação). A fonte não muda (perfil noturno).
Sensibilidade, na safra do backtest e na janela da H5 (2025-01 a 2026-08), nas mesmas datas da H5:
  * B0 v1 × B0 v2 (taxa_ons bruta com o mapeamento antigo e o corrigido);
  * B0 v2 escalado (razão de médias em janela expansível, gap de 2 d);
  * B1 v2 (mesmo método da H5);
  * contra o M0 (v2.0 oficial, prob_wf_aci_H1_*), que não depende do mapeamento.

Uso (depois de b3_universo_ons.py no estado do hold-out):
  .venv/bin/python src/b3_sensibilidade_h5.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from comum import CLEAN, EDA, RAW, setup_logging
from h1_carga_residual import dm
from h5_ons_vs_modelo import walk_forward_b1

log = setup_logging("b3_sensibilidade_h5")
JANELA = (pd.Timestamp("2025-01-01"), pd.Timestamp("2026-08-31"))
CAS = CLEAN.parent / "holdout_2026-10" / "clean" / "eda" / "b3_casamento_pdp_pdo.csv"


def mapa_v2() -> pd.DataFrame:
    v1 = pd.read_parquet(CLEAN / "modelagem" / "h5_mapa_usinas_pdp.parquet")
    c = pd.read_csv(CAS)[["cod_usinapdp", "casou", "sub_pdo"]]
    m = v1.merge(c, on="cod_usinapdp", how="left")
    m["id_subsistema_v1"] = m.id_subsistema
    m["id_subsistema"] = m.sub_pdo.where(m.casou.fillna(False).astype(bool), m.id_subsistema)
    m["origem_sub"] = np.where(m.casou.fillna(False).astype(bool), "nome", "correlacao")
    m = m.drop(columns=["casou", "sub_pdo"])
    m.to_parquet(CLEAN / "modelagem" / "h5_mapa_usinas_pdp_v2.parquet", index=False)
    mud = m[m.id_subsistema != m.id_subsistema_v1]
    log.info("mapa v2: %d códigos mudaram de subsistema (%.1f%% da energia dos meses de amostra)\n%s", len(mud),
             100 * mud.prev_mwh.sum() / m.prev_mwh.sum(),
             mud.groupby(["fonte", "id_subsistema_v1", "id_subsistema"]).prev_mwh.sum().div(1e3).round(0).to_string())
    return m


def taxa_ons(mapa: pd.DataFrame) -> pd.DataFrame:
    arqs = sorted((RAW / "programacao_x_previsao").glob("PROGRAMACAO_X_PREVISAO_*.parquet"))
    p = pd.concat([pd.read_parquet(f, columns=["dat_programacao", "cod_usinapdp", "val_previsao", "val_programado"])
                   for f in arqs], ignore_index=True)
    p["cod_usinapdp"] = p.cod_usinapdp.str.strip()
    for c in ("val_previsao", "val_programado"):
        p[c] = pd.to_numeric(p[c], errors="coerce")
    p["data"] = pd.to_datetime(p.dat_programacao.astype(str), format="%Y%m%d")
    p["corte"] = (p.val_previsao - p.val_programado).clip(lower=0)
    p = p.merge(mapa[["cod_usinapdp", "fonte", "id_subsistema"]], on="cod_usinapdp")
    g = p[p.id_subsistema == "NE"].groupby(["data", "fonte"]).agg(prev=("val_previsao", "sum"), corte=("corte", "sum")).reset_index()
    g["taxa_ons"] = g.corte / g.prev
    return g


def main() -> int:
    m2 = mapa_v2()
    m1 = pd.read_parquet(CLEAN / "modelagem" / "h5_mapa_usinas_pdp.parquet")
    t1, t2 = taxa_ons(m1), taxa_ons(m2)
    alvo = pd.read_parquet(CLEAN / "modelagem" / "alvo_diario.parquet").query("id_subsistema == 'NE'")
    linhas = []
    for fonte in ("EOL", "UFV"):
        m0 = pd.read_parquet(EDA / f"prob_wf_aci_H1_{fonte}_NE.parquet")
        a = alvo[alvo.fonte == fonte][["data", "y_taxa_ene", "w_exposicao", "potencial_mwh"]]
        r = {}
        for nome, t in (("v1", t1), ("v2", t2)):
            tt = t[t.fonte == fonte][["data", "taxa_ons", "prev"]]
            r[nome] = tt
        d = a.merge(r["v2"], on="data").sort_values("data").reset_index(drop=True)
        d["razao_prev_pot"] = d.prev * 0.5 / d.potencial_mwh
        emis = pd.DatetimeIndex(m0.data[(m0.data - m0.data.iloc[0]).dt.days % 7 == 0])
        b1v2 = walk_forward_b1(d.drop(columns=["prev", "razao_prev_pot"]), emis)
        d["esc"] = d.y_taxa_ene.shift(2).expanding(30).sum() / d.taxa_ons.shift(2).expanding(30).sum()
        x = (m0[["data", "y", "w", "q50"]]
             .merge(r["v1"][["data", "taxa_ons"]].rename(columns={"taxa_ons": "B0_v1"}), on="data")
             .merge(d[["data", "taxa_ons", "esc", "razao_prev_pot"]].rename(columns={"taxa_ons": "B0_v2"}), on="data")
             .merge(b1v2[["data", "q50"]].rename(columns={"q50": "B1_v2"}), on="data"))
        x["B0_v2_escalado"] = x.B0_v2 * x.esc
        x = x[x.data.between(*JANELA)].dropna()
        w = x.w.values
        mae = {k: float(np.average(np.abs(x.y - x[k]), weights=w)) for k in ("q50", "B0_v1", "B0_v2", "B0_v2_escalado", "B1_v2")}
        lin = {"fonte": fonte, "n_dias": len(x), "razao_prev_pot_v2_mediana": float(x.razao_prev_pot.median()),
               **{f"mae_{'M0' if k == 'q50' else k}": v for k, v in mae.items()}}
        for ref in ("B0_v2", "B0_v2_escalado", "B1_v2"):
            dif, t, p = dm(np.abs(x.y - x.q50).values * w, np.abs(x.y - x[ref]).values * w, w.mean())
            lin |= {f"dm_t_M0_vs_{ref}": t, f"dm_p_M0_vs_{ref}": p}
        linhas.append(lin)
    R = pd.DataFrame(linhas)
    R.to_csv(EDA / "b3_sensibilidade_h5.csv", index=False)
    pd.set_option("display.width", 250)
    log.info("SENSIBILIDADE DA H5 AO MAPEAMENTO (exploratório):\n%s", R.round(4).set_index("fonte").T.to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
