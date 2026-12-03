"""API local de consulta e importação de indicadores consolidados."""

import logging
import math
import threading
import time
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Body, FastAPI, HTTPException, Path, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.agent_config import ConfigError, ExternalServiceError, LimiteExcedido, get_settings
from src.agent_schemas import PassoSaida, PerguntaEntrada, RespostaAgenteSaida
from src.agent_service import build_agent, perguntar
from src.llm_schemas import TextoEntrada, TextoResposta
from src.llm_service import (
    EntradaLonga,
    Indisponivel,
    Ocupado,
    ServicoResumoLocal,
    TempoExcedido,
)
from src.api_data_access import adicionar_dados_complementares, carregar_dados_complementares, montar_registros
from src.data_access import (
    ESTADO_POR_UF,
    ColetaNaoPermitida,
    FalhaGravacao,
    FonteIndisponivel,
    FonteLimitada,
    TempoColetaExcedido,
    carregar_dados_processados,
    carregar_idh_uf,
    carregar_municipios_ibge,
    coletar_idh_wikipedia,
)
from src.data_processing import REGIAO_POR_UF, calcular_representatividade, normalizar_registros

logger = logging.getLogger(__name__)
Regiao = Literal["Norte", "Nordeste", "Sudeste", "Sul", "Centro-Oeste"]
INTERVALO_MINIMO_COLETA_S = 60.0
_coleta_lock = threading.Lock()
_ultima_coleta: float | None = None


class RegistroEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    Ano: int = Field(ge=1, le=9999, strict=True)
    UF: str = Field(min_length=1)
    Sigla: str = Field(min_length=2, max_length=2)
    Regiao: Regiao
    Atendimento_Agua: float = Field(ge=0, le=100, strict=True)
    Atendimento_Esgoto: float = Field(ge=0, le=100, strict=True)
    Pop_Sem_Saneamento_Milhoes: float = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def validar_registro(self):
        normalizado = normalizar_registros([self.model_dump()])[0]
        self.Sigla = normalizado["Sigla"]
        return self


class RegistroSaida(RegistroEntrada):
    Deficit_Agua: float
    Deficit_Esgoto: float
    Score_Prioridade: float
    Origem: Literal["oficial", "complementar"]
    Importado_Em: str | None = None


class DadosResposta(BaseModel):
    fontes: list[str]
    registros: list[RegistroSaida]


class RepresentatividadeItem(BaseModel):
    Sigla: str
    Regiao: str
    Municipios_Informantes: int
    Municipios_IBGE: int
    Representatividade: float


class RepresentatividadeResposta(BaseModel):
    ano: int
    fonte_ibge: str
    coletado_em: str | None = None
    itens: list[RepresentatividadeItem]


class EtapaColeta(BaseModel):
    nome: str
    status: Literal["ok", "erro"]
    detalhe: str
    ms: int


class ColetaResposta(BaseModel):
    etapas: list[EtapaColeta]
    total_ufs: int
    revid: int | None
    ano_referencia: int
    coletado_em: str
    atribuicao: str


class IdhItem(BaseModel):
    Sigla: str
    UF: str
    Regiao: str
    IDH: float


class IdhResposta(BaseModel):
    fonte: str
    titulo: str | None = None
    url_artigo: str | None = None
    licenca: str
    atribuicao: str
    revid: int | None
    ano_referencia: int
    coletado_em: str | None = None
    itens: list[IdhItem]


@asynccontextmanager
async def lifespan(app):
    app.state.llm = None
    app.state.agente = None
    app.state.modelo_agente = None
    try:
        app.state.agente = build_agent()
        app.state.modelo_agente = get_settings().model_name
    except ConfigError as exc:
        logger.warning("Agente desativado: %s", exc)
    except Exception:
        logger.exception("Agente indisponível no carregamento")
    try:
        servico = ServicoResumoLocal()
        servico.carregar()
        app.state.llm = servico
    except Exception:
        logger.exception("Modelo local indisponível no carregamento")
    try:
        yield
    finally:
        if app.state.llm is not None:
            app.state.llm.fechar()


app = FastAPI(lifespan=lifespan, title="Saneamento em Foco", version="4.0.0", description="Consulta de indicadores urbanos e importação complementar, com proveniência explícita.")


@app.exception_handler(RequestValidationError)
async def entrada_invalida(request, exc):
    # Não ecoar valores como NaN/Infinity, que não podem ser serializados em JSON.
    detalhes = [
        {campo: erro[campo] for campo in ("loc", "msg", "type")}
        for erro in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detalhes})


