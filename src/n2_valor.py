"""N2 (plano pós-auditoria): quanto vale, em reais, prever o ENE na véspera? (C10; perguntas 2, 3, 25, 68). EXPLORATÓRIO.

Desenho fixado antes de rodar (15/10/2026):
  Premissa de mercado: o PLD horário é calculado na véspera (DESSEM) e a energia não entregue é liquidada a esse
  preço. Prever o corte NÃO muda o preço pago; o valor da previsão só pode vir de decisões operacionais. Por isso:

  1. DINHEIRO EM JOGO (limite superior do valor): carteira de 500 MW (eólica NE; solar NE à parte) com a mesma taxa
     de ENE do NE em cada meia hora (rateio proporcional, NT 0022). Custo do ENE = Σ energia cortada × PLD horário
     do NE. Comparado com o mesmo volume ao PLD médio diurno, para medir quanto o ENE coincide com preço baixo.
     A Lei 15.269/2025 não compensa o ENE: o custo inteiro fica com o gerador.

  2. VALOR DE UMA DECISÃO (manutenção oportunista com aviso de um dia): a carteira precisa de 2 "dias de manutenção"
     por mês (10% da capacidade parada o dia inteiro). Parar num dia com taxa de corte r economiza r × energia da
     manutenção (ela seria cortada de qualquer forma), valorada ao PLD médio diurno do dia.
     Política com um sinal S (previsão da taxa de D feita em D−1): faz manutenção amanhã se S_D ≥ limiar, com
     limiar = quantil 1 − 2/30 de S nos 180 dias anteriores; no máximo 2 por mês; se faltarem dias no fim do mês, a
     cota é completada nos últimos dias. Sinais: v2.0 (mediana), ONS escalado (adversário da janela prospectiva),
     calendário (domingos e feriados primeiro, sem previsão) e oráculo (taxa real, limite superior).
     Valor reportado = economia anual da política − economia média de dias sorteados, para 500 MW.
  Janela: 2025-01-01 a 2026-08-31 (v2.0 do walk-forward oficial) e set–out/2026 (hold-out da A1), safra mais recente.

Uso:
  .venv/bin/python src/n2_valor.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "holdout_2026-10" / "clean"
RAW = ROOT / "holdout_2026-10" / "raw"
SAIDA = ROOT / "data_clean" / "eda"
MW = 500.0
JANELA = (pd.Timestamp("2025-01-01"), pd.Timestamp("2026-10-13"))
COTA, FRAC_MANUT = 2, 0.10


def pld_ne() -> pd.DataFrame:
    p = pd.read_parquet(RAW / "macro" / "pld_horario" / "pld_horario_submercado.parquet")
    p = p[p.SUBMERCADO.str.strip().str.upper() == "NORDESTE"].copy()
    p["pld"] = pd.to_numeric(p.PLD.astype(str).str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
                             if p.PLD.astype(str).str.contains(",").any() else p.PLD, errors="coerce")
    ini = pd.to_datetime(p.MES_REFERENCIA.astype(str), format="%Y%m")
    p["hora"] = ini + pd.to_timedelta(p.PERIODO_COMERCIALIZACAO.astype(int) - 1, unit="h")
    return p[["hora", "pld"]].dropna()


def dinheiro_em_jogo(pld: pd.DataFrame) -> pd.DataFrame:
    c = pd.read_parquet(CLEAN / "curtailment_semihorario.parquet",
                        columns=["fonte", "id_subsistema", "din_instante", "gnra_ene_mwmed", "potencial_mwmed"])
    c = c[c.id_subsistema == "NE"].copy()
    c["hora"] = c.din_instante.dt.floor("h")
    cap = pd.read_parquet(CLEAN / "capacidade_diaria.parquet").query("id_subsistema == 'NE'")[["fonte", "data", "cap_regra_ons_mw"]]
    c["data"] = c.din_instante.dt.normalize()
    c = c.merge(cap, on=["fonte", "data"], how="left")
    c["corte_mwh_carteira"] = c.gnra_ene_mwmed * 0.5 * MW / c.cap_regra_ons_mw  # mesma taxa, escala de 500 MW
    c["pot_mwh_carteira"] = c.potencial_mwmed * 0.5 * MW / c.cap_regra_ons_mw
    c = c.merge(pld, on="hora", how="inner")
    diurno = pld[pld.hora.dt.hour.between(7, 17)]
    pld_diurno = diurno.groupby(diurno.hora.dt.year).pld.mean()
    linhas = []
    for (f, ano), g in c.groupby(["fonte", c.din_instante.dt.year]):
        if ano < 2025:
            continue
        corte = g.corte_mwh_carteira.sum()
        custo = (g.corte_mwh_carteira * g.pld).sum()
        piso = pld[pld.hora.dt.year == ano].pld.min()
        linhas.append({"fonte": f, "ano": ano, "meses": g.din_instante.dt.to_period("M").nunique(),
                       "corte_mwh": corte, "corte_pct_potencial": corte / g.pot_mwh_carteira.sum(),
                       "custo_pld_horario_rs": custo, "pld_medio_no_corte": custo / corte if corte else np.nan,
                       "pld_medio_diurno": float(pld_diurno.get(ano, np.nan)), "pld_piso": piso,
                       "frac_corte_com_pld_no_piso": float(g.corte_mwh_carteira[g.pld <= piso + 0.01].sum() / corte) if corte else np.nan})
    return pd.DataFrame(linhas)


def politica(d: pd.DataFrame, sinal: str) -> float:
    """Economia total (R$) de uma política de limiar online com cota mensal."""
    d = d.sort_values("data").reset_index(drop=True)
    hist = d[sinal].shift(1)  # o limiar só usa sinais de dias anteriores
    lim = hist.rolling(180, min_periods=60).quantile(1 - COTA / 30)
    econ, feitos = 0.0, {}
    for i, r in d.iterrows():
        m = r.data.to_period("M")
        n = feitos.get(m, 0)
        if n >= COTA:
            continue
        restantes = (r.data + pd.offsets.MonthEnd(0) - r.data).days + 1
        if (pd.notna(lim[i]) and r[sinal] >= lim[i]) or restantes <= COTA - n:
            econ += r.y * r.e_manut * r.pld_dia
            feitos[m] = n + 1
    return econ


def valor_decisao(pld: pd.DataFrame) -> pd.DataFrame:
    alvo = pd.read_parquet(CLEAN / "modelagem" / "alvo_diario.parquet").query("id_subsistema == 'NE'")
    cap = pd.read_parquet(CLEAN / "capacidade_diaria.parquet").query("id_subsistema == 'NE'")[["fonte", "data", "cap_regra_ons_mw"]]
    fer = pd.read_parquet(CLEAN / "feriados_diario.parquet") if (CLEAN / "feriados_diario.parquet").exists() else None
    diurno = pld[pld.hora.dt.hour.between(7, 17)]
    pld_dia = diurno.groupby(diurno.hora.dt.normalize()).pld.mean().rename("pld_dia").rename_axis("data").reset_index()
    p1 = pd.read_parquet(CLEAN / "feature_taxa_ons_v2.parquet")[["data", "fonte", "taxa_ons_v2"]]
    linhas = []
    for f in ("EOL", "UFV"):
        v2 = pd.concat([pd.read_parquet(ROOT / "data_clean" / "eda" / f"prob_wf_aci_H1_{f}_NE.parquet")[["data", "q50"]],
                        pd.read_parquet(CLEAN / "eda" / f"prob_wf_aci_A1_{f}_NE.parquet").query("data >= '2026-09-01'")[["data", "q50"]]])
        d = (alvo[alvo.fonte == f][["data", "y_taxa_ene", "potencial_mwh"]].rename(columns={"y_taxa_ene": "y"})
             .merge(cap[cap.fonte == f][["data", "cap_regra_ons_mw"]].drop_duplicates("data"), on="data")
             .merge(v2.rename(columns={"q50": "v2"}), on="data", how="left")
             .merge(p1[p1.fonte == f][["data", "taxa_ons_v2"]], on="data", how="left")
             .merge(pld_dia, on="data", how="inner").sort_values("data").reset_index(drop=True))
        # ONS escalado (adversário): escala acumulada até D−2
        d["ons_esc"] = d.taxa_ons_v2 * (d.y.shift(2).where(d.taxa_ons_v2.shift(2).notna()).expanding(30).sum()
                                        / d.taxa_ons_v2.shift(2).expanding(30).sum())
        dow = d.data.dt.dayofweek
        d["calendario"] = (dow == 6).astype(float) + (dow == 5).astype(float) * 0.5
        if fer is not None and "feriado_nacional" in fer.columns:
            d = d.merge(fer[fer.id_subsistema == "NE"][["data", "feriado_nacional"]].drop_duplicates("data"), on="data", how="left")
            d["calendario"] += d.feriado_nacional.fillna(0).astype(float)
        d["oraculo"] = d.y
        d["e_manut"] = FRAC_MANUT * d.potencial_mwh * MW / d.cap_regra_ons_mw
        d = (d[d.data.between(*JANELA)].dropna(subset=["v2", "ons_esc", "y", "pld_dia"])
             .drop_duplicates("data").reset_index(drop=True))
        assert d.data.is_unique
        anos = ((d.data.max() - d.data.min()).days + 1) / 365.25
        aleatorio = COTA * 12 * float((d.y * d.e_manut * d.pld_dia).mean())  # economia média anual de dias sorteados
        for s in ("oraculo", "v2", "ons_esc", "calendario"):
            econ = politica(d, s) / anos
            linhas.append({"fonte": f, "sinal": s, "dias": len(d), "economia_rs_ano": econ,
                           "ganho_sobre_sorteio_rs_ano": econ - aleatorio, "sorteio_rs_ano": aleatorio})
    return pd.DataFrame(linhas)


def main() -> int:
    pld = pld_ne()
    a = dinheiro_em_jogo(pld)
    b = valor_decisao(pld)
    a.to_csv(SAIDA / "n2_dinheiro_em_jogo.csv", index=False)
    b.to_csv(SAIDA / "n2_valor_decisao.csv", index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.float_format", lambda v: f"{v:,.3f}")
    print("1. DINHEIRO EM JOGO (500 MW, mesma taxa de ENE do NE):\n", a.to_string(index=False))
    print("\n2. MANUTENÇÃO OPORTUNISTA (2 dias/mês, 10% da carteira):\n", b.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
