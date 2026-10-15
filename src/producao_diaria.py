"""Esteira diária de produção do modelo v2.0: prevê, na noite de D−1, a taxa ENE de D (EOL NE e UFV NE).

Fluxo (horário de Brasília):
  1. Espera: a partir das 20h00, a cada 15 min, confere se já saíram a previsão EOL/UFV do ONS para D e a carga
     programada de D. Limite: 23h30. Depois disso segue com o que houver (previsão degradada).
  2. Atualização: ETL incremental (ONS + cargas) e a MESMA cadeia de tratamento do backtest
     (tratamento → tratamento_macro → alvo_features → feature da H1), com a janela estendida até D.
     Se faltar insumo-base de D−2 (ONS publica ~19h) e ainda houver tempo, espera e tenta de novo.
  3. Modelo: retreino na origem semanal (mesma grade do walk-forward) e ACI reconstruído; inferência de D.
  4. Saídas: previsoes.parquet (append-only; uma previsão emitida nunca é refeita), log JSON e notificação.
Regras de falha:
  * previsão do ONS ausente às 23h30 -> feature H1 = NaN (ramo padrão do LightGBM), status "degradada";
  * carga programada ausente -> reserva já embutida no tratamento (carga verificada de D−7), status "reserva";
  * insumo-base ausente às 23h30 ou falha numa etapa -> sem previsão para a série, status "falha".

Configuração (variáveis de ambiente):
  PCD2_ESTADO        diretório de estado (padrão ./estado_producao): raw/, clean/, modelo/, logs/, previsoes.parquet
  PCD2_DATA_ALVO     D (AAAA-MM-DD); padrão: amanhã no horário de Brasília
  PCD2_INICIO / PCD2_LIMITE / PCD2_INTERVALO_MIN   20:00 / 23:30 / 15
  PCD2_SEM_ESPERA=1  não espera (testes e reprocessamento)
  PCD2_FORCAR=1      reemite mesmo se D já tiver previsão
  PCD2_WEBHOOK       URL (Slack/Teams compatível com {"text": ...}); sem ela, a notificação vai para o terminal

Uso:
  .venv/bin/python src/producao_diaria.py --inicializar   # 1ª vez: copia data_raw e semeia o histórico do ACI
  .venv/bin/python src/producao_diaria.py
"""
from __future__ import annotations

# --- configuração ANTES de importar o projeto: comum.py lê a janela e os diretórios na importação ----------------
import os
import sys
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
ROOT = Path(__file__).resolve().parents[1]
ESTADO = Path(os.environ.get("PCD2_ESTADO", ROOT / "estado_producao")).resolve()
D = date.fromisoformat(os.environ["PCD2_DATA_ALVO"]) if os.environ.get("PCD2_DATA_ALVO") else \
    datetime.now(TZ).date() + timedelta(days=1)
os.environ.update({"PCD2_ESTADO": str(ESTADO), "PCD2_RAW": str(ESTADO / "raw"), "PCD2_CLEAN": str(ESTADO / "clean"),
                   "PCD2_FIM_JANELA": str(D + timedelta(days=1)), "PCD2_FIM_BENCH": str(D + timedelta(days=1))})

import hashlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402

import pandas as pd  # noqa: E402
import requests  # noqa: E402

from comum import CLEAN, RAW, setup_logging  # noqa: E402
from h1_carga_residual import FEATURE  # noqa: E402
from modelagem_probabilistica import dados  # noqa: E402
from producao_modelo import (ler_previsoes, gravar_previsoes, montar_d, origens, prever_dia,  # noqa: E402
                             preparar, reconstruir_aci, carregar_modelo, salvar_modelo, treinar)

log = setup_logging("producao_diaria")
PY = sys.executable
SRC = ROOT / "src"
URL_PREV = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset/programacao_x_previsao/PROGRAMACAO_X_PREVISAO_{:%Y_%m_%d}.parquet"
URL_CARGA_PROG = "https://apicarga.ons.org.br/prd/cargaprogramada"
AREAS = ("N", "NE", "S", "SECO")
FONTES = ("EOL", "UFV")
ARQ_FEATURES = {"EOL": "features_diario_eolica", "UFV": "features_diario_solar"}
VERSAO_MODELO = "2.0 (H0 + carga_residual_sin_min_frac)"


