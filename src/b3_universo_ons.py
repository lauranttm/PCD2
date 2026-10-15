"""B3 (plano pós-auditoria): universo de usinas e mapeamento da H5 (C12, perguntas 38–40).

Três verificações:
  1. Modalidade oficial (Tipo I / II-B / II-C / III) e fonte/subsistema de cada código do arquivo previsão ×
     programado (PDP), por casamento de NOMES com o PDO público (`programacao_diaria`, que traz a modalidade e o
     subsistema, mas usa outro código). Valida o mapeamento por correlação da H5 (critério: concordância
     ≥ 95% da energia).
  2. Universo: recalcula a taxa_ons só com as modalidades que o dataset de restrição cobre e mede a razão
     previsão do ONS / potencial do alvo (critério: 0,85–1,15 na UFV depois do ajuste).
  3. Por que o B1 (ONS calibrado) saiu pior que o B0 (bruto) na H5: calibração em janela expansível contra
     janela móvel de 180 dias (exploratório, janela 2025-01 a 2026-08).

Uso:
  .venv/bin/python src/b3_universo_ons.py            (baixa ~30 PDOs públicos para o cache, se faltarem)
"""
from __future__ import annotations

import difflib
import re
import unicodedata
import urllib.request

import numpy as np
import pandas as pd

from comum import CLEAN, EDA, RAW, setup_logging

log = setup_logging("b3_universo_ons")
URL_PDO = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset/programacao_diaria/PROGRAMACAO_DIARIA_{}.parquet"
CACHE = RAW / "programacao_diaria"
RUIDO = r"\b(CJ|CJE|CJF|CONJ|CONJUNTO|COMPLEXO|PARQUE|EOL|UEE|UFV|USINA|SOLAR|EOLICA|FOTOVOLTAICA|FOTOVOLTAICO|CDI|CGH)\b"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(RUIDO, " ", s)
    return re.sub(r"\s+", "", s)


def pdo_usinas(datas: list[str]) -> pd.DataFrame:
    CACHE.mkdir(parents=True, exist_ok=True)
    partes = []
    for d in datas:
        f = CACHE / f"PROGRAMACAO_DIARIA_{d}.parquet"
        if not f.exists():
            try:
                f.write_bytes(urllib.request.urlopen(URL_PDO.format(d), timeout=60).read())
            except Exception as e:  # noqa: BLE001
                log.warning("PDO %s indisponível: %s", d, e)
                continue
        p = pd.read_parquet(f, columns=["nom_usina", "tip_geracao", "nom_modalidadeoperacao", "id_subsistema"])
        partes.append(p.drop_duplicates("nom_usina"))
    p = pd.concat(partes).drop_duplicates("nom_usina")
    p = p[p.tip_geracao.isin(["EÓLICA", "SOLAR"]) & ~p.nom_usina.str.contains("MMGD", case=False)]
    p["chave"] = p.nom_usina.map(norm)
    p["fonte_pdo"] = p.tip_geracao.map({"EÓLICA": "EOL", "SOLAR": "UFV"})
    p["sub_pdo"] = p.id_subsistema.str.strip()
    return p.drop_duplicates("chave")


def nomes_restricao() -> pd.DataFrame:
    """Nomes e subsistema das unidades do dataset de restrição (o universo do alvo)."""
    import glob as _g
    partes = []
    for fonte, pasta in (("EOL", "restricao_coff_eolica"), ("UFV", "Dados_Restricao_Operação_ConstrainedOff_Usinas_Fotovoltaicas")):
        for f in sorted(_g.glob(str(RAW / pasta / "*.parquet")))[-6:]:
            t = pd.read_parquet(f, columns=["nom_usina", "id_subsistema"]).drop_duplicates("nom_usina")
            partes.append(t.assign(fonte_pdo=fonte))
    r = pd.concat(partes).drop_duplicates(["nom_usina", "fonte_pdo"])
    r["chave"] = r.nom_usina.map(norm)
    r["sub_pdo"] = r.id_subsistema.str.strip()
    r["nom_modalidadeoperacao"] = "RESTRIÇÃO (I/II)"
    return r.drop_duplicates(["chave", "fonte_pdo"])


