"""
API FastAPI: recebe os dados da persona, calcula o ótimo com o modelo SymPy,
salva/recupera cenários no SQLite e serve o front end (pasta frontend/).

Rodar (na raiz do projeto):
    .venv\\Scripts\\python -m uvicorn backend.app.main:app --reload
Documentação interativa: http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import csv
import io
import json
import logging
import time
from dataclasses import asdict
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import dados, modelo
from . import itens as itens_reais
from .db import COLUNAS, DB_PADRAO, Repositorio

RAIZ = Path(__file__).resolve().parents[2]
FRONT = RAIZ / "frontend"
LOGS = RAIZ / "logs"
TAMANHO_MAX_IMPORTACAO = 2 * 1024 * 1024  # 2 MB


# --------------------------------------------------------------------- logs
def configurar_logs() -> logging.Logger:
    log = logging.getLogger("vida_efetiva")
    if log.handlers:
        return log
    LOGS.mkdir(exist_ok=True)
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    arquivo = RotatingFileHandler(LOGS / "app.log", maxBytes=1_000_000, backupCount=3,
                                  encoding="utf-8")
    arquivo.setFormatter(fmt)
    tela = logging.StreamHandler()
    tela.setFormatter(fmt)
    log.addHandler(arquivo)
    log.addHandler(tela)
    return log


log = configurar_logs()


# ------------------------------------------------------------------ esquemas
class EntradaOtimizar(BaseModel):
    """O que a persona informa. Ou um campeão (+ nível e itens já comprados) ou H0/A0/MR."""

    campeao: str | None = Field(None, description="id ou nome do campeão; vazio = modo manual")
    nivel: int = Field(11, ge=1, le=18)
    vida_extra: float = Field(0, ge=0, le=20000, description="vida de itens já comprados")
    armadura_extra: float = Field(0, ge=0, le=1000)
    rm_extra: float = Field(0, ge=0, le=1000)
    H0: float | None = Field(None, gt=0, le=30000, description="modo manual: vida atual")
    A0: float | None = Field(None, ge=0, le=1000, description="modo manual: armadura atual")
    MR: float | None = Field(None, ge=0, le=1000, description="modo manual: resist. mágica")
    G: float = Field(..., ge=0, le=30000, description="orçamento de ouro (máximo 30.000)")
    p_f: float = Field(1.0, ge=0, le=1, description="fração de dano físico")
    p_m: float = Field(0.0, ge=0, le=1, description="fração de dano mágico")
    p_v: float = Field(0.0, ge=0, le=1, description="fração de dano verdadeiro")
    nome: str | None = Field(None, max_length=80, description="rótulo ao salvar")


class EntradaComparar(EntradaOtimizar):
    """Campeão + dano inimigo + itens da loja para comparar (o orçamento não é usado)."""

    G: float = Field(0, ge=0, le=30000)
    itens: list[str] = Field(..., description="ids dos itens (1 a 12)")


class EntradaBuild(EntradaOtimizar):
    incluir_rm: bool = Field(True, description="considerar itens com resistência mágica")


NOMES_CAMPOS = {
    "G": "orçamento (G)", "H0": "vida atual (H0)", "A0": "armadura atual (A0)",
    "MR": "resistência mágica (MR)", "p_f": "dano físico (p_f)", "p_m": "dano mágico (p_m)",
    "p_v": "dano verdadeiro (p_v)", "nivel": "nível", "nome": "nome",
    "vida_extra": "vida extra", "armadura_extra": "armadura extra", "rm_extra": "RM extra",
    "itens": "itens",
}


def _limite(v) -> str:
    """0.0 -> '0'; 2.5 -> '2,5' (para as mensagens de erro)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(v)) if v.is_integer() else str(v).replace(".", ",")


