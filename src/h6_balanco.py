"""H6.3: corte mensal do SIN (energético + confiabilidade, eólica + solar) por balanço horário calibrado.

Decisões da usuária (15/10/2026): alvo = corte do SIN como o PEN projeta; método = balanço horário calibrado.
VERSÃO DE DESENVOLVIMENTO: o congelamento (pré-registro + previsão de 2027) será feito em dez/2026, com os dados
até nov/2026; a avaliação, em jan/2028, contra o PEN 2026 mês a mês (congelados/pen2026_premissas.csv).

Modelo, hora a hora no SIN:
  L_h = carga sem MMGD (carga que a geração centralizada precisa atender)
  V_h = potencial eólico + solar centralizado (universo da restrição do ONS)
  piso_h = φ × L_h   (hidrelétrica + térmica que o ONS mantém ligadas; φ calibrado no observado)
  corte_h = clip(V_h + piso_h − L_h, 0, V_h), rateado entre eólica e solar em proporção ao potencial
Calibração: φ tal que o corte total simulado reproduz o corte (ENE + confiabilidade) realizado na janela de
calibração. O ONS usa um mínimo hidráulico fixo de 29,6% da carga global; nas horas de corte de 2024–2026 o piso
observado de hidrelétrica + térmica ficou entre 0,65 e 0,73 da carga sem MMGD.
Projeção de um ano alvo: perfis horários dos anos observados ("anos meteorológicos"), escalados pelas premissas do
PEN (capacidade eólica e solar, MMGD, carga global), e faixa por reamostragem de semanas dentro de cada mês.

Uso:
  .venv/bin/python src/h6_balanco.py --projetar     # projeção PRELIMINAR de 2027 (não vinculante)
  .venv/bin/python src/h6_balanco.py --retroteste   # calibra em 2025, prevê 2026 com as capacidades instaladas de 2026 (só o método)
  .venv/bin/python src/h6_balanco.py --retroteste --completo   # idem, com as premissas disponíveis no fim de 2025 (previsão completa)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "holdout_2026-10" / "clean"
SAIDA = ROOT / "data_clean" / "eda"
N_BOOT = 500
# Previsão de carga do PLAN 2026-2030 (data_raw/ons_documentos/NT_previsao_carga_PLAN_2026-2030.pdf), usada no retroteste.
PLAN_CRESC_2026 = 85067 / 81302
PLAN_CRESC_2025 = 1.016
# Capacidade eólica e solar de 2026 na base PEN/PMO do PAR/PEL 2025 (Fig. 6.2, dez/2025; lida como o nível do fim de 2026).
PARPEL_CAP_2026 = {"EOL": 34800.0, "UFV": 23000.0}


def serie_horaria() -> pd.DataFrame:
    b = pd.read_parquet(CLEAN / "balanco_horario.parquet").groupby("din_instante")[["ger_hidraulica_mwmed", "ger_termica_mwmed"]].sum()
    m = pd.read_parquet(CLEAN / "carga_mmgd_horaria.parquet").groupby("din_instante")[["carga_global_mwmed", "carga_sem_mmgd_mwmed", "mmgd_mwmed"]].sum()
    c = pd.read_parquet(CLEAN / "curtailment_semihorario.parquet",
                        columns=["fonte", "din_instante", "gnra_ene_mwmed", "gnra_cnf_mwmed", "potencial_mwmed"])
    c["h"] = c.din_instante.dt.floor("h")
    p = c.pivot_table(index=["h", "din_instante"], columns="fonte", values=["potencial_mwmed", "gnra_ene_mwmed", "gnra_cnf_mwmed"],
                      aggfunc="sum").groupby("h").mean()
    p.columns = [f"{a}_{b}" for a, b in p.columns]
    x = b.join(m, how="inner").join(p, how="inner")
    x = x[x.index >= "2024-04-01"].fillna(0.0)
    x["L"] = x.carga_sem_mmgd_mwmed
    x["V_EOL"], x["V_UFV"] = x.potencial_mwmed_EOL, x.potencial_mwmed_UFV
    x["real"] = x.gnra_ene_mwmed_EOL + x.gnra_ene_mwmed_UFV + x.gnra_cnf_mwmed_EOL + x.gnra_cnf_mwmed_UFV
    return x


def corte(V_e: np.ndarray, V_u: np.ndarray, L: np.ndarray, phi: float) -> tuple[np.ndarray, np.ndarray]:
    V = V_e + V_u
    c = np.clip(V + phi * L - L, 0, V)
    frac_e = np.divide(V_e, V, out=np.zeros_like(V), where=V > 0)
    return c * frac_e, c * (1 - frac_e)


def calibrar(x: pd.DataFrame) -> float:
    alvo = x.real.sum()
    f = lambda p: sum(corte(x.V_EOL.values, x.V_UFV.values, x.L.values, p)).sum() - alvo  # noqa: E731
    return brentq(f, 0.2, 1.2)


def projetar(bases: list[pd.DataFrame], fatores: list[dict], phis: list[float], rng: np.random.Generator) -> pd.DataFrame:
    """Simula um mês alvo a partir de um ou mais anos-base do mesmo mês (cada um com seus fatores de escala).
    Mediana: média sobre anos-base e φ. Faixa de 90%: bootstrap conjunto de (ano-base, φ, semanas do mês)."""
    sims = []
    for base, fat in zip(bases, fatores):
        V_e = base.V_EOL.values * fat["eol"]
        V_u = base.V_UFV.values * fat["ufv"]
        L = base.carga_global_mwmed.values * fat["carga"] - base.mmgd_mwmed.values * fat["mmgd"]
        sem = base.index.isocalendar().week.values
        for phi in phis:
            ce, cu = corte(V_e, V_u, L, phi)
            s = pd.DataFrame({"eol": ce, "ufv": cu, "semana": sem}).groupby("semana")[["eol", "ufv"]].mean()
            sims.append(s)
    centro = pd.concat(sims).mean()
    tot = []
    for _ in range(N_BOOT):
        s = sims[rng.integers(0, len(sims))]
        tot.append(s.iloc[rng.integers(0, len(s), len(s))].sum(axis=1).mean())
    return pd.DataFrame([{"eol": centro.eol, "ufv": centro.ufv, "total": centro.eol + centro.ufv,
                          "total_p05": np.quantile(tot, 0.05), "total_p95": np.quantile(tot, 0.95)}])


def phis_trimestrais(x: pd.DataFrame) -> list[float]:
    """φ calibrado em cada trimestre da janela: representa a deriva do piso (incerteza de operação)."""
    out = []
    for _, g in x.groupby(x.index.to_period("Q")):
        if g.real.sum() > 0:
            out.append(calibrar(g))
    return out


def capacidades() -> pd.DataFrame:
    """Capacidade mensal (MW): eólica e solar no universo da restrição (regra do ONS) e MMGD (ANEEL)."""
    cap = pd.read_parquet(CLEAN / "capacidade_diaria.parquet")
    cap["mes"] = cap.data.dt.to_period("M")
    # soma entre subsistemas a cada dia, depois média dos dias do mês
    c = cap.groupby(["data", "mes", "fonte"]).cap_regra_ons_mw.sum().groupby(["mes", "fonte"]).mean().unstack()
    gd = pd.read_parquet(CLEAN / "gd_aneel_mensal.parquet").groupby("mes").gd_ufv_cap_mw.sum()
    gd.index = pd.PeriodIndex(pd.to_datetime(gd.index), freq="M")
    # A ANEEL registra a MMGD com atraso: os últimos meses chegam incompletos (safra de set/2026: +460, +235, +24 MW
    # em jun–ago contra ~730 MW/mês). Depois do último mês completo, extrapola pelo crescimento dos 12 meses anteriores.
    ult = mmgd_ultimo_completo(gd)
    g12 = (gd[ult] / gd[ult - 12]) ** (1 / 12)
    depois = gd.index > ult
    gd[depois] = gd[ult] * g12 ** np.array([(m - ult).n for m in gd.index[depois]])
    return c.join(gd.rename("MMGD"), how="left")


def mmgd_ultimo_completo(gd: pd.Series, limiar: float = 0.75) -> pd.Period:
    """Último mês cujo incremento de MMGD é ≥ `limiar` × a mediana dos 12 incrementos anteriores; os meses
    seguintes são tratados como registro incompleto da ANEEL."""
    inc = gd.diff()
    ok = inc >= limiar * inc.shift(1).rolling(12).median()
    return ok[ok].index.max()


def retroteste(modo: str = "metodo") -> int:
    """Calibra em 2025 e prevê jan–set/2026 com o CLIMA dos anos-base disponíveis (2025 e, de abr a dez, 2024).
    Carga: crescimento projetado pelo PLAN 2026-2030 (dez/2025) nos dois modos. Capacidades:
      modo "metodo"   → as instaladas de fato em 2026 (isola o erro do método, como a comparação com o PEN em 2027);
      modo "completo" → as premissas disponíveis no fim de 2025: eólica e solar crescem linearmente do nosso nível de
                        dez/2025 até o nível do PAR/PEL 2025 para 2026; MMGD extrapolada do último mês completo até
                        dez/2025 pelo crescimento dos 12 meses anteriores (mede a previsão completa, premissas incluídas)."""
    x = serie_horaria()
    cap = capacidades()
    if modo == "completo":
        dez25 = pd.Period("2025-12", "M")
        gd = pd.read_parquet(CLEAN / "gd_aneel_mensal.parquet").groupby("mes").gd_ufv_cap_mw.sum()
        gd.index = pd.PeriodIndex(pd.to_datetime(gd.index), freq="M")
        ult = mmgd_ultimo_completo(gd[gd.index <= dez25])
        g12 = (gd[ult] / gd[ult - 12]) ** (1 / 12)
        cap = cap.copy()
        for m in range(1, 13):
            pm = pd.Period(f"2026-{m:02d}", "M")
            for f in ("EOL", "UFV"):
                cap.loc[pm, f] = cap.loc[dez25, f] + (PARPEL_CAP_2026[f] - cap.loc[dez25, f]) * m / 12
            cap.loc[pm, "MMGD"] = gd[ult] * g12 ** (pm - ult).n
    cal = x[x.index.year == 2025]
    phis = phis_trimestrais(cal)
    alvo = x[(x.index >= "2026-01-01") & (x.index < "2026-10-01")]
    linhas = []
    rng = np.random.default_rng(0)
    for mes in range(1, 10):
        a = alvo[alvo.index.month == mes]
        m26 = pd.Period(f"2026-{mes:02d}", "M")
        bases, fats = [], []
        for ano in (2024, 2025):
            b = x[(x.index.year == ano) & (x.index.month == mes)]
            if len(b) < 24 * 20:
                continue
            mb = pd.Period(f"{ano}-{mes:02d}", "M")
            # Crescimento da carga PROJETADO, como se saberia no fim de 2025 (PLAN 2026-2030, ONS/EPE/CCEE, 04/12/2025):
            # 2026 = 85.067 MWmed, +4,6% sobre os 81.302 estimados para 2025; 2025 = +1,6% sobre 2024. Antes de 22/10/2026
            # o retroteste usava o crescimento REALIZADO de 2026 (+3,4% em jan–set), um pequeno vazamento.
            f_carga = PLAN_CRESC_2026 if ano == 2025 else PLAN_CRESC_2025 * PLAN_CRESC_2026
            bases.append(b)
            fats.append({"eol": cap.loc[m26, "EOL"] / cap.loc[mb, "EOL"], "ufv": cap.loc[m26, "UFV"] / cap.loc[mb, "UFV"],
                         "carga": f_carga, "mmgd": cap.loc[m26, "MMGD"] / cap.loc[mb, "MMGD"]})
        p = projetar(bases, fats, phis, rng).iloc[0]
        linhas.append({"mes": mes, "anos_base": len(bases), "previsto": p.total, "p05": p.total_p05, "p95": p.total_p95,
                       "realizado": a.real.mean()})
    R = pd.DataFrame(linhas)
    R["dentro_faixa"] = (R.realizado >= R.p05) & (R.realizado <= R.p95)
    R.to_csv(SAIDA / ("h6_retroteste_2026.csv" if modo == "metodo" else "h6_retroteste_2026_completo.csv"), index=False)
    pd.set_option("display.width", 200)
    print(f"φ trimestrais calibrados em 2025: {[round(v, 3) for v in phis]}")
    print(R.round(1).to_string(index=False))
    print(f"jan–set/2026: previsto {R.previsto.mean():.0f} | realizado {R.realizado.mean():.0f} MWmed "
          f"({100 * (R.previsto.mean() / R.realizado.mean() - 1):+.0f}%); MAPE mensal {100 * (abs(R.previsto - R.realizado) / R.realizado).mean():.0f}%; "
          f"meses dentro da faixa de 90%: {int(R.dentro_faixa.sum())} de {len(R)}")
    return 0


def projecao(ano_alvo: int = 2027, ultimo_mes: str = "2026-09") -> pd.DataFrame:
    """Projeção mensal do ano alvo com as premissas de crescimento do PEN 2026 (congelados/pen2026_premissas.csv).
    Anos-base: todos os anos observados com o mês completo. φ: calibrado nos 4 últimos trimestres até `ultimo_mes`."""
    x = serie_horaria()
    x = x[x.index < pd.Period(ultimo_mes, "M").end_time]
    cap = capacidades()
    prem = pd.read_csv(ROOT / "congelados" / "pen2026_premissas.csv").set_index(["variavel", "ano"]).valor
    # Capacidades centralizadas: crescimento RELATIVO do PEN mês a mês sobre o nosso nível em `ultimo_mes` (os
    # universos diferem ~5% em nível; as mesmas premissas do PEN isolam o método na comparação de 2028)
    pen_cap = pd.read_csv(ROOT / "congelados" / "pen2026_capacidade_mensal.csv", comment="#", index_col="mes")
    pen_cap.index = pd.PeriodIndex(pen_cap.index, freq="M")
    g_carga = prem[("carga_sin", ano_alvo)] / prem[("carga_sin", ano_alvo - 1)]           # 2026 → 2027
    g_mmgd_ano = prem[("cap_mmgd_sin", 2027)] / prem[("cap_mmgd_sin", 2026)]                   # ~+11% em 12 meses
    ref = pd.Period(ultimo_mes, "M")
    gd = pd.read_parquet(CLEAN / "gd_aneel_mensal.parquet").groupby("mes").gd_ufv_cap_mw.sum()
    gd.index = pd.PeriodIndex(pd.to_datetime(gd.index), freq="M")
    ult_gd = min(mmgd_ultimo_completo(gd), ref)                                               # âncora da MMGD: último mês completo
    trimestres = sorted(set(x.index.to_period("Q")))[-4:]
    phis = phis_trimestrais(x[x.index.to_period("Q").isin(trimestres)])
    carga_ref = x[(x.index.year == ref.year)].carga_global_mwmed.mean()  # nível de carga do último ano observado (jan–ref)
    rng = np.random.default_rng(0)
    linhas = []
    for mes in range(1, 13):
        alvo_m = pd.Period(f"{ano_alvo}-{mes:02d}", "M")
        cap_eol = cap.loc[ref, "EOL"] * pen_cap.loc[alvo_m, "eol_mw"] / pen_cap.loc[ref, "eol_mw"]
        cap_ufv = cap.loc[ref, "UFV"] * pen_cap.loc[alvo_m, "ufv_mw"] / pen_cap.loc[ref, "ufv_mw"]
        cap_mmgd = gd[ult_gd] * g_mmgd_ano ** ((alvo_m - ult_gd).n / 12)
        bases, fats = [], []
        for ano in sorted(set(x.index.year)):
            b = x[(x.index.year == ano) & (x.index.month == mes)]
            if len(b) < 24 * 20:
                continue
            mb = pd.Period(f"{ano}-{mes:02d}", "M")
            carga_b = x[(x.index.year == ano) & (x.index.month <= ref.month)].carga_global_mwmed.mean()
            bases.append(b)
            fats.append({"eol": cap_eol / cap.loc[mb, "EOL"], "ufv": cap_ufv / cap.loc[mb, "UFV"],
                         "carga": carga_ref / carga_b * g_carga, "mmgd": cap_mmgd / cap.loc[mb, "MMGD"]})
        p = projetar(bases, fats, phis, rng).iloc[0]
        linhas.append({"mes": mes, "anos_base": len(bases), "eol": p.eol, "ufv": p.ufv, "total": p.total,
                       "p05": p.total_p05, "p95": p.total_p95})
    R = pd.DataFrame(linhas)
    pen = prem.xs(f"corte_total_sin_mensal_{ano_alvo}", level="variavel") if f"corte_total_sin_mensal_{ano_alvo}" in prem.index.get_level_values(0) else None
    if pen is not None:
        R["pen2026"] = R.mes.map(pen)
    print(f"φ dos últimos 4 trimestres: {[round(v, 3) for v in phis]}")
    return R


if __name__ == "__main__":
    if "--retroteste" in sys.argv:
        sys.exit(retroteste("completo" if "--completo" in sys.argv else "metodo"))
    if "--projetar" in sys.argv:
        R = projecao()
        R.to_csv(SAIDA / "h6_projecao_2027_preliminar.csv", index=False)
        pd.set_option("display.width", 200)
        print(R.round(0).to_string(index=False))
        print(f"média 2027: balanço {R.total.mean():.0f} MWmed (faixa média {R.p05.mean():.0f}–{R.p95.mean():.0f}) | PEN 2026 {R.pen2026.mean():.0f} MWmed")
        sys.exit(0)
    print(__doc__)
    sys.exit(1)