def casar(pdp: pd.DataFrame, refs: pd.DataFrame) -> pd.DataFrame:
    """Casa por nome DENTRO da mesma fonte (a fonte do PDP vem do perfil noturno, já validado na H5)."""
    out = []
    for cod, nome, fonte in zip(pdp.cod_usinapdp, pdp.nom_usinapdp, pdp.fonte):
        k = norm(nome)
        cand = refs[refs.fonte_pdo == fonte]
        idx = cand.drop_duplicates("chave").set_index("chave")
        m = k if k in idx.index else next(iter(difflib.get_close_matches(k, idx.index.tolist(), n=1, cutoff=0.85)), None)
        r = idx.loc[m] if m else None
        out.append({"cod_usinapdp": cod, "nom_usinapdp": str(nome).strip(), "casou": m is not None, "exato": m == k,
                    "nom_ref": r.nom_usina if m else None, "fonte_pdo": r.fonte_pdo if m else None,
                    "sub_pdo": r.sub_pdo if m else None, "modalidade": r.nom_modalidadeoperacao if m else None})
    return pd.DataFrame(out)


def main() -> int:
    arqs = sorted((RAW / "programacao_x_previsao").glob("PROGRAMACAO_X_PREVISAO_*.parquet"))
    p = pd.concat([pd.read_parquet(f, columns=["dat_programacao", "num_patamar", "cod_usinapdp", "nom_usinapdp",
                                              "val_previsao", "val_programado"]) for f in arqs], ignore_index=True)
    p["cod_usinapdp"] = p.cod_usinapdp.str.strip()
    for c in ("val_previsao", "val_programado"):
        p[c] = pd.to_numeric(p[c], errors="coerce")
    p["data"] = pd.to_datetime(p.dat_programacao.astype(str), format="%Y%m%d")
    energia = p.groupby("cod_usinapdp").val_previsao.sum().rename("prev_total") * 0.5
    nomes = p.drop_duplicates("cod_usinapdp", keep="last")[["cod_usinapdp", "nom_usinapdp"]]

    # PDO de um domingo por mês (a lista de usinas muda com as entradas em operação)
    datas = [f"{d:%Y_%m_%d}" for d in pd.date_range("2024-10-06", "2026-10-11", freq="W-SUN")[::4]]
    pdo = pdo_usinas(datas)
    mapa = pd.read_parquet(CLEAN / "modelagem" / "h5_mapa_usinas_pdp.parquet")
    nomes = nomes.merge(mapa[["cod_usinapdp", "fonte"]], on="cod_usinapdp", how="inner")
    refs = pd.concat([pdo[["nom_usina", "chave", "fonte_pdo", "sub_pdo", "nom_modalidadeoperacao"]],
                      nomes_restricao()[["nom_usina", "chave", "fonte_pdo", "sub_pdo", "nom_modalidadeoperacao"]]])
    c = casar(nomes, refs).merge(energia.reset_index(), on="cod_usinapdp")
    tot = c.prev_total.sum()
    log.info("casamento por nome: %d de %d códigos (%.1f%% da energia), %d exatos", c.casou.sum(), len(c),
             100 * c.prev_total[c.casou].sum() / tot, c.exato.sum())

    # 1. validação do mapeamento por correlação da H5
    v = c[c.casou].merge(mapa[["cod_usinapdp", "fonte", "id_subsistema"]], on="cod_usinapdp", how="inner")
    ok = (v.fonte == v.fonte_pdo) & (v.id_subsistema == v.sub_pdo)
    conc = float(v.prev_total[ok].sum() / v.prev_total.sum())
    log.info("concordância do mapeamento da H5 com o PDO: %.1f%% da energia (%d códigos comparados)", 100 * conc, len(v))
    diverg = v[~ok].sort_values("prev_total", ascending=False)

    # 2. universo: energia por modalidade e razão previsão/potencial por recorte
    c["modalidade"] = c.modalidade.fillna("não casou")
    por_mod = c.merge(mapa[["cod_usinapdp", "fonte", "id_subsistema"]], on="cod_usinapdp", how="left")
    por_mod["fonte_final"] = por_mod.fonte_pdo.fillna(por_mod.fonte)
    por_mod["sub_final"] = por_mod.sub_pdo.fillna(por_mod.id_subsistema)
    tab_mod = (por_mod[por_mod.sub_final == "NE"].groupby(["fonte_final", "modalidade"]).prev_total.sum() / 1e3).round(0)
    log.info("energia prevista no NE por modalidade (GWh, out/2024–out/2026):\n%s", tab_mod.to_string())

    alvo = pd.read_parquet(CLEAN / "modelagem" / "alvo_diario.parquet").query("id_subsistema == 'NE'")
    q = p.merge(por_mod[["cod_usinapdp", "fonte_final", "sub_final", "modalidade"]], on="cod_usinapdp")
    q = q[q.sub_final == "NE"]
    q["corte"] = (q.val_previsao - q.val_programado).clip(lower=0)
    recortes = {"todas (H5)": None, "sem Tipo III": ["TIPO I", "TIPO II-B", "TIPO II-C"],
                "só Tipo II-C": ["TIPO II-C"], "só casadas": ["TIPO I", "TIPO II-A", "TIPO II-B", "TIPO II-C", "TIPO III"]}
    linhas, series = [], []
    for nome, mods in recortes.items():
        s = q if mods is None else q[q.modalidade.isin(mods)]
        g = s.groupby(["data", "fonte_final"]).agg(prev=("val_previsao", "sum"), corte=("corte", "sum")).reset_index()
        g = g.merge(alvo[["data", "fonte", "potencial_mwh"]], left_on=["data", "fonte_final"], right_on=["data", "fonte"])
        g["razao"] = g.prev * 0.5 / g.potencial_mwh
        g["taxa_ons"] = g.corte / g.prev
        for f, gg in g.groupby("fonte_final"):
            linhas.append({"recorte": nome, "fonte": f, "razao_prev_pot_mediana": float(gg.razao.median()),
                           "razao_p10": float(gg.razao.quantile(.1)), "razao_p90": float(gg.razao.quantile(.9))})
        series.append(g.assign(recorte=nome))
    U = pd.DataFrame(linhas)
    log.info("razão previsão do ONS / potencial do alvo por recorte:\n%s", U.round(3).to_string(index=False))

    # 3. B1 pior que B0: diagnóstico da calibração (exploratório)
    S = pd.concat(series)
    diag = []
    a2 = alvo[["data", "fonte", "y_taxa_ene", "potencial_mwh"]]
    for nome in ("todas (H5)", "sem Tipo III"):
        for f in ("EOL", "UFV"):
            d = S[(S.recorte == nome) & (S.fonte_final == f)][["data", "taxa_ons"]].merge(a2[a2.fonte == f], on="data")
            d = d.sort_values("data").dropna()
            jan = d.data.between("2025-01-01", "2026-08-31")
            mae = lambda yhat, m=jan: float(np.average(np.abs(d.y_taxa_ene[m] - yhat[m]), weights=d.potencial_mwh[m]))  # noqa: E731
            # calibração linear simples (razão de médias), expansível contra móvel de 180 d, sempre com gap de 2 d
            r_exp = (d.y_taxa_ene.shift(2).expanding(30).sum() / d.taxa_ons.shift(2).expanding(30).sum())
            r_mov = (d.y_taxa_ene.shift(2).rolling(180, min_periods=30).sum() / d.taxa_ons.shift(2).rolling(180, min_periods=30).sum())
            diag.append({"recorte": nome, "fonte": f, "mae_B0_bruto": mae(d.taxa_ons), "mae_escala_expansivel": mae(d.taxa_ons * r_exp),
                         "mae_escala_movel_180d": mae(d.taxa_ons * r_mov),
                         "escala_exp_fim": float(r_exp.iloc[-1]), "escala_mov_fim": float(r_mov.iloc[-1])})
    D = pd.DataFrame(diag)
    log.info("diagnóstico da calibração (MAE ponderado, 2025-01 a 2026-08):\n%s", D.round(4).to_string(index=False))

    c.to_csv(EDA / "b3_casamento_pdp_pdo.csv", index=False)
    diverg.to_csv(EDA / "b3_divergencias_mapeamento.csv", index=False)
    U.to_csv(EDA / "b3_universo.csv", index=False)
    D.to_csv(EDA / "b3_calibracao.csv", index=False)
    log.info("divergências (maiores em energia):\n%s",
             diverg[["nom_usinapdp", "nom_ref", "fonte", "fonte_pdo", "id_subsistema", "sub_pdo", "prev_total"]].head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
