"""Fase 4 — EDA e validação de sanidade.

Lê data_clean/ e produz:
  data_clean/eda/*.csv        tabelas (sanidade, descritivas, STL, correlação, VIF, testes)
  insights/figuras/*.png      figuras para o vault Obsidian

Escopo analítico: o NE concentra 86% do GNRa e é o único subsistema com EOL (60 meses) e
UFV (30 meses) simultaneamente — é o foco dos modelos. EOL-SE é excluído (1 conjunto).
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.tools.tools import add_constant
from statsmodels.tsa.seasonal import STL

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "data_clean"
E = D / "eda"
FIG = ROOT / "insights" / "figuras"
FIM_BENCH = pd.Timestamp("2026-09-01")

# paleta de referência (skill dataviz, slots 1–3 validados all-pairs)
COR = {"EOL": "#2a78d6", "UFV": "#eb6834", "3": "#1baf7a"}
TXT, TXT2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
NOME = {"EOL": "Eólica", "UFV": "Fotovoltaica"}

plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": TXT2, "xtick.color": TXT2, "ytick.color": TXT2,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.spines.top": False,
    "axes.spines.right": False, "font.size": 9.5, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlecolor": TXT, "axes.titlelocation": "left", "legend.frameon": False,
    "lines.linewidth": 2.0,
})


def salvar_fig(fig, nome):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{nome}.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("fig", nome)


def salvar_csv(df, nome, **kw):
    E.mkdir(parents=True, exist_ok=True)
    df.to_csv(E / f"{nome}.csv", **kw)
    print("csv", nome)


# --------------------------------------------------------------------------- dados

def carregar():
    m = pd.read_parquet(D / "curtailment_mensal.parquet")
    d = pd.read_parquet(D / "curtailment_diario.parquet")
    cm = pd.read_parquet(D / "capacidade_mensal.parquet")
    cd = pd.read_parquet(D / "capacidade_diaria.parquet")
    pm = pd.read_parquet(D / "painel_mensal.parquet")
    pdia = pd.read_parquet(D / "painel_diario.parquet")
    for x in (m, d, cm, cd):
        x["fonte"] = x.fonte.astype(str)
        x["id_subsistema"] = x.id_subsistema.astype(str)
    # FC potencial com o denominador recomendado; mês de entrada: só dias com dado
    d = d.merge(cd[["fonte", "id_subsistema", "data", "cap_regra_ons_mw", "cap_operacao_mw"]],
                on=["fonte", "id_subsistema", "data"], how="left")
    d["fc_potencial"] = d.potencial_mwh / (d.cap_regra_ons_mw * 24)
    m = m.merge(d.assign(mes=d.data.dt.to_period("M").dt.to_timestamp())
                 .groupby(["fonte", "id_subsistema", "mes"])
                 .apply(lambda g: g.potencial_mwh.sum() / (g.cap_regra_ons_mw.sum() * 24), include_groups=False)
                 .rename("fc_potencial").reset_index(), how="left")
    return m, d, cm, pm, pdia


# --------------------------------------------------------------------------- 1. sanidade

def sanidade(m, d):
    b = m[m.mes < FIM_BENCH]
    tot = b.gnra_total_mwh.sum() / 1e6
    ano = b.groupby(b.mes.dt.year)[["gnra_total_mwh", "gnra_ene_mwh"]].sum()
    ano["pct_ene"] = ano.gnra_ene_mwh / ano.gnra_total_mwh * 100
    sub = b.groupby("id_subsistema").gnra_total_mwh.sum() / b.gnra_total_mwh.sum() * 100
    fonte = b.groupby("fonte")[["gnra_total_mwh", "gnra_ene_mwh"]].sum() / 1e6
    a = b[b.mes.dt.month <= 8].groupby(b.mes.dt.year).gnra_total_mwh.sum()
    h26 = (FIM_BENCH - pd.Timestamp("2026-01-01")).days * 24
    s = d[d.data < FIM_BENCH].groupby("data")[["gnra_total_mwh", "potencial_mwh"]].sum()
    s["t"] = s.gnra_total_mwh / s.potencial_mwh
    ne = d[(d.data < FIM_BENCH) & (d.id_subsistema == "NE")].groupby("data")[["gnra_total_mwh", "potencial_mwh"]].sum()
    ne["t"] = ne.gnra_total_mwh / ne.potencial_mwh
    linhas = [
        ("Volume total out/21–ago/26 (TWh)", 73.4, tot),
        ("% ENE em 2024", 21, ano.loc[2024, "pct_ene"]),
        ("% ENE em 2025", 49, ano.loc[2025, "pct_ene"]),
        ("% ENE em 2026", 67, ano.loc[2026, "pct_ene"]),
        ("Participação do NE (%)", 95, sub["NE"]),
        ("Crescimento jan–ago 2026/2025 (%)", 18.3, (a[2026] / a[2025] - 1) * 100),
        ("Média jan–ago/2026 (MWmed)", 3853, b[b.mes >= "2026-01-01"].gnra_total_mwh.sum() / h26),
        ("Dias com taxa > 60% (SIN)", 51, (s.t > .6).sum()),
        ("Dias com taxa > 60% (NE)", 51, (ne.t > .6).sum()),
        ("Dias com taxa > 80% (SIN)", 12, (s.t > .8).sum()),
    ]
    t = pd.DataFrame(linhas, columns=["metrica", "volt_robotics", "este_projeto"])
    t["dif_rel_pct"] = (t.este_projeto / t.volt_robotics - 1) * 100
    salvar_csv(t.round(2), "sanidade_volt", index=False)
    salvar_csv((ano.assign(gnra_total_twh=ano.gnra_total_mwh / 1e6, gnra_ene_twh=ano.gnra_ene_mwh / 1e6)
                [["gnra_total_twh", "gnra_ene_twh", "pct_ene"]]).round(3), "sanidade_por_ano")
    salvar_csv(sub.round(2).rename("pct"), "sanidade_por_subsistema")
    salvar_csv(fonte.round(3), "sanidade_por_fonte")

    # figura: acumulado mensal por fonte vs benchmark
    acc = b.groupby(["mes", "fonte"]).gnra_total_mwh.sum().unstack(fill_value=0) / 1e6
    fig, ax = plt.subplots(figsize=(8.5, 4))
    base = np.zeros(len(acc))
    for f in ["EOL", "UFV"]:
        y = acc[f].cumsum().to_numpy()
        ax.fill_between(acc.index, base, base + y, color=COR[f], alpha=.85, lw=0, label=NOME[f])
        base = base + y
    ax.axhline(73.4, color=TXT2, lw=1, ls="--")
    ax.annotate("Volt Robotics: 73,4 TWh", (acc.index[len(acc)//3], 73.4), xytext=(0, 4), textcoords="offset points",
                color=TXT2, fontsize=8.5)
    ax.annotate(f"Este projeto: {tot:.1f} TWh".replace(".", ","), (acc.index[-1], base[-1]), xytext=(-4, 6),
                textcoords="offset points", ha="right", color=TXT, fontsize=8.5, weight="bold")
    ax.set_title("GNRa acumulado, todas as razões (out/2021–ago/2026)")
    ax.set_ylabel("TWh acumulados")
    ax.legend(loc="center left")
    salvar_fig(fig, "01_sanidade_acumulado")
    return t


# --------------------------------------------------------------------------- 2. descritivas e distribuição

def descritivas(m, d):
    rows = []
    for (f, s), g in d[d.id_subsistema.isin(["NE", "S", "N", "SE"])].groupby(["fonte", "id_subsistema"]):
        if f == "EOL" and s == "SE":
            continue
        for var in ["gnra_ene_mwh", "taxa_curtailment_ene", "gnra_ene_pico_mw", "horas_com_ene", "fc_potencial"]:
            x = g[var].dropna()
            rows.append({"fonte": f, "subsistema": s, "variavel": var, "n_dias": len(x),
                         "media": x.mean(), "dp": x.std(), "cv": x.std() / x.mean() if x.mean() else np.nan,
                         "min": x.min(), "p25": x.quantile(.25), "mediana": x.median(),
                         "p75": x.quantile(.75), "p95": x.quantile(.95), "max": x.max(),
                         "pct_zeros": (x == 0).mean() * 100, "assimetria": stats.skew(x),
                         "curtose_exc": stats.kurtosis(x)})
    t = pd.DataFrame(rows)
    salvar_csv(t.round(4), "descritivas_diarias", index=False)

    # distribuição da taxa diária ENE (NE): zero-inflação + cauda
    fig, axs = plt.subplots(1, 2, figsize=(9, 3.4), sharey=False)
    for ax, f in zip(axs, ["EOL", "UFV"]):
        x = d[(d.fonte == f) & (d.id_subsistema == "NE")]
        if f == "EOL":
            x = x[x.data >= "2023-07-01"]  # regime pós-ago/2023 para comparabilidade
        z = (x.taxa_curtailment_ene == 0).mean() * 100
        pos = x.taxa_curtailment_ene[x.taxa_curtailment_ene > 0] * 100
        ax.hist(pos, bins=np.arange(0, 82, 2), color=COR[f], edgecolor=SURF, linewidth=1)
        ax.set_title(f"{NOME[f]} NE", fontsize=10)
        ax.set_xlabel("Taxa diária de curtailment ENE (% do potencial)")
        ax.text(.97, .93, f"dias com zero: {z:.0f}%\nassimetria: {stats.skew(x.taxa_curtailment_ene):.2f}".replace(".", ","),
                transform=ax.transAxes, ha="right", va="top", color=TXT2, fontsize=8.5)
    axs[0].set_ylabel("nº de dias (taxa > 0)")
    fig.suptitle("Distribuição da taxa diária de curtailment ENE, Nordeste (EOL desde jul/2023; UFV desde abr/2024)",
                 x=0.01, ha="left", fontsize=10.5, weight="bold", color=TXT)
    fig.tight_layout()
    salvar_fig(fig, "03_distribuicao_taxa_diaria")

    # série mensal por fonte (NE), energia ENE — duas facetas, mesmo eixo y
    ne = m[(m.id_subsistema == "NE")]
    fig, axs = plt.subplots(2, 1, figsize=(8.5, 5.4), sharex=True)
    for ax, (var, tit, esc) in zip(axs, [("gnra_ene_mwh", "GNRa ENE mensal, Nordeste (TWh)", 1e6),
                                         ("taxa_curtailment_ene", "Taxa de curtailment ENE, Nordeste (% do potencial)", .01)]):
        for f in ["EOL", "UFV"]:
            s = ne[ne.fonte == f].set_index("mes")[var] / esc
            ax.plot(s.index, s, color=COR[f], label=NOME[f])
            ax.annotate(NOME[f], (s.index[-2], s.iloc[-2]), xytext=(4, 0), textcoords="offset points",
                        color=TXT2, fontsize=8.5, va="center")
        ax.set_title(tit, fontsize=10)
        ax.axvspan(pd.Timestamp("2024-05-01"), pd.Timestamp("2025-01-01"), color=GRID, alpha=.6, lw=0)
    axs[1].text(pd.Timestamp("2024-05-10"), axs[1].get_ylim()[1] * .92, "safra antiga FV", color=TXT2, fontsize=8)
    axs[0].legend(loc="upper left")
    fig.tight_layout()
    salvar_fig(fig, "02_serie_mensal_ne")
    return t


# --------------------------------------------------------------------------- 3. decomposição sazonal

def decomposicao(m, d):
    """Decomposição sazonal, com o método ajustado ao nº de ciclos disponíveis.

    * EOL NE: STL mensal (60 m = 5 ciclos anuais) da TAXA ENE e do FC potencial (recurso).
      Usa a taxa, não log(1+GNRa): a série em nível tem zeros estruturais em 2021–22 que o
      componente sazonal absorveria como falsa sazonalidade.
    * UFV NE: 30 meses = 2,5 ciclos — sazonalidade anual NÃO identificável (testado: MSTL
      diária sobreajusta, o resíduo colapsa). Reporta-se só o efeito semanal.
    * Efeito semanal (EOL e UFV): não paramétrico — desvio da taxa diária em relação à média
      móvel centrada de 28 dias (remove tendência e sazonalidade lenta), Kruskal–Wallis.
    """
    out, comps = [], {}
    g = m[(m.fonte == "EOL") & (m.id_subsistema == "NE") & (m.mes < FIM_BENCH)].set_index("mes").asfreq("MS")
    for var in ["taxa_curtailment_ene", "fc_potencial"]:
        res = STL(g[var], period=12, robust=True).fit()
        fz = lambda c: max(0.0, 1 - np.var(res.resid) / np.var(c + res.resid))
        prof = res.seasonal.groupby(res.seasonal.index.month).mean()
        out.append({"serie": f"EOL-NE {var}", "metodo": "STL mensal, 59 m", "forca_tendencia": fz(res.trend),
                    "forca_sazonal": fz(res.seasonal), "amplitude_sazonal_pp": np.ptp(prof) * 100,
                    "pico_mes": int(prof.idxmax()), "vale_mes": int(prof.idxmin())})
        comps[var] = res

    semanal = []
    for f in ["EOL", "UFV"]:
        x = d[(d.fonte == f) & (d.id_subsistema == "NE") & (d.data >= "2024-04-01")].set_index("data").sort_index()
        dev = x.taxa_curtailment_ene - x.taxa_curtailment_ene.rolling(28, center=True, min_periods=14).mean()
        grp = dev.groupby(dev.index.dayofweek)
        kw = stats.kruskal(*[v.dropna() for _, v in grp])
        for dow, v in grp:
            semanal.append({"fonte": f, "dia": ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"][dow],
                            "taxa_media_pp": x.taxa_curtailment_ene[x.index.dayofweek == dow].mean() * 100,
                            "desvio_vs_mm28_pp": v.mean() * 100, "ic95_pp": 1.96 * v.std() / np.sqrt(v.count()) * 100,
                            "kruskal_p": kw.pvalue})
    sem = pd.DataFrame(semanal)
    salvar_csv(sem.round(4), "efeito_dia_semana", index=False)
    t = pd.DataFrame(out)
    salvar_csv(t.round(4), "stl_forcas", index=False)

    fig, axs = plt.subplots(4, 2, figsize=(10, 7.6), sharex=True)
    for j, (var, tit, cor) in enumerate([("taxa_curtailment_ene", "Taxa de curtailment ENE (p.p.)", COR["EOL"]),
                                         ("fc_potencial", "FC potencial: recurso eólico (p.p.)", COR["3"])]):
        res = comps[var]
        for i, (c, lab) in enumerate([(res.observed, "observado"), (res.trend, "tendência"),
                                      (res.seasonal, "sazonal"), (res.resid, "resíduo")]):
            axs[i, j].plot(c.index, c * 100, color=cor if i < 3 else TXT2, lw=2 if i < 3 else 1)
            if j == 0:
                axs[i, j].set_ylabel(lab)
        axs[0, j].set_title(f"Eólica NE, STL mensal: {tit}", fontsize=10)
    fig.tight_layout()
    salvar_fig(fig, "04_stl_decomposicao")

    fig, ax = plt.subplots(figsize=(8, 3.4))
    dias = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
    for k, f in enumerate(["EOL", "UFV"]):
        v = sem[sem.fonte == f].set_index("dia").loc[dias]
        xs = np.arange(7) + (k - .5) * .38
        ax.bar(xs, v.desvio_vs_mm28_pp, width=.36, color=COR[f], label=NOME[f], yerr=v.ic95_pp,
               error_kw={"ecolor": TXT2, "elinewidth": .8, "capsize": 2})
    ax.axhline(0, color=TXT2, lw=.8)
    ax.set_xticks(range(7), dias)
    ax.set_ylabel("desvio da taxa ENE vs. média móvel 28 d (p.p.)")
    ax.set_title("Efeito dia da semana na taxa de curtailment ENE, NE (abr/2024–set/2026; IC 95%)")
    ax.legend(loc="upper left")
    salvar_fig(fig, "09_efeito_dia_semana")

    # perfil sazonal do recurso vs curtailment (EOL NE): média por mês-do-ano, regime pós-jul/2023
    g = m[(m.fonte == "EOL") & (m.id_subsistema == "NE") & (m.mes >= "2023-07-01") & m.mes_completo]
    mm = g.groupby(g.mes.dt.month)[["fc_potencial", "taxa_curtailment_ene"]].mean()
    fig, axs = plt.subplots(1, 2, figsize=(9, 3.2), sharex=True)
    axs[0].bar(mm.index, mm.fc_potencial * 100, color=COR["EOL"], width=.7)
    axs[0].set_title("Fator de capacidade potencial (%)", fontsize=10)
    axs[1].bar(mm.index, mm.taxa_curtailment_ene * 100, color=COR["EOL"], width=.7)
    axs[1].set_title("Taxa de curtailment ENE (%)", fontsize=10)
    for ax in axs:
        ax.set_xticks(range(1, 13), list("JFMAMJJASOND"))
    fig.suptitle("Eólica NE: sazonalidade do recurso e do corte (média por mês, jul/2023–ago/2026)",
                 x=0.01, ha="left", fontsize=10.5, weight="bold", color=TXT)
    fig.tight_layout()
    salvar_fig(fig, "05_sazonalidade_eol_ne")
    return t


# --------------------------------------------------------------------------- 4. intradiário

def intradiario():
    sh = pd.read_parquet(D / "curtailment_semihorario.parquet")
    sh["fonte"] = sh.fonte.astype(str); sh["id_subsistema"] = sh.id_subsistema.astype(str)
    ne = sh[(sh.id_subsistema == "NE") & (sh.din_instante >= "2024-04-01")].copy()
    ne["hora"] = ne.din_instante.dt.hour
    prof = ne.groupby(["fonte", "hora"])[["gnra_ene_mwmed", "potencial_mwmed"]].sum()
    prof["taxa"] = prof.gnra_ene_mwmed / prof.potencial_mwmed
    prof["pct_do_ene"] = prof.gnra_ene_mwmed / prof.groupby(level=0).gnra_ene_mwmed.transform("sum") * 100
    salvar_csv(prof.round(4), "perfil_horario_ne")

    # carga líquida horária NE (balanço) × ENE eólico: correlação no mesmo instante
    b = pd.read_parquet(D / "balanco_horario.parquet")
    b = b[b.id_subsistema.astype(str) == "NE"].set_index("din_instante")
    eh = (sh[(sh.id_subsistema == "NE")].assign(h=lambda x: x.din_instante.dt.floor("h"))
            .groupby(["fonte", "h"]).gnra_ene_mwmed.mean().unstack(0))
    j = eh.join(b[["carga_liquida_mwmed", "ger_solar_mwmed", "carga_mwmed", "intercambio_liquido_mwmed"]], how="inner")
    j = j[j.index >= "2024-04-01"]
    cor = j.corr(method="spearman").loc[["EOL", "UFV"]]
    salvar_csv(cor.round(3), "corr_horaria_ene_balanco")

    fig, axs = plt.subplots(1, 2, figsize=(9, 3.4), sharey=True)
    for ax, f in zip(axs, ["EOL", "UFV"]):
        p = prof.loc[f]
        ax.bar(p.index, p.pct_do_ene, color=COR[f], width=.8)
        ax.set_title(f"{NOME[f]} NE", fontsize=10)
        ax.set_xlabel("hora do dia")
        ax.set_xticks(range(0, 24, 3))
    axs[0].set_ylabel("% do GNRa ENE total")
    fig.suptitle("Distribuição horária do curtailment ENE, Nordeste (abr/2024–set/2026)",
                 x=0.01, ha="left", fontsize=10.5, weight="bold", color=TXT)
    fig.tight_layout()
    salvar_fig(fig, "06_perfil_horario_ene")
    return prof, cor


# --------------------------------------------------------------------------- 5. testes de quebra/estrutura

def teste_safra(m):
    """Q-02: FV mai–dez/2024 (safra antiga) × mesmos meses de 2025 — FC potencial e razão ger/potencial."""
    u = m[(m.fonte == "UFV") & (m.id_subsistema.isin(["NE", "SE"]))].copy()
    u["mm"] = u.mes.dt.month
    rows = []
    for s, g in u.groupby("id_subsistema"):
        a = g[(g.mes >= "2024-05-01") & (g.mes < "2025-01-01")].set_index("mm").fc_potencial
        b = g[(g.mes >= "2025-05-01") & (g.mes < "2026-01-01")].set_index("mm").fc_potencial
        dif = (a - b).dropna()
        tt = stats.ttest_rel(a[dif.index], b[dif.index])
        rows.append({"subsistema": s, "fc_2024_safra_antiga": a.mean(), "fc_2025_mesmos_meses": b.mean(),
                     "dif_media_pp": dif.mean() * 100, "t_pareado": tt.statistic, "p_valor": tt.pvalue, "n": len(dif)})
    t = pd.DataFrame(rows)
    salvar_csv(t.round(4), "teste_quebra_safra_fv", index=False)
    return t


# --------------------------------------------------------------------------- 6. correlação e VIF

def vif_tabela(X):
    Xc = add_constant(X.dropna())
    return pd.Series([variance_inflation_factor(Xc.values, i) for i in range(1, Xc.shape[1])], index=X.columns)


def _recurso_carga_ne():
    """Recurso medido (exógeno) e carga sem MMGD (API ONS), NE, diário — substituem, na v2, o
    fc_potencial e a carga do balanço (o primeiro contém o alvo; a segunda inclui a MMGD)."""
    r = pd.read_parquet(D / "recurso_diario.parquet")
    r = r[r.id_subsistema.astype(str) == "NE"].pivot_table(index="data", columns="fonte", values=["vento_ms", "irradiancia_wm2"])
    c = pd.read_parquet(D / "carga_mmgd_diaria.parquet")
    c = c[c.id_subsistema.astype(str) == "NE"].set_index("data")
    return pd.DataFrame({"vento_ne": r[("vento_ms", "EOL")], "irradiancia_ne": r[("irradiancia_wm2", "UFV")],
                         "carga_sem_mmgd_ne": c.carga_sem_mmgd_mwh, "mmgd_ne": c.mmgd_mwh})


def correlacao_vif(pm, m):
    """v2 (sabatina): fc_eol_ne (= (ger+GNRa)/cap, CONTÉM O ALVO) -> vento medido; carga do balanço
    (inclui MMGD) -> carga sem MMGD. Export/hidro/térmica permanecem SÓ como diagnóstico de
    colinearidade: são endógenas e estão rejeitadas como features (alvo_features.py)."""
    p = pm.copy()
    rc = _recurso_carga_ne()
    rcm = rc.groupby(rc.index.to_period("M").to_timestamp()).agg(
        {"vento_ne": "mean", "irradiancia_ne": "mean", "carga_sem_mmgd_ne": "sum", "mmgd_ne": "sum"})
    w = p.pivot(index="mes", columns="id_subsistema")
    ne = p[p.id_subsistema == "NE"].set_index("mes").sort_index()
    rcm = rcm.reindex(ne.index)  # carga tem aquecimento desde out/2020: alinhar à janela do painel
    X = pd.DataFrame({
        "tempo": np.arange(len(ne)),
        "cap_eol_ne": ne.cap_regra_ons_mw_media_eol,
        "cap_ufv_ne": ne.cap_regra_ons_mw_media_ufv,
        "vento_ne": rcm.vento_ne,
        "carga_sem_mmgd_ne": rcm.carga_sem_mmgd_ne,
        "mmgd_ne": rcm.mmgd_ne,
        "carga_liq_min_ne": ne.carga_liquida_min_mw,
        "export_ne": ne.intercambio_liquido_mwh,
        "hidro_ne": ne.ger_hidraulica_mwh,
        "termica_ne": ne.ger_termica_mwh,
        "ear_ne": w[("ear_pct_media", "NE")],
        "ear_se": w[("ear_pct_media", "SE")],
        "ear_n": w[("ear_pct_media", "N")],
        "ear_s": w[("ear_pct_media", "S")],
    })
    X = X[X.index < FIM_BENCH]
    y = ne.taxa_curtailment_ene_eol[ne.index < FIM_BENCH].rename("alvo_taxa_ene_eol_ne")
    full = X.join(y)
    cp = full.corr(method="pearson"); cs = full.corr(method="spearman")
    salvar_csv(cp.round(3), "corr_pearson_mensal_ne"); salvar_csv(cs.round(3), "corr_spearman_mensal_ne")

    v_full = vif_tabela(X).rename("VIF_todas")
    # eliminação backward: remove o maior VIF até todos < 5
    Xr = X.copy(); passos = []
    while True:
        v = vif_tabela(Xr)
        if v.max() < 5:
            break
        passos.append((v.idxmax(), round(v.max(), 1)))
        Xr = Xr.drop(columns=v.idxmax())
    v_red = vif_tabela(Xr).rename("VIF_reduzido")
    vt = pd.concat([v_full, v_red], axis=1)
    salvar_csv(vt.round(2), "vif_mensal_ne")
    salvar_csv(pd.DataFrame(passos, columns=["removida", "vif_no_passo"]), "vif_passos", index=False)

    # VIF da janela FV (abr/2024–ago/2026, 29 meses) — a janela onde o modelo UFV é estimado
    Xu = X[X.index >= "2024-04-01"]
    vu = vif_tabela(Xu).rename("VIF_janela_fv")
    salvar_csv(vu.round(2), "vif_janela_fv")

    # heatmap de correlação de Spearman (divergente azul↔vermelho, meio cinza)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("div", ["#184f95", "#6da7ec", "#f0efec", "#ee8a87", "#a5302f"])
    fig, ax = plt.subplots(figsize=(7.8, 6.6))
    im = ax.imshow(cs.values, cmap=cmap, vmin=-1, vmax=1)
    ax.set_xticks(range(len(cs)), cs.columns, rotation=60, ha="right", fontsize=8)
    ax.set_yticks(range(len(cs)), cs.index, fontsize=8)
    ax.grid(False)
    for i in range(len(cs)):
        for k in range(len(cs)):
            ax.text(k, i, f"{cs.values[i, k]:.2f}", ha="center", va="center", fontsize=6.3,
                    color="white" if abs(cs.values[i, k]) > .6 else TXT)
    fig.colorbar(im, ax=ax, fraction=.04, label="ρ de Spearman")
    ax.set_title("Correlação de Spearman, painel mensal NE (out/2021–ago/2026, n = 59)")
    salvar_fig(fig, "07_correlacao_spearman")

    fig, ax = plt.subplots(figsize=(7, 4))
    o = v_full.sort_values()
    ax.barh(o.index, np.log10(o), color=[COR["UFV"] if x >= 10 else COR["EOL"] for x in o], height=.7)
    ax.axvline(1, color=TXT2, lw=1, ls="--")
    ax.set_xticks([0, np.log10(5), 1, 2, 3], ["1", "5", "10", "100", "1000"])
    ax.set_xlabel("VIF (escala log)")
    for i, (k, val) in enumerate(o.items()):
        ax.text(np.log10(val) + .03, i, f"{val:.0f}" if val >= 10 else f"{val:.1f}", va="center", fontsize=8, color=TXT2)
    ax.set_title("VIF, conjunto completo de candidatas (mensal NE); laranja = VIF ≥ 10")
    salvar_fig(fig, "08_vif")
    return cs, vt, passos, vu


def vif_diario(pdia, d):
    """VIF diário (NE, abr/2024–ago/2026). v2: sem fc_potencial e sem carga_liq_pot (ambos
    continham o alvo); recurso medido e carga sem MMGD no lugar. O ciclo recursivo definitivo de
    seleção está em alvo_features.py — aqui é o diagnóstico descritivo."""
    ne = pdia[(pdia.id_subsistema.astype(str) == "NE") & (pdia.data >= "2024-04-01") & (pdia.data < FIM_BENCH)].set_index("data")
    w = pdia[(pdia.data >= "2024-04-01") & (pdia.data < FIM_BENCH)].pivot(index="data", columns="id_subsistema", values="ear_pct")
    rc = _recurso_carga_ne()
    X = pd.DataFrame({
        "tempo": np.arange(len(ne)),
        "cap_vre_ne": ne.cap_regra_ons_mw_eol + ne.cap_regra_ons_mw_ufv,
        "vento_ne": rc.vento_ne, "irradiancia_ne": rc.irradiancia_ne,
        "carga_sem_mmgd_ne": rc.carga_sem_mmgd_ne, "mmgd_ne": rc.mmgd_ne,
        "hidro_ne": ne.ger_hidraulica_mwh,
        "ear_ne": w["NE"], "ear_se": w["SE"], "ear_n": w["N"],
        "sabado": (ne.index.dayofweek == 5).astype(int), "domingo": (ne.index.dayofweek == 6).astype(int),
    }, index=ne.index)
    v = vif_tabela(X).rename("VIF_diario")
    Xr = X.drop(columns=["tempo", "mmgd_ne", "ear_n", "ear_ne"])
    v2 = vif_tabela(Xr).rename("VIF_diario_reduzido")
    t = pd.concat([v, v2], axis=1)
    salvar_csv(t.round(2), "vif_diario_ne")
    cs = X.join(ne[["taxa_curtailment_ene_eol", "taxa_curtailment_ene_ufv"]]).corr("spearman")
    salvar_csv(cs.round(3), "corr_spearman_diario_ne")
    return t, cs


def main():
    m, d, cm, pm, pdia = carregar()
    print(sanidade(m, d).round(2).to_string(index=False))
    t = descritivas(m, d)
    print(t[t.variavel.isin(["taxa_curtailment_ene", "gnra_ene_mwh"])].round(3).to_string(index=False))
    print(decomposicao(m, d).round(3).to_string(index=False))
    prof, cor = intradiario(); print(cor.round(3))
    print(teste_safra(m).round(4).to_string(index=False))
    cs, vt, passos, vu = correlacao_vif(pm, m)
    print(vt.round(1)); print("passos:", passos); print(vu.round(1))
    print("corr alvo:", cs["alvo_taxa_ene_eol_ne"].round(2).to_dict())
    vd, csd = vif_diario(pdia, d); print(vd.round(1))
    print(csd[["taxa_curtailment_ene_eol", "taxa_curtailment_ene_ufv"]].round(2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