def traduzir_erro(err: dict) -> str:
    campo = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query"))
    nome = NOMES_CAMPOS.get(campo, campo or "requisição")
    t, ctx = err.get("type", ""), err.get("ctx", {}) or {}
    if t == "missing":
        msg = "é obrigatório"
    elif t == "greater_than_equal":
        msg = f"precisa ser maior ou igual a {_limite(ctx.get('ge'))}"
    elif t == "greater_than":
        msg = f"precisa ser maior que {_limite(ctx.get('gt'))}"
    elif t == "less_than_equal":
        msg = f"precisa ser no máximo {_limite(ctx.get('le'))}"
    elif t in ("float_parsing", "int_parsing", "float_type", "int_type", "int_from_float"):
        msg = "precisa ser um número"
    elif t == "string_too_long":
        msg = f"pode ter no máximo {ctx.get('max_length')} caracteres"
    elif t == "json_invalid":
        msg = "o corpo da requisição não é um JSON válido"
    else:
        msg = err.get("msg", "valor inválido")
    return f"Campo {nome}: {msg}."


# --------------------------------------------------------------- regras
def resolver_parametros(e: EntradaOtimizar) -> tuple[modelo.Parametros, dict]:
    """Transforma a entrada da persona nos parâmetros do modelo."""
    vo = dados.valores_ouro()
    if e.campeao:
        c = dados.buscar_campeao(e.campeao)
        base = dados.status_campeao(c["id"], e.nivel)
        H0 = base["H0"] + e.vida_extra
        A0 = base["A0"] + e.armadura_extra
        MR = base["MR"] + e.rm_extra
        ctx = {"campeao": c["id"], "campeao_nome": c["nome"], "nivel": e.nivel, "base": base,
               "vida_extra": e.vida_extra, "armadura_extra": e.armadura_extra,
               "rm_extra": e.rm_extra}
    else:
        if e.H0 is None or e.A0 is None:
            raise ValueError("Escolha um campeão ou informe a vida (H0) e a armadura (A0) atuais.")
        H0, A0, MR = e.H0, e.A0, e.MR or 0.0
        ctx = {"campeao": None, "campeao_nome": None, "nivel": None}
    p = modelo.Parametros(H0=H0, A0=A0, G=e.G, MR=MR, p_f=e.p_f, p_m=e.p_m, p_v=e.p_v,
                          c_H=vo["c_H"], c_A=vo["c_A"])
    ctx["patch"] = vo["versao"]
    return p, ctx


def _item_por_id(item_id: str) -> dict | None:
    return next((i for i in dados.itens() if i["id"] == item_id), None)


def equivalencia_itens(p: modelo.Parametros, r: modelo.Resultado) -> dict:
    """Traduz o ouro em itens básicos (Cristal de Rubi e Couraça de Pano)."""
    vida = r.x_otimo / p.c_H
    armadura = r.ouro_armadura / p.c_A
    rubi, pano = _item_por_id("1028"), _item_por_id("1029")
    return {
        "vida_ganha": vida,
        "armadura_ganha": armadura,
        "cristais_rubi": vida / rubi["vida"] if rubi else None,
        "couracas_pano": armadura / pano["armadura"] if pano else None,
    }


def itens_parecidos(p: modelo.Parametros, r: modelo.Resultado, n: int = 4) -> list[dict]:
    """Itens reais do patch cuja divisão Vida:Armadura (em valor de ouro) lembra o ótimo."""
    if p.G <= 0:
        return []
    alvo = r.x_otimo / p.G
    candidatos = []
    for it in dados.itens():
        if it["resist_magica"] > 0 or it["ouro_total"] < 1000:
            continue
        v, a = it["vida"] * p.c_H, it["armadura"] * p.c_A
        if v + a <= 0:
            continue
        prop = v / (v + a)
        candidatos.append({**it, "proporcao_vida_pct": round(100 * prop, 1),
                           "distancia": abs(prop - alvo)})
    candidatos.sort(key=lambda i: (i["distancia"], -i["eficiencia_defensiva_pct"]))
    return candidatos[:n]