def _hora(env: str, padrao: str) -> datetime:
    h, m = map(int, os.environ.get(env, padrao).split(":"))
    return datetime.combine(D - timedelta(days=1), dtime(h, m), TZ)


INICIO, LIMITE = _hora("PCD2_INICIO", "20:00"), _hora("PCD2_LIMITE", "23:30")
INTERVALO = int(os.environ.get("PCD2_INTERVALO_MIN", "15")) * 60
SEM_ESPERA = os.environ.get("PCD2_SEM_ESPERA") == "1"


# =========================================================================== 0. inicialização

def inicializar() -> int:
    """Cria o estado: cópia (não link: o ETL reescreve arquivos no lugar) de data_raw e semente do ACI."""
    (ESTADO / "logs").mkdir(parents=True, exist_ok=True)
    if not (RAW / "_manifest.csv").exists():  # RAW/_logs já existe (o logger cria na importação)
        log.info("copiando data_raw -> %s (uma vez)", RAW)
        shutil.copytree(ROOT / "data_raw", RAW, dirs_exist_ok=True)
    CLEAN.mkdir(parents=True, exist_ok=True)
    if ler_previsoes().empty:
        sem = []
        for fonte in FONTES:
            r = pd.read_parquet(ROOT / "data_clean" / "eda" / f"prob_wf_aci_H1_{fonte}_NE.parquet")
            sem.append(pd.DataFrame({"data_alvo": r.data, "fonte": fonte, "sub": "NE", "q05": r.q05, "q50": r.q50,
                                     "lo": r.lo, "hi": r.hi, "alpha_t": r.alpha_t, "origem": "backtest"}))
        gravar_previsoes(pd.concat(sem, ignore_index=True))
        log.info("histórico do ACI semeado com o walk-forward oficial (prob_wf_aci_H1_*)")
    return 0


# =========================================================================== 1. espera

def previsao_ons_publicada() -> bool:
    try:
        return requests.head(URL_PREV.format(D), timeout=30).status_code == 200
    except requests.RequestException:
        return False


def carga_programada_publicada() -> bool:
    try:
        for a in AREAS:
            r = requests.get(URL_CARGA_PROG, params={"dat_inicio": D, "dat_fim": D, "cod_areacarga": a}, timeout=60)
            if r.status_code != 200 or len(r.json()) < 48:
                return False
        return True
    except (requests.RequestException, ValueError):
        return False


def agora() -> datetime:
    return datetime.now(TZ)


def esperar_insumos() -> dict:
    if not SEM_ESPERA and agora() < INICIO:
        log.info("aguardando o início da janela (%s)", INICIO.strftime("%d/%m %H:%M"))
        time.sleep((INICIO - agora()).total_seconds())
    while True:
        st = {"previsao_ons": previsao_ons_publicada(), "carga_programada": carga_programada_publicada()}
        log.info("insumos de %s: %s", D, st)
        if all(st.values()) or SEM_ESPERA or agora() >= LIMITE:
            return st
        time.sleep(max(1.0, min(INTERVALO, (LIMITE - agora()).total_seconds())))


# =========================================================================== 2. atualização (mesma cadeia do backtest)

ETAPAS = [
    ("etl_ons", [PY, str(SRC / "etl_ons.py"), "--no-wayback", "--desde", f"{D - timedelta(days=35):%Y-%m}"]),
    ("etl_cargas", [PY, str(SRC / "etl_complementar.py"), "--fontes", "carga,carga_programada"]),
    ("tratamento", [PY, str(SRC / "tratamento.py")]),
    ("tratamento_macro", [PY, str(SRC / "tratamento_macro.py")]),
    ("alvo_features", [PY, str(SRC / "alvo_features.py")]),
    ("feature_h1", [PY, "-c", "import h1_carga_residual as h; h.montar_feature()"]),
]


