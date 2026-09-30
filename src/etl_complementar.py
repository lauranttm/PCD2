"""ETL de bases complementares (fora do CKAN do ONS).

  feriados            nacionais + estaduais + pontos facultativos (lib `holidays`), validados
                      contra a BrasilAPI (fonte independente) para os nacionais
  ibge_populacao      população estimada por UF (IBGE, agregado 6579) — pondera feriados estaduais
  ons_carga_mmgd      API de Carga Verificada do ONS (semi-horária): carga global, carga líquida
                      de MMGD e carga atendida por MMGD, por subsistema
  aneel_gd            cadastro de empreendimentos de micro e minigeração distribuída (ANEEL)

Armadilha documentada: na API de carga, `SE` é uma área de ~500 MW (Sergipe), NÃO o Sudeste.
O subsistema Sudeste/Centro-Oeste é `SECO`; `SIN` retorna zeros. Usamos N, NE, S, SECO.

Uso:  .venv/bin/python src/etl_complementar.py [--fontes feriados,ibge,carga,gd]
"""
from __future__ import annotations

import argparse
import io
import sys
import time
from datetime import date

import holidays
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from comum import INI_BURNIN, INI_JANELA, RAW, setup_logging

log = setup_logging("etl_complementar")
ANOS = range(INI_JANELA.year, date.today().year + 1)
UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB",
       "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]
AREAS_CARGA = {"N": "N", "NE": "NE", "S": "S", "SECO": "SE"}  # código API -> subsistema do projeto
URL_CARGA = "https://apicarga.ons.org.br/prd/cargaverificada"
_BASE_GD = "https://dadosabertos.aneel.gov.br/dataset/5e0fafd2-21b9-4d5b-b622-40438d40aba2/resource/"
# O cadastro principal NÃO tem data de conexão (só DthAtualizaCadastralEmpreend, que é a data da
# última alteração cadastral — usá-la empurraria capacidade antiga para o presente). A data de
# conexão (DatConexao) está no arquivo técnico FV; o join é CodEmpreendimento = CodGeracaoDistribuida.
URLS_GD = {
    "empreendimento-geracao-distribuida.parquet":
        _BASE_GD + "cd29f6eb-e08d-4db7-b6fb-ed6e3b682d27/download/empreendimento-geracao-distribuida.parquet",
    "empreendimento-gd-informacoes-tecnicas-fotovoltaica.parquet":
        _BASE_GD + "703c4cb8-b7e2-4f27-a9bb-7e55324a88a4/download/empreendimento-gd-informacoes-tecnicas-fotovoltaica.parquet",
}


def sessao() -> requests.Session:
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(total=6, backoff_factor=2,
                                                      status_forcelist=(429, 500, 502, 503, 504))))
    s.headers["User-Agent"] = "PCD2-USP-curtailment-etl/1.1 (pesquisa academica)"
    return s


# --------------------------------------------------------------------------- feriados

def feriados(s: requests.Session) -> pd.DataFrame:
    """Tabela longa (data, uf, nome, categoria). uf='BR' para nacionais.

    Categorias:
      nacional   — feriado civil/religioso nacional (lei federal)
      facultativo — ponto facultativo nacional com efeito real de carga: Carnaval (seg/ter),
                    Quarta de Cinzas (meio período), Corpus Christi
      estadual   — feriado da UF (não nacional)
    Véspera de Natal/Ano-Novo e Dia do Servidor NÃO entram: afetam só parte da atividade e
    seriam ruído (decisão revisável se a análise de resíduos mostrar efeito).
    """
    facult = {"Carnaval", "Início da Quaresma", "Corpus Christi"}
    linhas = []
    for ano in ANOS:
        nac_pub = holidays.Brazil(years=ano)
        nac_opt = holidays.Brazil(years=ano, categories=("optional",))
        for d, n in nac_pub.items():
            linhas.append((d, "BR", n, "nacional"))
        for d, n in nac_opt.items():
            if n in facult:
                linhas.append((d, "BR", n, "facultativo"))
        for uf in UFS:
            for d, n in holidays.Brazil(subdiv=uf, years=ano).items():
                if d not in nac_pub:
                    linhas.append((d, uf, n, "estadual"))
        # validação independente dos nacionais contra a BrasilAPI
        try:
            api = {pd.Timestamp(x["date"]).date() for x in s.get(f"https://brasilapi.com.br/api/feriados/v1/{ano}", timeout=30).json()
                   if x.get("type") == "national"}
            # BrasilAPI chama de "national" também a Páscoa (sempre domingo) e Corpus Christi
            # (aqui: facultativo). Ambos são comparados explicitamente para não mascarar erro real.
            pascoa = {d for d, n in holidays.Brazil(years=ano, categories=("public", "optional")).items()
                      if n == "Sexta-feira Santa"}
            pascoa = {d + pd.Timedelta(days=2) for d in pascoa}
            lib = (set(nac_pub) | {d for d, n in nac_opt.items() if n in ("Carnaval", "Corpus Christi")}
                   | {pd.Timestamp(d).date() for d in pascoa})
            if api != lib:
                log.warning("feriados %d: divergência lib×BrasilAPI — só lib: %s | só API: %s", ano,
                            sorted(lib - api), sorted(api - lib))
            else:
                log.info("feriados %d: lib e BrasilAPI concordam (%d datas nacionais)", ano, len(api))
        except Exception as e:  # noqa: BLE001
            log.warning("BrasilAPI indisponível para %d: %s", ano, e)
    df = pd.DataFrame(linhas, columns=["data", "uf", "nome", "categoria"])
    df["data"] = pd.to_datetime(df.data)
    return df.drop_duplicates().sort_values(["data", "uf"]).reset_index(drop=True)