FORMULAS = modelo.formulas_latex()


def calcular(p: modelo.Parametros, ctx: dict) -> dict:
    r = modelo.otimizar(p)
    cv = modelo.curva(p, n=201)
    cv["df"] = np.asarray(modelo.df(p, np.array(cv["x"])), dtype=float).tolist()
    return {
        "entrada": {**asdict(p), **ctx},
        "resultado": r.to_dict(),
        "curva": cv,
        "sensibilidade": modelo.sensibilidade_pf(p, n=41),
        "equacao_critica": modelo.equacao_pontos_criticos(p),
        "formulas": FORMULAS,
        "equivalencia": equivalencia_itens(p, r),
        "itens_parecidos": itens_parecidos(p, r),
    }


def linha_para_banco(p: modelo.Parametros, ctx: dict, r: modelo.Resultado, nome: str | None,
                     criado_em: str | None = None) -> dict:
    return {**asdict(p), "nome": nome, "campeao": ctx.get("campeao"), "nivel": ctx.get("nivel"),
            "patch": ctx.get("patch"), "x_otimo": r.x_otimo, "ouro_armadura": r.ouro_armadura,
            "H_otimo": r.H_otimo, "A_otimo": r.A_otimo, "f_otimo": r.f_otimo, "tipo": r.tipo,
            "criado_em": criado_em}


# ------------------------------------------------------------ importação
def _num(v, padrao=None):
    if v is None or (isinstance(v, str) and v.strip() == ""):
        return padrao
    return float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)


def ler_arquivo_importacao(nome: str, conteudo: bytes) -> list[dict]:
    texto = conteudo.decode("utf-8-sig")
    if nome.lower().endswith(".json") or texto.lstrip().startswith(("[", "{")):
        bruto = json.loads(texto)
        linhas = bruto.get("cenarios", []) if isinstance(bruto, dict) else bruto
        if not isinstance(linhas, list):
            raise ValueError("JSON inválido: esperado uma lista de cenários.")
        return linhas
    primeira = texto.splitlines()[0] if texto else ""
    sep = ";" if primeira.count(";") > primeira.count(",") else ","
    return list(csv.DictReader(io.StringIO(texto), delimiter=sep))


def importar_linha(bruta: dict, vo: dict) -> dict:
    """Recalcula o cenário a partir das ENTRADAS (não confia no resultado do arquivo)."""
    for obrig in ("H0", "A0", "G"):
        if _num(bruta.get(obrig)) is None:
            raise ValueError(f"falta o campo {obrig}")
    p = modelo.Parametros(
        H0=_num(bruta["H0"]), A0=_num(bruta["A0"]), G=_num(bruta["G"]),
        MR=_num(bruta.get("MR"), 0.0), p_f=_num(bruta.get("p_f"), 1.0),
        p_m=_num(bruta.get("p_m"), 0.0), p_v=_num(bruta.get("p_v"), 0.0),
        c_H=_num(bruta.get("c_H"), vo["c_H"]), c_A=_num(bruta.get("c_A"), vo["c_A"]),
    )
    r = modelo.otimizar(p)  # valida e recalcula
    nivel = _num(bruta.get("nivel"))
    ctx = {"campeao": bruta.get("campeao") or None,
           "nivel": int(nivel) if nivel is not None else None,
           "patch": bruta.get("patch") or vo["versao"]}
    return linha_para_banco(p, ctx, r, bruta.get("nome") or None, bruta.get("criado_em") or None)