@app.get("/dados", response_model=DadosResposta, responses={503: {"description": "Cache oficial ausente"}, 500: {"description": "Falha de leitura ou formato inválido"}})
def consultar_dados(
    ano: Annotated[int | None, Query(ge=1, le=9999)] = None,
    regiao: Regiao | None = None,
):
    """Consulta dados oficiais e complementares sem executar coleta externa."""
    try:
        fontes, registros = montar_registros(carregar_dados_processados, carregar_dados_complementares)
        resposta = DadosResposta(fontes=fontes, registros=registros)
    except FileNotFoundError as exc:
        raise HTTPException(503, "Cache oficial ausente. Execute a preparação dos dados.") from exc
    except (OSError, ValueError) as exc:
        logger.exception("Falha ao ler dados de saneamento")
        raise HTTPException(500, "Não foi possível ler os arquivos de dados; verifique formato e permissões.") from exc
    resposta.registros = [item for item in resposta.registros if (ano is None or item.Ano == ano) and (regiao is None or item.Regiao == regiao)]
    return resposta


@app.get(
    "/representatividade",
    response_model=RepresentatividadeResposta,
    responses={
        404: {"description": "Ano sem municípios informantes"},
        503: {"description": "Cache oficial ou contagem do IBGE ausente"},
        500: {"description": "Falha de leitura ou formato inválido"},
    },
)
def consultar_representatividade(ano: Annotated[int | None, Query(ge=1, le=9999)] = None):
    """Compara municípios informantes do SNIS com o total de municípios do IBGE por UF."""
    try:
        cache = carregar_dados_processados()
        informantes = cache.get("municipios_informantes")
        if informantes is None:
            raise FileNotFoundError("Cache sem 'municipios_informantes'.")
        ibge = carregar_municipios_ibge()
        if not isinstance(informantes, list):
            raise ValueError("'municipios_informantes' deve ser uma lista.")
        anos = {item["Ano"] for item in informantes}
        if ano is None:
            if not anos:
                raise HTTPException(404, "Nenhum ano com municípios informantes no cache.")
            ano = max(anos)
        if ano not in anos:
            raise HTTPException(404, f"Sem municípios informantes do SNIS em {ano}.")
        itens = calcular_representatividade(informantes, ibge["municipios_por_uf"], ano)
        return RepresentatividadeResposta(
            ano=ano,
            fonte_ibge=str(ibge.get("fonte", "IBGE Localidades")),
            coletado_em=ibge.get("coletado_em"),
            itens=itens,
        )
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(503, "Dados de representatividade ausentes. Execute make data e make ibge.") from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.exception("Falha ao ler dados de representatividade")
        raise HTTPException(500, "Não foi possível ler os arquivos de representatividade; verifique formato e permissões.") from exc