def atualizar_dados() -> list[dict]:
    regs = []
    for nome, cmd in ETAPAS:
        t0 = time.time()
        p = subprocess.run(cmd, cwd=SRC, env=os.environ.copy(), capture_output=True, text=True)
        regs.append({"etapa": nome, "ok": p.returncode == 0, "segundos": round(time.time() - t0, 1)})
        log.info("etapa %-16s %s em %.0f s", nome, "ok" if p.returncode == 0 else "FALHOU", time.time() - t0)
        if p.returncode != 0:
            regs[-1]["erro"] = (p.stderr or p.stdout)[-2000:]
            break
    return regs


# =========================================================================== 3. modelo

def linhas_features(fonte: str) -> pd.DataFrame:
    """Features de todas as datas (inclusive D−1 e D, sem alvo), com as mesmas colunas que dados() acrescenta."""
    F = pd.read_parquet(CLEAN / "modelagem" / f"{ARQ_FEATURES[fonte]}.parquet")
    F = F[F.id_subsistema == "NE"].drop(columns="fonte")
    m = pd.read_parquet(CLEAN / "macro_diario.parquet")
    m["id_subsistema"] = m.id_subsistema.astype(str)
    F = F.merge(m[["id_subsistema", "data", "teto_export_mw_lag2", "carga_prog_mwh"]], how="left", on=["id_subsistema", "data"])
    F = F.sort_values("data")
    F["teto_export_mw_lag2"] = F.teto_export_mw_lag2.ffill()
    F["cap_vre_mw"] = F.cap_eol_mw + F.cap_ufv_mw + F.gd_ufv_cap_mw
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]]
    return F.merge(h1, on="data", how="left")


def prever_serie(fonte: str) -> dict:
    Dt = pd.Timestamp(D)
    h1 = pd.read_parquet(CLEAN / "feature_carga_residual_sin.parquet")[["data", FEATURE]]
    hist = dados(fonte, "NE").merge(h1, on="data", how="left")
    F = linhas_features(fonte)
    dprep, s1, s2 = preparar(montar_d(hist, F, Dt), fonte)
    linha = dprep[dprep.data == Dt]
    if linha.empty:
        return {"fonte": fonte, "status": "falha", "motivo": "insumo-base de D−2 ausente (linha de D descartada)"}
    grade = origens(dprep, fonte, Dt)
    t0v = grade.max()
    modelo = carregar_modelo(fonte)
    if modelo is None or modelo["origem"] != t0v:
        prev = ler_previsoes()
        prev = prev[prev.fonte == fonte].rename(columns={"data_alvo": "data"})[["data", "lo", "hi"]]
        # reemissão (PCD2_FORCAR) não pode contar duas vezes no ACI: fica a última previsão de cada dia
        prev = prev[prev.data < t0v].drop_duplicates("data", keep="last").sort_values("data", kind="stable").reset_index(drop=True)
        alpha_t, _ = reconstruir_aci(prev, hist.set_index("data").y_taxa_ene, origens(dprep, fonte, t0v))
        modelo = treinar(dprep, s1, s2, t0v) | {"alpha_t": alpha_t, "versao": VERSAO_MODELO}
        salvar_modelo(fonte, modelo)
        log.info("%s: retreino na origem %s (treino até %s, %d dias), α_t = %.4f", fonte, t0v.date(),
                 modelo["treino_fim"].date(), modelo["n_treino"], alpha_t)
    out = prever_dia(modelo, modelo["alpha_t"], linha)
    fb = bool(F.loc[F.data == Dt, "carga_prog_fallback"].fillna(False).iloc[0]) if "carga_prog_fallback" in F else False
    h1_ok = bool(linha[FEATURE].notna().iloc[0])
    status = "completa" if h1_ok and not fb else "degradada"
    motivo = "; ".join(m for m, c in (("previsão ONS ausente: feature H1 = NaN", not h1_ok),
                                      ("carga programada por reserva (D−7)", fb)) if c)
    return {"fonte": fonte, "status": status, "motivo": motivo, "origem_modelo": t0v.date().isoformat(), **out}


# =========================================================================== 4. saídas