def ibge_populacao(s: requests.Session) -> pd.DataFrame:
    url = ("https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos/{ano}/variaveis/9324"
           "?localidades=N3%5Ball%5D")
    for ano in (2025, 2024):
        r = s.get(url.format(ano=ano), timeout=60)
        if r.ok and r.json():
            ser = r.json()[0]["resultados"][0]["series"]
            df = pd.DataFrame([{"uf_nome": x["localidade"]["nome"], "cod_ibge": x["localidade"]["id"],
                                "populacao": int(x["serie"][str(ano)]), "ano": ano} for x in ser])
            siglas = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
                      "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
                      "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
                      "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}
            df["uf"] = df.cod_ibge.map(siglas)
            assert df.uf.notna().all() and len(df) == 27, "IBGE: UFs inesperadas"
            log.info("IBGE população %d: %d UFs, total %.1f mi", ano, len(df), df.populacao.sum() / 1e6)
            return df
    raise RuntimeError("IBGE indisponível")


# --------------------------------------------------------------------------- ONS carga (API)

def ons_carga_mmgd(s: requests.Session) -> None:
    """Baixa mês a mês por área; idempotente (pula meses completos já salvos, exceto os 2 últimos,
    que o ONS ainda consolida). Um parquet por área-ano em data_raw/ons_carga_verificada/."""
    pasta = RAW / "ons_carga_verificada"
    pasta.mkdir(parents=True, exist_ok=True)
    meses = pd.period_range(INI_BURNIN, pd.Timestamp.today(), freq="M")  # inclui aquecimento
    recentes = set(meses[-2:])
    for area, sub in AREAS_CARGA.items():
        for ano in sorted({m.year for m in meses}):
            dst = pasta / f"CARGA_VERIFICADA_{area}_{ano}.parquet"
            antigo = pd.read_parquet(dst) if dst.exists() else pd.DataFrame()
            feitos = set(pd.to_datetime(antigo.dat_referencia).dt.to_period("M").unique()) if len(antigo) else set()
            partes = [antigo] if len(antigo) else []
            for m in [m for m in meses if m.year == ano]:
                if m in feitos and m not in recentes:
                    continue
                ini, fim = m.start_time.date(), min(m.end_time.date(), date.today())
                r = s.get(URL_CARGA, params={"dat_inicio": ini, "dat_fim": fim, "cod_areacarga": area}, timeout=120)
                r.raise_for_status()
                df = pd.DataFrame(r.json())
                if df.empty:
                    log.warning("carga %s %s: vazio", area, m)
                    continue
                if len(partes):
                    partes[0] = partes[0][pd.to_datetime(partes[0].dat_referencia).dt.to_period("M") != m]
                partes.append(df)
                esperado = ((pd.Timestamp(fim) - pd.Timestamp(ini)).days + 1) * 48
                log.info("carga %-4s %s: %5d semi-horas (esperado %d)", area, m, len(df), esperado)
                time.sleep(0.3)
            if partes:
                out = pd.concat(partes, ignore_index=True).drop_duplicates(["cod_areacarga", "din_referenciautc"])
                out["id_subsistema"] = sub
                out.to_parquet(dst, index=False)