@app.post(
    "/coleta/idh",
    response_model=ColetaResposta,
    responses={
        409: {"description": "Coleta em andamento"},
        429: {"description": "Intervalo mínimo entre coletas ou limite da fonte"},
        502: {"description": "Fonte indisponível, robots.txt restritivo ou HTML fora do esperado"},
        504: {"description": "Fonte não respondeu no prazo"},
        500: {"description": "Falha ao gravar o resultado"},
    },
)
def coletar_idh():
    """Coleta o IDH por UF na Wikipédia (API action=parse + Beautiful Soup) e grava o arquivo local."""
    global _ultima_coleta
    if not _coleta_lock.acquire(blocking=False):
        raise HTTPException(409, "Coleta em andamento. Aguarde o término.")
    try:
        agora = time.monotonic()
        if _ultima_coleta is not None and agora - _ultima_coleta < INTERVALO_MINIMO_COLETA_S:
            restante = math.ceil(INTERVALO_MINIMO_COLETA_S - (agora - _ultima_coleta))
            raise HTTPException(
                429,
                f"Aguarde {restante} s: o intervalo mínimo entre coletas é de {int(INTERVALO_MINIMO_COLETA_S)} s.",
                headers={"Retry-After": str(restante)},
            )
        _ultima_coleta = agora
        try:
            return coletar_idh_wikipedia()
        except FonteLimitada as exc:
            espera = str(math.ceil(exc.retry_after))
            raise HTTPException(429, f"{exc} Tente novamente em {espera} s.", headers={"Retry-After": espera}) from exc
        except TempoColetaExcedido as exc:
            raise HTTPException(504, str(exc)) from exc
        except (ColetaNaoPermitida, FonteIndisponivel) as exc:
            raise HTTPException(502, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(502, f"A página mudou ou trouxe dados inválidos: {exc}") from exc
        except FalhaGravacao as exc:
            logger.exception("Falha ao gravar o IDH coletado")
            raise HTTPException(500, str(exc)) from exc
    finally:
        _coleta_lock.release()


@app.get(
    "/contexto/idh",
    response_model=IdhResposta,
    responses={503: {"description": "IDH ainda não coletado"}, 500: {"description": "Arquivo inválido"}},
)
def consultar_idh():
    """IDH-M por UF coletado da Wikipédia: contexto ESG que não entra no score."""
    try:
        payload = carregar_idh_uf()
    except FileNotFoundError as exc:
        raise HTTPException(503, "IDH ainda não coletado. Use a página Coleta web ou make idh.") from exc
    except (OSError, ValueError) as exc:
        logger.exception("Falha ao ler o IDH por UF")
        raise HTTPException(500, "Não foi possível ler o arquivo de IDH; verifique formato e permissões.") from exc
    return IdhResposta(
        fonte=str(payload.get("fonte", "Wikipédia")),
        titulo=payload.get("titulo"),
        url_artigo=payload.get("url_artigo"),
        licenca=str(payload.get("licenca", "CC BY-SA 4.0")),
        atribuicao=str(payload.get("atribuicao", "")),
        revid=payload.get("revid"),
        ano_referencia=payload["ano_referencia"],
        coletado_em=payload.get("coletado_em"),
        itens=[
            IdhItem(Sigla=sigla, UF=ESTADO_POR_UF[sigla], Regiao=REGIAO_POR_UF[sigla], IDH=valor)
            for sigla, valor in sorted(payload["idh_por_uf"].items())
        ],
    )


@app.post("/dados", status_code=201, response_model=DadosResposta, responses={500: {"description": "Falha de leitura ou gravação complementar"}})
def importar_dados(registros: Annotated[list[RegistroEntrada], Body(min_length=1)]):
    """Acrescenta um lote complementar; repetições geram novos registros."""
    try:
        novos = adicionar_dados_complementares([item.model_dump() for item in registros])
    except (OSError, ValueError) as exc:
        logger.exception("Falha ao persistir dados complementares")
        raise HTTPException(500, "Não foi possível persistir o lote complementar; verifique formato e permissões.") from exc
    return {"fontes": ["Importação complementar via API"], "registros": novos}


@app.post(
    "/processar_texto",
    response_model=TextoResposta,
    responses={
        422: {"description": "Entrada inválida"},
        503: {"description": "Modelo indisponível ou ocupado"},
        504: {"description": "Prazo excedido"},
        500: {"description": "Falha interna"},
    },
)
def processar_texto(entrada: TextoEntrada):
    inicio = time.monotonic()
    try:
        servico = getattr(app.state, "llm", None)
        if servico is None:
            raise Indisponivel(
                "Modelo indisponível. Execute make download-model e reinicie a API."
            )
        resultado = servico.resumir(entrada.texto)
        return TextoResposta(
            texto_processado=entrada.texto,
            resultado=resultado,
            fonte=entrada.fonte,
            modelo=servico.modelo,
            revisao=servico.revisao,
            tempo_processamento_ms=int((time.monotonic() - inicio) * 1000),
        )
    except (Indisponivel, Ocupado) as exc:
        raise HTTPException(503, str(exc)) from exc
    except EntradaLonga as exc:
        raise HTTPException(422, str(exc)) from exc
    except TempoExcedido as exc:
        raise HTTPException(504, str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Falha interna na inferência")
        raise HTTPException(500, "Falha interna ao gerar resumo.") from exc
    finally:
        logger.info("Processamento de resumo encerrado em %.3fs", time.monotonic() - inicio)


@app.post(
    "/agente",
    response_model=RespostaAgenteSaida,
    responses={
        422: {"description": "Entrada inválida"},
        429: {"description": "Limite de requisições do provedor"},
        502: {"description": "Falha do provedor de LLM"},
        503: {"description": "Agente não configurado"},
        500: {"description": "Falha interna"},
    },
)
def consultar_agente(entrada: PerguntaEntrada):
    inicio = time.monotonic()
    agente = getattr(app.state, "agente", None)
    if agente is None:
        raise HTTPException(503, "Configure GROQ_API_KEY no .env e reinicie a API.")
    try:
        resposta = perguntar(agente, entrada.mensagem, entrada.thread_id)
    except LimiteExcedido as exc:
        raise HTTPException(429, str(exc)) from exc
    except ExternalServiceError as exc:
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:
        logger.exception("Falha interna no agente")
        novo = uuid4().hex
        raise HTTPException(500, f"Falha interna no agente. Inicie uma nova conversa (thread_id sugerido: {novo}).") from exc
    return RespostaAgenteSaida(
        resposta=resposta.texto,
        passos=[PassoSaida(ferramenta=p.ferramenta, entrada=p.entrada, saida=p.saida) for p in resposta.passos],
        modelo=getattr(app.state, "modelo_agente", None) or get_settings().model_name,
        thread_id=entrada.thread_id,
        tempo_processamento_ms=int((time.monotonic() - inicio) * 1000),
    )


@app.delete("/agente/{thread_id}", status_code=204, responses={503: {"description": "Agente não configurado"}})
def limpar_agente(thread_id: Annotated[str, Path(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]):
    """Descarta a memória de uma conversa."""
    agente = getattr(app.state, "agente", None)
    if agente is None:
        raise HTTPException(503, "Configure GROQ_API_KEY no .env e reinicie a API.")
    agente.checkpointer.delete_thread(thread_id)
