"""Fase 4 — Validação cruzada conjunto × detalhamento por usina (_detail).

Responde a três perguntas:
  1. Dupla contagem: alguma usina aparece ao mesmo tempo como id individual no arquivo por
     conjunto E como membro de um conjunto?
  2. Consistência: Σ val_geracaoverificada das usinas (detail) == val_geracao do conjunto?
  3. Viés da referência zerada (Q-11): nas semi-horas restritas com val_geracaoreferencia == 0,
     o _detail permite recuperar a referência? (Resposta da v1: não — Σ estimada = ref, razão 1,000.)

v2 (sabatina): leitura colunar via comum.ler_parquet; métricas por usina-mês VETORIZADAS (a v1 usava
7 groupby().apply(lambda) por mês); chave de mês inteira em vez de dt.strftime (cProfile: 50% do tempo);
partição única da restrição. Correção de bug: dedup do detail por (id_ons, conjunto, instante).
Saída: data_clean/validacao_detail.parquet (fonte × conjunto × mês) + validacao_sobreposicao.parquet.
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd
import pyarrow as pa

from comum import CLEAN, PADROES_DETAIL, arquivos, ler_parquet, mapa_ceg_conjunto, setup_logging

log = setup_logging("validacao_detail")


def main() -> int:
    r = pd.read_parquet(CLEAN / "restricao_semihoraria.parquet",
                        columns=["fonte", "id_ons", "din_instante", "val_geracao", "val_geracaoreferencia",
                                 "restrito", "cod_razaorestricao", "gnra_mwmed"])
    # chave do mês como inteiro AAAAMM: dt.strftime em 16 M linhas custava 47 s (50% do tempo — cProfile)
    r["mes"] = r.din_instante.dt.year * 100 + r.din_instante.dt.month
    mapa = mapa_ceg_conjunto().set_index("ceg").id_ons_conjuntousina
    ids_conj_file = set(r.id_ons.cat.categories)
    # particiona UMA vez (a v1 filtrava 16 M linhas a cada um dos 90 meses); categorias preservadas —
    # astype(str) em colunas categóricas custava mais 26 s
    por_mes = {(str(k[0]), k[1]): v.assign(id_ons=v.id_ons.astype(str))
               for k, v in r.groupby(["fonte", "mes"], sort=False, observed=True)}
    del r

    res, sobreposicao = [], []
    for fonte, pad in PADROES_DETAIL.items():
        for f in arquivos(pad):
            mes = f.stem[-7:]
            t = ler_parquet(f, ["id_ons", "ceg", "id_ons_conjuntousina", "din_instante",
                                "val_geracaoestimada", "val_geracaoverificada"])
            d = t.to_pandas()
            for c in ("id_ons", "ceg", "id_ons_conjuntousina"):
                d[c] = d[c].astype("string")
            if d.id_ons_conjuntousina.isna().all():  # FV mai–dez/2024: coluna ausente -> mapa
                d["id_ons_conjuntousina"] = d.ceg.str.strip().str.upper().map(mapa).astype("string")
            # chave inclui o conjunto: a mesma usina pode constar como individual E como membro de
            # conjunto no mesmo instante (ex.: RNESF4 × CJU_RNMNR) — é exatamente o que se quer detectar.
            # (Uma dedup só por (id_ons, din_instante) apagaria a linha do conjunto: bug corrigido.)
            d = d.drop_duplicates(["id_ons", "id_ons_conjuntousina", "din_instante"])
            d["grupo"] = d.id_ons_conjuntousina.fillna(d.id_ons)
            # 1) dupla contagem
            ind = d.loc[d.id_ons_conjuntousina.isna(), ["id_ons", "ceg"]].drop_duplicates()
            conj_da_ind = ind.ceg.str.strip().str.upper().map(mapa).dropna()
            if len(conj_da_ind):
                sobreposicao.append(pd.DataFrame({"fonte": fonte, "mes": mes, "id_individual": ind.loc[conj_da_ind.index, "id_ons"],
                                                  "conjunto": conj_da_ind.values}))
            agg = (d.groupby(["grupo", "din_instante"], observed=True)
                     .agg(ger_detail=("val_geracaoverificada", "sum"), est_detail=("val_geracaoestimada", "sum"))
                     .reset_index().rename(columns={"grupo": "id_ons"}))
            agg["id_ons"] = agg.id_ons.astype(str)
            c = por_mes[(fonte, int(mes.replace('_', '')))]
            j = c.merge(agg, on=["id_ons", "din_instante"], how="left")
            ref0 = j.restrito & (j.val_geracaoreferencia == 0)
            refpos = j.restrito & (j.val_geracaoreferencia > 0)
            # colunas auxiliares -> um único groupby.sum (vetorizado)
            j = j.assign(sem_detail=j.ger_detail.isna().astype(int), restr=j.restrito.astype(int), r0=ref0.astype(int),
                         gnra_falt=np.where(ref0, (j.est_detail - j.val_geracao).clip(lower=0), 0.0),
                         ref_cal=np.where(refpos, j.val_geracaoreferencia, 0.0),
                         est_cal=np.where(refpos, j.est_detail, 0.0))
            j["gnra_falt_ene"] = np.where(j.cod_razaorestricao.astype(str) == "ENE", j.gnra_falt, 0.0)
            g = j.groupby("id_ons")[["sem_detail", "val_geracao", "ger_detail", "restr", "r0", "gnra_mwmed",
                                     "gnra_falt", "gnra_falt_ene", "ref_cal", "est_cal"]].sum(min_count=1)
            out = pd.DataFrame({
                "fonte": fonte, "mes": mes, "slots": j.groupby("id_ons").size(), "slots_sem_detail": g.sem_detail,
                "ger_conj_mwh": g.val_geracao * .5, "ger_detail_mwh": g.ger_detail * .5,
                "slots_restritos": g.restr, "slots_restr_ref0": g.r0, "gnra_oficial_mwh": g.gnra_mwmed * .5,
                "gnra_faltante_mwh": g.gnra_falt * .5, "gnra_faltante_ene_mwh": g.gnra_falt_ene * .5,
                "ref_calib_mwh": g.ref_cal * .5, "est_calib_mwh": g.est_cal * .5}).reset_index()
            res.append(out)
            log.info("%s %s: conj=%d | ger conj/detail=%.4f | restr ref0=%d | GNRa faltante=%.1f GWh",
                     fonte, mes, len(out), out.ger_conj_mwh.sum() / max(out.ger_detail_mwh.sum(), 1),
                     out.slots_restr_ref0.sum(), out.gnra_faltante_mwh.sum() / 1e3)
    v = pd.concat(res, ignore_index=True)
    v.to_parquet(CLEAN / "validacao_detail.parquet", index=False)
    log.info("calibração Σ estimada(detail) / referência(conjunto), restrito com ref > 0: %s",
             v.groupby("fonte").apply(lambda x: round(x.est_calib_mwh.sum() / x.ref_calib_mwh.sum(), 4), include_groups=False).to_dict())
    log.info("geração conjunto / Σ detail: %s",
             v.groupby("fonte").apply(lambda x: round(x.ger_conj_mwh.sum() / x.ger_detail_mwh.sum(), 4), include_groups=False).to_dict())
    s = pd.concat(sobreposicao).drop_duplicates(["id_individual", "conjunto"]) if sobreposicao else pd.DataFrame()
    log.info("usinas individuais também mapeadas a conjunto (dupla contagem potencial): %d pares únicos", len(s))
    if len(s):
        s.to_parquet(CLEAN / "validacao_sobreposicao.parquet", index=False)
        both = s[s.id_individual.isin(ids_conj_file) & s.conjunto.isin(ids_conj_file)]
        log.info("... dos quais ambos presentes no arquivo por conjunto: %d (%s)", len(both), both.values.tolist())
    return 0


if __name__ == "__main__":
    sys.exit(main())
