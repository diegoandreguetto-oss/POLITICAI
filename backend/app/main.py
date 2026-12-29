"""API do POLITIC AI (FastAPI).

Fluxo de segurança:
1. O navegador autentica no Supabase Auth e envia `Authorization: Bearer <token>`.
2. A API valida o token no Supabase (auth.py) e obtém o id do usuário.
3. Cada consulta roda numa transação como papel `authenticated` com as claims do usuário
   (db.py), portanto sob as políticas RLS. A UF do escopo vem do perfil no banco.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Iterator, Optional
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from . import detalhe as det
from . import queries as q
from .auth import AuthError, AuthUser, SupabaseTokenVerifier, TokenVerifier
from .config import Settings, get_settings
from .db import Database
from .reports import FORMATOS, Relatorio

log = logging.getLogger("politicai.api")
UF_RE = re.compile(r"^[A-Za-z]{2}$")


class RateLimiter:
    """Limite simples por usuário/IP em janela de 60 s (memória do processo)."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] < now - 60:
                dq.popleft()
            if len(dq) >= self.per_minute:
                return False
            dq.append(now)
            if len(self._hits) > 50000:
                self._hits.clear()
            return True


class EscolhaUF(BaseModel):
    uf: str = Field(min_length=2, max_length=2)
    confirmacao: bool = Field(description="Deve ser true: o usuário confirmou que a UF é definitiva.")


class TrocaUF(BaseModel):
    uf: str = Field(min_length=2, max_length=2)
    justificativa: str = Field(min_length=15, max_length=2000)


class Bloqueio(BaseModel):
    bloquear: bool
    justificativa: str = Field(min_length=15, max_length=2000)