# --------------------------------------------------------------------- app
def criar_app(caminho_db: Path | str = DB_PADRAO) -> FastAPI:
    app = FastAPI(
        title="Vida Efetivada (League of Legends)",
        description="Divide o ouro entre Vida e Armadura maximizando a vida efetiva (SymPy).",
        version="1.0.0",
    )
    repo = Repositorio(caminho_db)
    app.state.repo = repo

    # ---- tratamento de erros: sempre {"erro": "mensagem clara"} ----
    @app.exception_handler(RequestValidationError)
    async def _validacao(_: Request, exc: RequestValidationError):
        msgs = [traduzir_erro(e) for e in exc.errors()]
        log.warning("validação: %s", msgs)
        return JSONResponse(status_code=422, content={"erro": " ".join(msgs), "detalhes": msgs})

    @app.exception_handler(ValueError)
    async def _valor(_: Request, exc: ValueError):
        log.warning("entrada inválida: %s", exc)
        return JSONResponse(status_code=422, content={"erro": str(exc)})

    @app.exception_handler(dados.NaoEncontrado)
    async def _nao_encontrado(_: Request, exc: dados.NaoEncontrado):
        log.warning("não encontrado: %s", exc)
        return JSONResponse(status_code=404, content={"erro": str(exc)})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"erro": str(exc.detail)})

    @app.exception_handler(Exception)
    async def _interno(_: Request, exc: Exception):
        log.exception("erro inesperado")
        return JSONResponse(status_code=500,
                            content={"erro": "Erro interno no servidor. Veja logs/app.log."})

    @app.middleware("http")
    async def _log_requisicoes(request: Request, call_next):
        t0 = time.perf_counter()
        resp = await call_next(request)
        if request.url.path.startswith("/api"):
            log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path,
                     resp.status_code, 1000 * (time.perf_counter() - t0))
        else:
            # front end: o navegador sempre confere se o arquivo mudou (evita CSS/JS velho)
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    # ---- dados do jogo ----
    @app.get("/api/health")
    def saude():
        return {"status": "ok", "patch": dados.valores_ouro()["versao"]}

    @app.get("/api/champions")
    def listar_campeoes():
        return [{"id": c["id"], "nome": c["nome"], "titulo": c["titulo"], "classes": c["classes"],
                 "ataque": c["ataque"], "magia": c["magia"]}
                for c in sorted(dados.campeoes().values(), key=lambda c: c["nome"])]

    @app.get("/api/team-damage")
    def dano_do_time(ids: str = Query(..., description="ids separados por vírgula")):
        lista = [i for i in ids.split(",") if i.strip()]
        return dados.dano_do_time(lista)

    @app.get("/api/champions/{campeao}")
    def status_do_campeao(campeao: str, nivel: int = Query(1, ge=1, le=18)):
        c = dados.buscar_campeao(campeao)
        return {**c, "nivel": nivel, **dados.status_campeao(c["id"], nivel)}

    @app.get("/api/items")
    def listar_itens():
        desc = dados.descricoes_itens()
        return [{**i, **desc.get(i["id"], {})} for i in dados.itens()]

    @app.get("/api/gold-values")
    def valores_de_ouro():
        return dados.valores_ouro()

    # ---- otimização ----
    @app.post("/api/optimize")
    def otimizar(e: EntradaOtimizar):
        p, ctx = resolver_parametros(e)
        resp = calcular(p, ctx)
        r = resp["resultado"]
        log.info("otimizar campeao=%s G=%.0f p_f=%.2f -> x*=%.1f f*=%.1f (%s)",
                 ctx.get("campeao"), p.G, p.p_f, r["x_otimo"], r["f_otimo"], r["tipo"])
        return resp

    @app.post("/api/compare-items")
    def comparar_itens(e: EntradaComparar):
        p, ctx = resolver_parametros(e)
        linhas = itens_reais.comparar(p, e.itens)
        log.info("comparar %d itens campeao=%s -> melhor %s", len(linhas), ctx.get("campeao"),
                 linhas[0]["nome"])
        return {"entrada": {**asdict(p), **ctx},
                "vida_efetiva_antes": modelo.vida_efetiva(p.H0, p.A0, p.MR, p.p_f, p.p_m, p.p_v),
                "ganho_por_ouro": modelo.ganho_por_ouro(p, p.H0, p.A0),
                "itens": linhas}

    @app.post("/api/best-build")
    def melhor_build(e: EntradaBuild):
        p, ctx = resolver_parametros(e)
        p.validar()
        r = itens_reais.melhor_build(p, incluir_rm=e.incluir_rm)
        log.info("melhor build G=%.0f -> %d combinações avaliadas", p.G, r["combinacoes_avaliadas"])
        return r

    # ---- cenários (persistência) ----
    @app.get("/api/scenarios")
    def listar_cenarios():
        return app.state.repo.listar()

    @app.post("/api/scenarios", status_code=201)
    def salvar_cenario(e: EntradaOtimizar):
        p, ctx = resolver_parametros(e)
        r = modelo.otimizar(p)
        novo_id = app.state.repo.inserir(linha_para_banco(p, ctx, r, e.nome))
        log.info("cenário %d salvo (%s)", novo_id, e.nome)
        return app.state.repo.obter(novo_id)

    @app.get("/api/scenarios/export")
    def exportar(formato: str = Query("json", pattern="^(json|csv)$")):
        linhas = app.state.repo.listar()
        carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
        if formato == "json":
            corpo = json.dumps({"exportado_em": datetime.now().isoformat(timespec="seconds"),
                                "patch": dados.valores_ouro()["versao"], "cenarios": linhas},
                               ensure_ascii=False, indent=2)
            tipo = "application/json"
        else:
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=COLUNAS)
            w.writeheader()
            w.writerows(linhas)
            corpo, tipo = buf.getvalue(), "text/csv; charset=utf-8"
        log.info("exportados %d cenários (%s)", len(linhas), formato)
        return Response(content=corpo, media_type=tipo, headers={
            "Content-Disposition": f'attachment; filename="cenarios-{carimbo}.{formato}"'})

    @app.post("/api/scenarios/import")
    async def importar(arquivo: UploadFile = File(...)):
        conteudo = await arquivo.read(TAMANHO_MAX_IMPORTACAO + 1)
        if len(conteudo) > TAMANHO_MAX_IMPORTACAO:
            raise HTTPException(413, "Arquivo grande demais (máximo 2 MB).")
        try:
            linhas = ler_arquivo_importacao(arquivo.filename or "", conteudo)
        except (UnicodeDecodeError, json.JSONDecodeError, csv.Error) as exc:
            raise ValueError(f"Não consegui ler o arquivo: {exc}") from exc
        vo = dados.valores_ouro()
        ids, erros = [], []
        for n, bruta in enumerate(linhas, start=1):
            try:
                ids.append(app.state.repo.inserir(importar_linha(bruta, vo)))
            except (ValueError, TypeError) as exc:
                erros.append({"linha": n, "erro": str(exc)})
        log.info("importação: %d ok, %d com erro", len(ids), len(erros))
        return {"importados": len(ids), "ids": ids, "erros": erros}

    @app.get("/api/scenarios/{cenario_id}")
    def obter_cenario(cenario_id: int):
        c = app.state.repo.obter(cenario_id)
        if c is None:
            raise HTTPException(404, f"Cenário {cenario_id} não existe.")
        return c

    @app.delete("/api/scenarios/{cenario_id}", status_code=204)
    def excluir_cenario(cenario_id: int):
        if not app.state.repo.excluir(cenario_id):
            raise HTTPException(404, f"Cenário {cenario_id} não existe.")
        log.info("cenário %d excluído", cenario_id)
        return Response(status_code=204)

    # ---- fotos e ícones do snapshot (se não existirem, o front usa a CDN da Riot) ----
    imagens = RAIZ / "data" / "raw" / dados.valores_ouro()["versao"] / "img"
    app.mount("/dd", StaticFiles(directory=imagens, check_dir=False), name="imagens")

    # ---- front end (por último, para não esconder as rotas /api) ----
    app.mount("/", StaticFiles(directory=FRONT, html=True), name="front")
    return app


app = criar_app()
