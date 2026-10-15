"""F2 (plano pós-auditoria): a queda da confiabilidade em 2026 é alívio real da rede ou troca de rótulo? (exploratório)

Regra de leitura fixada antes de rodar (15/10/2026):
  * ALÍVIO REAL   → o teto de exportação do NE (p99 da exportação líquida nas horas de corte, 10h–15h) SOBE na mesma
                    estação de 2025 para 2026, e nas horas classificadas só como ENE a exportação fica ABAIXO do teto
                    (fração saturada ≤ 25%): sobra rede, falta carga.
  * TROCA DE RÓTULO → o teto NÃO sobe (variação < 5%) e nas horas só-ENE a exportação está colada no teto
                    (fração saturada ≥ 50%): o gargalo físico ainda é a rede, mas o motivo registrado é ENE.
  * Fora dessas faixas: MISTO / indeterminado.
Saturação = exportação ≥ 95% do teto do semestre. Hora classificada pelo corte de EOL + UFV do NE:
  "só ENE", "só confiabilidade/indisponibilidade", "ambos", "sem corte".
Fonte: balanço horário (intercâmbio líquido > 0 = exportação) e restrição semi-horária, safra do hold-out (até 13/10/2026).

Uso:
  .venv/bin/python src/f2_exportacao.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "holdout_2026-10" / "clean"
SAIDA = ROOT / "data_clean" / "eda"


def main() -> int:
    b = pd.read_parquet(CLEAN / "balanco_horario.parquet", columns=["id_subsistema", "din_instante", "intercambio_liquido_mwmed"])
    b = b[b.id_subsistema == "NE"].rename(columns={"intercambio_liquido_mwmed": "export_mw"})
    c = pd.read_parquet(CLEAN / "curtailment_semihorario.parquet",
                        columns=["id_subsistema", "din_instante", "gnra_ene_mwmed", "gnra_cnf_mwmed", "gnra_rel_mwmed"])
    c = c[c.id_subsistema == "NE"]
    c["hora"] = c.din_instante.dt.floor("h")
    h = c.groupby("hora")[["gnra_ene_mwmed", "gnra_cnf_mwmed", "gnra_rel_mwmed"]].sum().reset_index()
    h["outros"] = h.gnra_cnf_mwmed + h.gnra_rel_mwmed
    lim = 10.0  # MW médios: abaixo disso a hora conta como "sem corte" daquele motivo
    h["tipo"] = np.select([(h.gnra_ene_mwmed > lim) & (h.outros <= lim), (h.gnra_ene_mwmed <= lim) & (h.outros > lim),
                           (h.gnra_ene_mwmed > lim) & (h.outros > lim)], ["só ENE", "só confiab./indisp.", "ambos"], "sem corte")
    x = b.merge(h[["hora", "tipo", "gnra_ene_mwmed", "outros"]], left_on="din_instante", right_on="hora", how="inner")
    x = x[x.din_instante.dt.hour.between(10, 15)]
    x["sem"] = x.din_instante.dt.year.astype(str) + np.where(x.din_instante.dt.month <= 6, " S1", " S2")
    teto = x.groupby("sem").export_mw.quantile(0.99).rename("teto_p99_mw")
    x = x.merge(teto.reset_index(), on="sem")
    x["saturada"] = x.export_mw >= 0.95 * x.teto_p99_mw
    g = (x.groupby(["sem", "tipo"]).agg(horas=("export_mw", "size"), export_media_mw=("export_mw", "mean"),
                                        frac_saturada=("saturada", "mean")).reset_index())
    tab = g.pivot(index="sem", columns="tipo", values=["horas", "export_media_mw", "frac_saturada"])
    tab.columns = [f"{a}|{b}" for a, b in tab.columns]
    tab = tab.join(teto).round(3)
    tab = tab[tab.index >= "2023 S1"]
    tab.to_csv(SAIDA / "f2_exportacao_semestres.csv")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    cols = ["teto_p99_mw", "horas|só ENE", "horas|só confiab./indisp.", "horas|ambos",
            "export_media_mw|só ENE", "export_media_mw|só confiab./indisp.", "frac_saturada|só ENE", "frac_saturada|só confiab./indisp.",
            "frac_saturada|sem corte"]
    print(tab[[c for c in cols if c in tab.columns]].to_string())
    for a, d in (("2024 S2", "2025 S2"), ("2025 S2", "2026 S2"), ("2025 S1", "2026 S1")):
        if a in tab.index and d in tab.index:
            dt = tab.loc[d, "teto_p99_mw"] / tab.loc[a, "teto_p99_mw"] - 1
            sat = tab.loc[d].get("frac_saturada|só ENE", np.nan)
            leitura = ("ALÍVIO REAL" if dt >= 0.05 and sat <= 0.25 else
                       "TROCA DE RÓTULO" if dt < 0.05 and sat >= 0.50 else "MISTO / indeterminado")
            print(f"{a} → {d}: teto de exportação {dt:+.1%}; saturação nas horas só-ENE em {d} = {sat:.1%} → {leitura}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