def create_app(settings: Optional[Settings] = None,
               verifier: Optional[TokenVerifier] = None,
               database: Optional[Database] = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.db is None:
            app.state.db = Database(settings.database_url, settings.statement_timeout_ms,
                                    sync_auth_users=settings.auth_users_sync)
        if app.state.verifier is None:
            app.state.verifier = SupabaseTokenVerifier(settings)
        app.state.db.open()
        yield
        app.state.db.close()

    app = FastAPI(title="POLITIC AI API", version="0.2.0", lifespan=lifespan)
    app.state.db = database
    app.state.verifier = verifier
    app.state.limiter = RateLimiter(settings.rate_limit_per_minute)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.frontend_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"],
        max_age=600,
    )

    @app.middleware("http")
    async def cabecalhos_seguranca(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ------------------------------------------------------------------ erros
    @app.exception_handler(psycopg.errors.InsufficientPrivilege)
    async def _sem_permissao(_, exc):
        return JSONResponse(status_code=403, content={"detail": _msg(exc)})

    @app.exception_handler(psycopg.errors.InvalidParameterValue)
    async def _invalido(_, exc):
        return JSONResponse(status_code=400, content={"detail": _msg(exc)})

    @app.exception_handler(psycopg.errors.CheckViolation)
    async def _check(_, exc):
        return JSONResponse(status_code=400, content={"detail": "Valor inválido."})

    @app.exception_handler(psycopg.errors.NoDataFound)
    async def _nao_encontrado(_, exc):
        return JSONResponse(status_code=404, content={"detail": _msg(exc)})

    @app.exception_handler(psycopg.errors.QueryCanceled)
    async def _timeout(_, exc):
        return JSONResponse(status_code=504, content={"detail": "Consulta excedeu o tempo limite. Refine os filtros."})

    @app.exception_handler(q.QueryError)
    async def _consulta(_, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    # ------------------------------------------------------------ dependências
    def usuario(request: Request, authorization: str = Header(default="")) -> AuthUser:
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "Faça login.")
        try:
            user = request.app.state.verifier(authorization[7:].strip())
        except AuthError as exc:
            raise HTTPException(401, str(exc)) from None
        if not request.app.state.limiter.check(user.id):
            raise HTTPException(429, "Muitas requisições. Aguarde um minuto.")
        return user

    def conexao(request: Request, user: AuthUser = Depends(usuario)) -> Iterator[psycopg.Connection]:
        with request.app.state.db.as_user(user) as conn:
            yield conn

    def perfil(conn=Depends(conexao)) -> q.Perfil:
        p = q.perfil(conn)
        if p is None:
            raise HTTPException(403, "Perfil inexistente.")
        if p.blocked:
            raise HTTPException(403, "Usuário bloqueado.")
        return p

    def escopo_uf(p: q.Perfil = Depends(perfil), uf: Optional[str] = Query(default=None)) -> str:
        """UF das consultas: a do perfil (usuário comum) ou a escolhida (administrador)."""
        if p.is_admin:
            if not uf or not UF_RE.match(uf):
                raise HTTPException(400, "Administrador: informe o parâmetro uf.")
            return uf.upper()
        if not p.uf:
            raise HTTPException(403, "Escolha e confirme sua UF antes de pesquisar.")
        if uf and uf.upper() != p.uf:
            raise HTTPException(403, "Acesso permitido somente à sua UF.")
        return p.uf

    def admin(p: q.Perfil = Depends(perfil)) -> q.Perfil:
        if not p.is_admin:
            raise HTTPException(403, "Apenas administradores.")
        return p

    # ------------------------------------------------------------------ rotas
    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/me")
    def me(conn=Depends(conexao), user: AuthUser = Depends(usuario)):
        p = q.perfil(conn)
        return {
            "user_id": user.id, "email": user.email,
            "uf": p.uf if p else None, "bloqueado": p.blocked if p else False,
            "admin": p.is_admin if p else False,
        }

    @app.post("/me/uf")
    def escolher_uf(body: EscolhaUF, conn=Depends(conexao)):
        if not body.confirmacao:
            raise HTTPException(400, "Confirme que a UF é definitiva.")
        if not UF_RE.match(body.uf):
            raise HTTPException(400, "UF inválida.")
        return q.selecionar_uf(conn, body.uf.upper())

    @app.get("/ufs")
    def ufs(conn=Depends(conexao)):
        return q.listar_ufs(conn)

    @app.get("/eleicoes")
    def eleicoes(conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return q.listar_eleicoes(conn)

    @app.get("/cargos")
    def cargos(conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return q.listar_cargos(conn)

    @app.get("/municipios")
    def municipios(busca: Optional[str] = Query(None, max_length=80),
                   conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return q.listar_municipios(conn, uf, busca)

    @app.get("/candidatos")
    def candidatos(
        ano: int = Query(..., ge=2012, le=2100),
        cd_eleicao: Optional[int] = None, cd_cargo: Optional[int] = None,
        nome: Optional[str] = Query(None, max_length=120), numero: Optional[int] = Query(None, ge=1, le=99999),
        partido: Optional[str] = Query(None, max_length=20), cd_municipio: Optional[int] = None,
        turno: int = Query(1, ge=1, le=2), page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
        conn=Depends(conexao), uf: str = Depends(escopo_uf),
    ):
        return q.buscar_candidatos(conn, uf, ano, cd_eleicao, cd_cargo, nome, numero, partido,
                                   cd_municipio, turno, page, page_size)

    @app.get("/candidatos/{ano}/{sq_candidato}")
    def candidato(ano: int, sq_candidato: int, conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        painel = q.painel_candidato(conn, uf, ano, sq_candidato)
        if painel is None:
            raise HTTPException(404, "Candidato não encontrado no seu escopo.")
        return painel

    @app.get("/candidatos/{ano}/{sq_candidato}/ficha")
    def candidato_ficha(ano: int, sq_candidato: int, conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        ficha = det.ficha(conn, uf, ano, sq_candidato)
        if ficha is None:
            raise HTTPException(404, "Candidato não encontrado no seu escopo.")
        return ficha

    @app.get("/candidatos/{ano}/{sq_candidato}/detalhe")
    def candidato_detalhe(
        ano: int, sq_candidato: int, cd_municipio: int, nivel: str = Query("bairro", pattern="^(bairro|local|secao)$"),
        turno: int = Query(1, ge=1, le=2), bairro: Optional[str] = Query(None, max_length=200),
        zona: Optional[int] = Query(None, ge=0, le=9999), nr_local: Optional[int] = Query(None, ge=0, le=999999),
        ordem: int = Query(1, ge=1, le=99), conn=Depends(conexao), uf: str = Depends(escopo_uf),
    ):
        dados = det.detalhe(conn, uf, ano, sq_candidato, turno, cd_municipio, nivel, bairro, zona, nr_local, ordem)
        if dados is None:
            raise HTTPException(404, "Candidato não encontrado no seu escopo.")
        return dados

    @app.get("/fotos")
    def fotos(ano: int = Query(..., ge=2012, le=2100), sqs: str = Query(..., max_length=4000),
              conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return det.fotos(conn, uf, ano, sqs)

    @app.get("/ranking")
    def ranking(ano: int, cd_eleicao: int, cd_cargo: int, turno: int = Query(1, ge=1, le=2),
                cd_municipio: Optional[int] = None, partido: Optional[str] = Query(None, max_length=20),
                page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return q.ranking(conn, uf, ano, cd_eleicao, turno, cd_cargo, cd_municipio, partido, page, page_size)

    @app.get("/partidos")
    def partidos(ano: int, cd_eleicao: int, cd_cargo: int, turno: int = Query(1, ge=1, le=2),
                 cd_municipio: Optional[int] = None, conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return q.partidos(conn, uf, ano, cd_eleicao, turno, cd_cargo, cd_municipio)

    @app.get("/totais")
    def totais(ano: int, cd_eleicao: int, cd_cargo: int, turno: int = Query(1, ge=1, le=2),
               cd_municipio: Optional[int] = None, conn=Depends(conexao), uf: str = Depends(escopo_uf)):
        return q.totais(conn, uf, ano, cd_eleicao, turno, cd_cargo, cd_municipio)

    # ------------------------------------------------------------- relatórios
    @app.get("/relatorios/{tipo}")
    def relatorio(
        tipo: str,
        formato: str = Query("csv", pattern="^(csv|xlsx|pdf)$"),
        ano: int = Query(..., ge=2012, le=2100),
        cd_eleicao: Optional[int] = None, cd_cargo: Optional[int] = None,
        turno: int = Query(1, ge=1, le=2), cd_municipio: Optional[int] = None,
        partido: Optional[str] = Query(None, max_length=20), sq_candidato: Optional[int] = None,
        nivel: str = Query("secao", pattern="^(bairro|local|secao)$"),
        conn=Depends(conexao), uf: str = Depends(escopo_uf),
    ):
        meta = {"UF (escopo autorizado)": uf, "Ano": ano, "Eleição (código TSE)": cd_eleicao,
                "Cargo (código)": cd_cargo, "Turno": turno, "Município (código TSE)": cd_municipio,
                "Partido": partido}
        if tipo == "ranking":
            if cd_eleicao is None or cd_cargo is None:
                raise HTTPException(400, "Informe cd_eleicao e cd_cargo.")
            dados = q.ranking(conn, uf, ano, cd_eleicao, turno, cd_cargo, cd_municipio, partido, 1, 200)
            itens = list(dados["itens"])
            pagina = 2
            while len(itens) < dados["total"] and pagina <= 50:
                itens += q.ranking(conn, uf, ano, cd_eleicao, turno, cd_cargo, cd_municipio, partido,
                                   pagina, 200)["itens"]
                pagina += 1
            rel = Relatorio("Ranking de candidatos", [
                ("posicao", "Posição"), ("nr_candidato", "Número"), ("nm_urna_candidato", "Nome de urna"),
                ("sg_partido", "Partido"), ("votos", "Votos nominais"),
                ("pct_votos_nominais", "% dos votos nominais"), ("situacao", "Situação")], itens, meta)
            conjunto = "votacao_candidato_munzona"
        elif tipo == "partidos":
            if cd_eleicao is None or cd_cargo is None:
                raise HTTPException(400, "Informe cd_eleicao e cd_cargo.")
            dados = q.partidos(conn, uf, ano, cd_eleicao, turno, cd_cargo, cd_municipio)
            rel = Relatorio("Votação por partido", [
                ("sg_partido", "Partido"), ("nr_partido", "Número"), ("candidatos", "Candidatos"),
                ("votos_nominais", "Votos nominais"), ("votos_legenda", "Votos de legenda"),
                ("votos_total", "Total")], dados["itens"], meta | {"Observação": dados["observacao"]})
            conjunto = "votacao_partido_munzona"
        elif tipo == "candidato":
            if sq_candidato is None:
                raise HTTPException(400, "Informe sq_candidato.")
            painel = q.painel_candidato(conn, uf, ano, sq_candidato)
            if painel is None:
                raise HTTPException(404, "Candidato não encontrado no seu escopo.")
            c = painel["candidato"]
            rel = Relatorio(f"Candidato: {c['nm_urna_candidato']} ({c['sg_partido']}) - {c['ds_cargo']}", [
                ("nr_turno", "Turno"), ("municipio", "Município"), ("cd_municipio_tse", "Código TSE"),
                ("votos", "Votos"), ("votos_nominais_cargo", "Votos nominais do cargo"),
                ("pct_votos_nominais", "% dos votos nominais")], painel["municipios"],
                meta | {"Observação": painel["observacao"]})
            conjunto = "votacao_candidato_munzona"
        elif tipo == "detalhe":
            if sq_candidato is None or cd_municipio is None:
                raise HTTPException(400, "Informe sq_candidato e cd_municipio.")
            dados = det.detalhe(conn, uf, ano, sq_candidato, turno, cd_municipio, nivel)
            if dados is None:
                raise HTTPException(404, "Candidato não encontrado no seu escopo.")
            c = det.candidato(conn, uf, ano, sq_candidato)
            colunas = {
                "bairro": [("bairro", "Bairro"), ("locais", "Locais"), ("secoes", "Seções")],
                "local": [("bairro", "Bairro"), ("nm_local", "Local de votação"), ("ds_endereco", "Endereço"),
                          ("nr_zona", "Zona"), ("secoes", "Seções")],
                "secao": [("bairro", "Bairro"), ("nm_local", "Local de votação"), ("nr_zona", "Zona"),
                          ("nr_secao", "Seção"), ("aptos", "Eleitores aptos")],
            }[nivel]
            rotulo = {"bairro": "bairro", "local": "local de votação", "secao": "seção"}[nivel]
            rel = Relatorio(f"{c['nm_urna_candidato']} ({c['sg_partido']}): votos por {rotulo}",
                            colunas + [("votos", "Votos"), ("votos_nominais_cargo", "Votos nominais do cargo"),
                                       ("pct_votos_nominais", "% dos votos nominais")],
                            dados["itens"], meta | {"Observação": dados["observacao"]})
            conjunto = "votacao_secao"
        else:
            raise HTTPException(404, "Tipo de relatório desconhecido (ranking, partidos, candidato, detalhe).")

        atualizacao = q.data_atualizacao(conn, conjunto, ano)
        rel.metadados["Dados atualizados em"] = (
            atualizacao["ultima_carga"].strftime("%Y-%m-%d %H:%M UTC") if atualizacao and atualizacao["ultima_carga"]
            else "sem carga registrada")
        if atualizacao and atualizacao.get("url"):
            rel.metadados["Arquivo de origem"] = atualizacao["url"]
        mime, gerar = FORMATOS[formato]
        nome = f"politicai_{tipo}_{uf}_{ano}.{formato}"
        return Response(gerar(rel), media_type=mime,
                        headers={"Content-Disposition": f'attachment; filename="{nome}"'})

    # --------------------------------------------------------------- admin
    @app.get("/admin/usuarios")
    def admin_usuarios(busca: Optional[str] = Query(None, max_length=120), page: int = 1, page_size: int = 50,
                       conn=Depends(conexao), _=Depends(admin)):
        return q.admin_listar_usuarios(conn, busca, page, page_size)

    @app.post("/admin/usuarios/{user_id}/uf")
    def admin_troca_uf(user_id: UUID, body: TrocaUF, conn=Depends(conexao), _=Depends(admin)):
        return q.admin_trocar_uf(conn, str(user_id), body.uf.upper(), body.justificativa)

    @app.post("/admin/usuarios/{user_id}/bloqueio")
    def admin_bloqueio(user_id: UUID, body: Bloqueio, conn=Depends(conexao), _=Depends(admin)):
        return q.admin_bloquear(conn, str(user_id), body.bloquear, body.justificativa)

    @app.get("/admin/auditoria")
    def admin_auditoria(conn=Depends(conexao), _=Depends(admin)):
        return q.admin_auditoria(conn)

    @app.get("/admin/cargas")
    def admin_cargas(conn=Depends(conexao), _=Depends(admin)):
        return q.admin_cargas(conn)

    return app


def _msg(exc: Exception) -> str:
    diag = getattr(exc, "diag", None)
    return (diag.message_primary if diag and diag.message_primary else "Operação não permitida.")


app = create_app()