# --------------------------------------------------------------------------- ANEEL GD

def aneel_gd(s: requests.Session) -> None:
    pasta = RAW / "aneel_gd"
    pasta.mkdir(parents=True, exist_ok=True)
    safras = []
    for nome, url in URLS_GD.items():
        dst = pasta / nome
        h = s.head(url, allow_redirects=True, timeout=60)
        remoto = int(h.headers.get("Content-Length", -1))
        safras.append(f"{nome}: Last-Modified {h.headers.get('Last-Modified')} | {remoto} B")
        if dst.exists() and dst.stat().st_size == remoto:
            log.info("ANEEL %s: já atualizado (%d B)", nome, remoto)
            continue
        tmp = dst.with_suffix(".part")
        with s.get(url, stream=True, timeout=(30, 600)) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        if remoto >= 0 and tmp.stat().st_size != remoto:
            tmp.unlink()
            raise IOError(f"ANEEL {nome}: download truncado")
        tmp.replace(dst)
        log.info("ANEEL %s: baixado %.0f MB", nome, remoto / 1e6)
    (pasta / "_safra.txt").write_text("\n".join(safras) + "\n")


# =========================================================================== sabatina causal (25/09/2026)
# Todas as bases abaixo vão para data_raw/macro/. As DEFASAGENS de publicação (o que o ONS sabe em
# D−1) são aplicadas no tratamento (tratamento_macro.py), não aqui: o ETL guarda o dado bruto.

URL_PLD = "https://dadosabertos.ccee.org.br/api/3/action/package_show?id=pld_media_diaria"
URL_BANDEIRA = ("https://dadosabertos.aneel.gov.br/dataset/7f43a020-6dc5-44b8-80b4-d97eaa94436c/resource/"
                "0591b8f6-fe54-437b-b72b-1aa2efd46e42/download/bandeira-tarifaria-acionamento.csv")
URL_ONI = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
URL_SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{}/dados?formato=json&dataInicial=01/01/2019"
SGS = {24363: "ibc_br", 21859: "producao_industrial"}  # sem ajuste sazonal -> usar var. 12 meses
URL_BRENT = "http://www.ipeadata.gov.br/api/odata4/ValoresSerie(SERCODIGO='EIA366_PBRENT366')"
URL_HH = "https://www.eia.gov/dnav/ng/hist_xls/RNGWHHDd.xls"
URL_CARGA_PROG = "https://apicarga.ons.org.br/prd/cargaprogramada"


def get_json(s: requests.Session, url: str, tentativas: int = 6, **kw):
    """GET com validação de JSON: APIs como a do BCB às vezes devolvem HTML de erro com status 200
    (falha intermitente observada em 25/09/2026) — o Retry do adapter HTTP não cobre esse caso."""
    for k in range(tentativas):
        r = s.get(url, timeout=120, **kw)
        try:
            return r.json()
        except ValueError:
            log.warning("resposta não-JSON de %s (tentativa %d/%d, status %s): %r", url[:70], k + 1, tentativas,
                        r.status_code, r.text[:80])
            time.sleep(2 ** k)
    raise RuntimeError(f"sem JSON válido após {tentativas} tentativas: {url}")


def _salvar(df: pd.DataFrame, nome: str, fonte: str) -> None:
    pasta = RAW / "macro"
    pasta.mkdir(parents=True, exist_ok=True)
    df.to_parquet(pasta / f"{nome}.parquet", index=False)
    log.info("macro %-22s %7d linhas | %s", nome, len(df), fonte)


def pld(s: requests.Session) -> None:
    """PLD médio diário por submercado (CCEE). Ex-ante: calculado pelo DESSEM em D−1."""
    res = s.get(URL_PLD, timeout=60).json()["result"]["resources"]
    partes = []
    for x in res:
        r = s.get(x["url"], timeout=120)
        r.raise_for_status()
        txt = r.content.decode("utf-8-sig", errors="replace")
        partes.append(pd.read_csv(io.StringIO(txt), sep=";", decimal=","))
        time.sleep(0.3)
    _salvar(pd.concat(partes, ignore_index=True), "pld_media_diaria", "CCEE pld_media_diaria")