def sha256(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def versao_codigo() -> str | None:
    p = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return p.stdout.strip() or None


def pct(x: float) -> str:
    return f"{100 * x:.1f}%".replace(".", ",")


def notificar(res: list[dict], insumos: dict) -> str:
    icone = {"completa": "✅", "degradada": "⚠️", "falha": "❌"}
    linhas = [f"PCD2 · curtailment ENE · previsão para {D:%d/%m/%Y} (emitida {agora():%d/%m %H:%M})"]
    for r in res:
        if r["status"] == "falha":
            linhas.append(f"{icone['falha']} {r['fonte']} NE: sem previsão ({r['motivo']})")
        else:
            linhas.append(f"{icone[r['status']]} {r['fonte']} NE: mediana {pct(r['q50'])} · pior caso (q90) {pct(r['q90'])} · "
                          f"intervalo 90% [{pct(r['lo'])}; {pct(r['hi'])}]" + (f" · {r['motivo']}" if r["motivo"] else ""))
    linhas.append(f"insumos: previsão ONS {'ok' if insumos.get('previsao_ons') else 'AUSENTE'} · "
                  f"carga programada {'ok' if insumos.get('carga_programada') else 'AUSENTE'}")
    msg = "\n".join(linhas)
    url = os.environ.get("PCD2_WEBHOOK")
    if url:
        try:
            requests.post(url, json={"text": msg}, timeout=30).raise_for_status()
        except requests.RequestException as e:
            log.error("webhook falhou: %s", e)
    print(msg)
    return msg


def main() -> int:
    if "--inicializar" in sys.argv:
        return inicializar()
    if not (RAW / "_manifest.csv").exists() or ler_previsoes().empty:
        log.error("estado não inicializado em %s: rode com --inicializar", ESTADO)
        return 2
    ja = ler_previsoes()
    ja = ja[(ja.data_alvo == pd.Timestamp(D)) & (ja.origem == "producao")]
    if len(ja) and os.environ.get("PCD2_FORCAR") != "1":
        log.info("previsão de %s já emitida em %s; nada a fazer (PCD2_FORCAR=1 para reemitir)", D, ja.emitido_em.iloc[0])
        return 0
    registro = {"data_alvo": str(D), "inicio": agora().isoformat(timespec="seconds"), "versao_codigo": versao_codigo(),
                "versao_modelo": VERSAO_MODELO}
    insumos = esperar_insumos()
    registro["insumos_espera"] = insumos
    etapas = atualizar_dados()
    res = []
    if all(e["ok"] for e in etapas):
        for fonte in FONTES:
            r = prever_serie(fonte)
            while r["status"] == "falha" and not SEM_ESPERA and agora() + timedelta(seconds=INTERVALO) < LIMITE:
                log.warning("%s: %s; nova tentativa em %d min", fonte, r["motivo"], INTERVALO // 60)
                time.sleep(INTERVALO)
                etapas += atualizar_dados()
                r = prever_serie(fonte)
            res.append(r)
    else:
        falha = next(e for e in etapas if not e["ok"])
        res = [{"fonte": f, "status": "falha", "motivo": f"etapa {falha['etapa']} falhou"} for f in FONTES]
    insumos["previsao_ons"] = (RAW / "programacao_x_previsao" / f"PROGRAMACAO_X_PREVISAO_{D:%Y_%m_%d}.parquet").exists()
    registro |= {"etapas": etapas, "resultado": res, "fim": agora().isoformat(timespec="seconds"),
                 "sha256": {"previsao_ons": sha256(RAW / "programacao_x_previsao" / f"PROGRAMACAO_X_PREVISAO_{D:%Y_%m_%d}.parquet"),
                            "carga_programada": sha256(RAW / "macro" / "carga_programada.parquet")}}
    novos = [{"data_alvo": pd.Timestamp(D), "sub": "NE", "origem": "producao", "emitido_em": registro["fim"], **r}
             for r in res if r["status"] != "falha"]
    if novos:
        gravar_previsoes(pd.concat([ler_previsoes(), pd.DataFrame(novos)], ignore_index=True))
    registro["notificacao"] = notificar(res, insumos)
    (ESTADO / "logs").mkdir(parents=True, exist_ok=True)
    (ESTADO / "logs" / f"{D}.json").write_text(json.dumps(registro, ensure_ascii=False, indent=1, default=str))
    return 0 if all(r["status"] != "falha" for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