def bandeiras(s: requests.Session) -> None:
    r = s.get(URL_BANDEIRA, timeout=120)
    r.raise_for_status()
    try:  # o CSV é UTF-8; latin-1 gerava mojibake ("escassez hã­drica") — pego pela validação do mapa
        txt = r.content.decode("utf-8-sig")
    except UnicodeDecodeError:
        txt = r.content.decode("latin-1")
    df = pd.read_csv(io.StringIO(txt), sep=";", decimal=",")
    _salvar(df, "bandeira_acionamento", "ANEEL bandeira-tarifaria-acionamento")


def oni(s: requests.Session) -> None:
    """ONI (NOAA CPC): média móvel TRIMESTRAL CENTRADA da anomalia Niño 3.4. O valor da estação
    'JJA' só existe depois de agosto — defasagem tratada no tratamento_macro."""
    t = s.get(URL_ONI, timeout=60).text.split("\n")
    linhas = [l.split() for l in t[1:] if l.strip()]
    df = pd.DataFrame(linhas, columns=["estacao", "ano", "total", "anom"])
    df[["ano", "total", "anom"]] = df[["ano", "total", "anom"]].astype(float)
    _salvar(df, "oni_noaa", "NOAA CPC oni.ascii.txt")


def sgs(s: requests.Session) -> None:
    partes = []
    for cod, nome in SGS.items():
        j = get_json(s, URL_SGS.format(cod))
        partes.append(pd.DataFrame(j).assign(serie=nome, cod_sgs=cod))
    df = pd.concat(partes, ignore_index=True)
    df["data"] = pd.to_datetime(df.data, format="%d/%m/%Y")
    df["valor"] = df.valor.astype(float)
    _salvar(df, "bcb_sgs_atividade", "BCB SGS 24363 (IBC-Br) e 21859 (produção industrial)")


def combustiveis(s: requests.Session) -> None:
    j = get_json(s, URL_BRENT)["value"]
    b = pd.DataFrame(j)[["VALDATA", "VALVALOR"]].rename(columns={"VALDATA": "data", "VALVALOR": "brent_usd_bbl"})
    b["data"] = pd.to_datetime(b.data.str[:10])
    _salvar(b.dropna(), "brent_ipea", "IPEA EIA366_PBRENT366 (EIA RBRTE)")
    r = s.get(URL_HH, timeout=120)
    r.raise_for_status()
    h = pd.read_excel(io.BytesIO(r.content), sheet_name="Data 1", skiprows=2)
    h.columns = ["data", "henry_hub_usd_mmbtu"]
    h["data"] = pd.to_datetime(h.data)
    _salvar(h.dropna(), "henry_hub_eia", "EIA RNGWHHDd.xls")


def carga_programada(s: requests.Session) -> None:
    """Carga global PROGRAMADA (previsão que o ONS usa na programação de D, feita em D−1)."""
    partes = []
    for m in pd.period_range(INI_BURNIN, pd.Timestamp.today(), freq="M"):
        for area, sub in AREAS_CARGA.items():
            ini, fim = m.start_time.date(), min(m.end_time.date(), date.today() + pd.Timedelta(days=1))
            d = pd.DataFrame(get_json(s, URL_CARGA_PROG, params={"dat_inicio": ini, "dat_fim": fim, "cod_areacarga": area}))
            if len(d):
                partes.append(d.assign(id_subsistema=sub))
            time.sleep(0.2)
    _salvar(pd.concat(partes, ignore_index=True), "carga_programada", "API ONS cargaprogramada (N, NE, S, SECO)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fontes", default="feriados,ibge,carga,gd,pld,bandeiras,oni,sgs,combustiveis,carga_programada")
    fontes = ap.parse_args().fontes.split(",")
    s = sessao()
    (RAW / "complementar").mkdir(parents=True, exist_ok=True)
    if "feriados" in fontes:
        f = feriados(s)
        f.to_parquet(RAW / "complementar/feriados_br.parquet", index=False)
        log.info("feriados: %d registros (%s)", len(f), f.categoria.value_counts().to_dict())
    if "ibge" in fontes:
        ibge_populacao(s).to_parquet(RAW / "complementar/ibge_populacao_uf.parquet", index=False)
    if "carga" in fontes:
        ons_carga_mmgd(s)
    if "gd" in fontes:
        aneel_gd(s)
    for nome, f in (("pld", pld), ("bandeiras", bandeiras), ("oni", oni), ("sgs", sgs),
                    ("combustiveis", combustiveis), ("carga_programada", carga_programada)):
        if nome in fontes:
            f(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
