"""Coleta e persistência dos dados usados pelo painel.

O dashboard não faz chamadas externas. Este módulo é executado separadamente
para atualizar o cache local em ``data/processed``.
"""

from __future__ import annotations

import csv
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlencode
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

try:
    from src.data_processing import (
        REGIAO_POR_UF,
        consolidar_dados_urbanos,
        contar_municipios_informantes,
    )
except ModuleNotFoundError:
    from data_processing import (
        REGIAO_POR_UF,
        consolidar_dados_urbanos,
        contar_municipios_informantes,
    )


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROCESSED_PATH = PROJECT_ROOT / "data" / "processed" / "dados_saneamento.json"
MUNICIPAL_CSV_PATH = PROJECT_ROOT / "data" / "br_mdr_snis_municipio_agua_esgoto.csv"
MUNICIPIOS_WEB_PATH = PROJECT_ROOT / "data" / "processed" / "municipios_brasil_wikipedia.csv"
MUNICIPIOS_SAMPLE_PATH = PROJECT_ROOT / "data" / "municipios_brasil_wikipedia_amostra.csv"
MUNICIPIOS_WEB_URL = "https://pt.wikipedia.org/wiki/Lista_de_munic%C3%ADpios_do_Brasil"
ESTADO_POR_UF = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas",
    "BA": "Bahia", "CE": "Ceará", "DF": "Distrito Federal", "ES": "Espírito Santo",
    "GO": "Goiás", "MA": "Maranhão", "MT": "Mato Grosso", "MS": "Mato Grosso do Sul",
    "MG": "Minas Gerais", "PA": "Pará", "PB": "Paraíba", "PR": "Paraná",
    "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
    "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima", "SC": "Santa Catarina",
    "SP": "São Paulo", "SE": "Sergipe", "TO": "Tocantins",
}
IBGE_MUNICIPIOS_URL = (
    "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado"
)
IBGE_MUNICIPIOS_PATH = PROJECT_ROOT / "data" / "ibge_municipios_por_uf.json"
USER_AGENT = (
    "SaneamentoEmFoco/1.0 (educational project; "
    "https://github.com/juniorcarvalho/painel-saneamento)"
)
WIKIPEDIA_BASE_URL = "https://pt.wikipedia.org"
WIKIPEDIA_ROBOTS_URL = f"{WIKIPEDIA_BASE_URL}/robots.txt"
IDH_WIKIPEDIA_TITULO = "Lista de unidades federativas do Brasil por IDH"
IDH_WIKIPEDIA_API_URL = f"{WIKIPEDIA_BASE_URL}/w/api.php"
IDH_WIKIPEDIA_MAXLAG = 5
IDH_UF_PATH = PROJECT_ROOT / "data" / "idh_uf_wikipedia.json"
IDH_LICENCA = "CC BY-SA 4.0"
BRASILIA_AJUSTE = "ajuste documentado: Brasília/DF ausente nas tabelas da fonte"


def _get_json(url: str, timeout: int = 15) -> Any:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"API retornou HTTP {response.status}: {url}")
        return json.loads(response.read().decode("utf-8"))


def _get_text(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"Página retornou HTTP {response.status}: {url}")
        return response.read().decode("utf-8", errors="replace")


def _normalizar_texto(value: Any) -> str:
    return " ".join(str(value or "").replace("\xa0", " ").split())


def _normalizar_uf(value: Any) -> str:
    return _normalizar_texto(value).upper().strip("()[]")


def extrair_municipios_wikipedia(html: str) -> list[dict[str, str]]:
    """Extrai todos os municípios listados na página, agrupados por UF."""

    soup = BeautifulSoup(html, "html.parser")
    registros: list[dict[str, str]] = []
    # A página distribui os municípios em tabelas por faixa alfabética. As
    # tabelas seguintes não possuem a classe ``sortable``, portanto todas as
    # tabelas são percorridas e apenas links com o sufixo ``(UF)`` são aceitos.
    for table in soup.select("table"):
        for link in table.select("a[title]"):
            texto = _normalizar_texto(
                f"{link.get_text(' ', strip=True)} {link.next_sibling or ''}"
            )
            match = re.match(r"^(.*?)\s*\(([A-Z]{2})\)$", texto)
            if not match:
                continue
            municipio, uf = match.groups()
            registros.append(
                {
                    "municipio": municipio,
                    "uf": uf,
                    "estado": ESTADO_POR_UF.get(uf, ""),
                }
            )

    unicos: dict[tuple[str, str], dict[str, str]] = {}
    for registro in registros:
        chave = (registro["municipio"].casefold(), registro["uf"])
        unicos[chave] = registro
    # A página cita o Distrito Federal (Brasília) só no texto introdutório,
    # fora das tabelas. O registro entra como ajuste documentado.
    if registros and not any(item["uf"] == "DF" for item in unicos.values()):
        unicos[("brasília", "DF")] = {
            "municipio": "Brasília",
            "uf": "DF",
            "estado": ESTADO_POR_UF["DF"],
            "observacao": BRASILIA_AJUSTE,
        }
    return sorted(unicos.values(), key=lambda item: (item["uf"], item["municipio"]))


def coletar_municipios_wikipedia(url: str = MUNICIPIOS_WEB_URL) -> list[dict[str, str]]:
    """Baixa e normaliza a lista de municípios da fonte web configurada."""

    registros = extrair_municipios_wikipedia(_get_text(url))
    if not registros:
        raise ValueError("Nenhum município foi encontrado nas tabelas da Wikipédia.")
    return registros


def salvar_municipios_web(
    registros: list[dict[str, str]], path: Path = MUNICIPIOS_WEB_PATH
) -> Path:
    """Persiste a extração web em CSV UTF-8 para uso offline no dashboard."""

    campos = ("municipio", "uf", "estado", "observacao")
    validos = [
        {campo: _normalizar_texto(item.get(campo, "")) for campo in campos}
        for item in registros
        if _normalizar_texto(item.get("municipio")) and _normalizar_uf(item.get("uf"))
    ]
    if not validos:
        raise ValueError("A extração web não contém registros válidos.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=campos)
        writer.writeheader()
        writer.writerows(validos)
    return path


def carregar_municipios_web(path: Path | None = None) -> list[dict[str, str]]:
    """Carrega a coleta local ou, na sua ausência, a amostra incluída no projeto."""

    if path is None:
        path = MUNICIPIOS_WEB_PATH if MUNICIPIOS_WEB_PATH.exists() else MUNICIPIOS_SAMPLE_PATH
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def coletar_municipios_ibge(url: str = IBGE_MUNICIPIOS_URL) -> dict[str, int]:
    """Conta os municípios de cada UF na API de Localidades do IBGE."""

    dados = _get_json(url)
    if not isinstance(dados, list):
        raise ValueError("A API do IBGE deveria retornar uma lista de municípios.")
    contagem = Counter(
        str(item.get("UF-sigla", "")).strip().upper()
        for item in dados
        if isinstance(item, dict)
    )
    contagem.pop("", None)
    faltantes = sorted(set(REGIAO_POR_UF) - set(contagem))
    if faltantes:
        raise ValueError(f"Contagem do IBGE sem as UFs: {', '.join(faltantes)}.")
    return {sigla: contagem[sigla] for sigla in sorted(REGIAO_POR_UF)}


def salvar_municipios_ibge(
    contagem: dict[str, int], path: Path = IBGE_MUNICIPIOS_PATH
) -> Path:
    """Grava a contagem do IBGE com fonte, URL e data de coleta em UTC."""

    payload = {
        "fonte": "IBGE Localidades",
        "url": IBGE_MUNICIPIOS_URL,
        "coletado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "municipios_por_uf": contagem,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def carregar_municipios_ibge(path: Path = IBGE_MUNICIPIOS_PATH) -> dict[str, Any]:
    """Carrega e valida o arquivo local com a contagem de municípios do IBGE."""

    if not path.exists():
        raise FileNotFoundError(f"Contagem do IBGE não encontrada: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    contagem = payload.get("municipios_por_uf") if isinstance(payload, dict) else None
    if not isinstance(contagem, dict) or not all(
        isinstance(sigla, str) and isinstance(total, int) and not isinstance(total, bool) and total > 0
        for sigla, total in contagem.items()
    ):
        raise ValueError("Arquivo do IBGE inválido: esperado 'municipios_por_uf' com inteiros positivos.")
    return payload


# --- Coleta dinâmica do IDH por UF (Wikipédia, API + Beautiful Soup) --------


class ErroColeta(RuntimeError):
    """Falha da coleta do IDH, com as etapas executadas até o erro."""

    def __init__(self, mensagem: str, etapas: list[dict[str, Any]] | None = None):
        super().__init__(mensagem)
        self.etapas = etapas or []


class ColetaNaoPermitida(ErroColeta):
    """O robots.txt não permite o artigo ao User-Agent do projeto."""


class FonteIndisponivel(ErroColeta):
    """A fonte respondeu com erro ou não pôde ser alcançada."""


class FonteLimitada(ErroColeta):
    """A fonte pediu para esperar (HTTP 429/503 ou maxlag) mesmo após nova tentativa."""

    def __init__(self, mensagem: str, retry_after: float, etapas: list[dict[str, Any]] | None = None):
        super().__init__(mensagem, etapas)
        self.retry_after = retry_after


class TempoColetaExcedido(ErroColeta):
    """A fonte não respondeu dentro do prazo."""


class FalhaGravacao(ErroColeta):
    """O resultado validado não pôde ser gravado."""


class _AguardarFonte(Exception):
    def __init__(self, retry_after: float, motivo: str):
        super().__init__(motivo)
        self.retry_after = retry_after
        self.motivo = motivo


def url_artigo_wikipedia(titulo: str) -> str:
    return f"{WIKIPEDIA_BASE_URL}/wiki/{quote(titulo.replace(' ', '_'))}"


def url_api_parse(titulo: str = IDH_WIKIPEDIA_TITULO) -> str:
    parametros = {
        "action": "parse",
        "page": titulo,
        "prop": "text|revid",
        "redirects": 1,
        "format": "json",
        "formatversion": 2,
        "maxlag": IDH_WIKIPEDIA_MAXLAG,
    }
    return f"{IDH_WIKIPEDIA_API_URL}?{urlencode(parametros)}"


def _retry_after(valor: Any, padrao: float = 5.0) -> float:
    try:
        return max(0.0, float(valor))
    except (TypeError, ValueError):
        return padrao


def _get_json_api(url: str, timeout: int = 30) -> dict[str, Any]:
    """GET identificado na API da Wikimedia.

    Gera ``_AguardarFonte`` para HTTP 429/503 e para o erro ``maxlag``, com o
    ``Retry-After`` informado pela fonte (5 s quando ausente).
    """

    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            espera = response.headers.get("Retry-After")
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (429, 503):
            raise _AguardarFonte(_retry_after(exc.headers.get("Retry-After")), f"HTTP {exc.code}") from exc
        raise
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        if payload["error"].get("code") == "maxlag":
            raise _AguardarFonte(_retry_after(espera), "maxlag")
        raise ValueError(f"API da Wikipédia retornou erro: {payload['error'].get('info') or payload['error'].get('code')}")
    if not isinstance(payload, dict):
        raise ValueError("Resposta da API da Wikipédia fora do formato JSON esperado.")
    return payload


def verificar_robots(
    url_artigo: str, user_agent: str = USER_AGENT, robots_url: str = WIKIPEDIA_ROBOTS_URL
) -> bool:
    """Lê o robots.txt da Wikipédia com o User-Agent do projeto e consulta o artigo."""

    parser = RobotFileParser(robots_url)
    parser.parse(_get_text(robots_url).splitlines())
    return parser.can_fetch(user_agent, url_artigo)


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


SIGLA_POR_NOME = {_sem_acento(nome): sigla for sigla, nome in ESTADO_POR_UF.items()}


def _texto_celula(celula) -> str:
    return _normalizar_texto(celula.get_text(" ", strip=True))


def _grade_tabela(linhas) -> list[list[str]]:
    """Expande colspan e rowspan: cada linha passa a ter uma célula por coluna lógica."""

    grade: dict[tuple[int, int], str] = {}
    for r, linha in enumerate(linhas):
        c = 0
        for celula in linha.find_all(["th", "td"], recursive=False):
            while (r, c) in grade:
                c += 1
            try:
                colspan = max(1, int(celula.get("colspan", 1)))
                rowspan = max(1, int(celula.get("rowspan", 1)))
            except ValueError:
                colspan = rowspan = 1
            texto = _texto_celula(celula)
            for dr in range(min(rowspan, len(linhas) - r)):
                for dc in range(colspan):
                    grade[(r + dr, c + dc)] = texto
            c += colspan
    total = max((col for _, col in grade), default=-1) + 1
    return [[grade.get((r, c), "") for c in range(total)] for r in range(len(linhas))]


def _cabecalhos_por_coluna(grade: list[list[str]]) -> list[str]:
    """Junta, por coluna, o texto das linhas de cabeçalho sem repetir células mescladas."""

    total = len(grade[0]) if grade else 0
    return [" ".join(dict.fromkeys(linha[c] for linha in grade if linha[c])) for c in range(total)]


def _valor_idh(texto: str) -> float | None:
    match = re.search(r"\d+(?:[.,]\d+)?", texto)
    if not match:
        return None
    try:
        return float(match.group().replace(",", "."))
    except ValueError:
        return None


def extrair_idh_wikipedia(html: str) -> tuple[int, dict[str, float]]:
    """Extrai o IDH-M mais recente de cada UF da tabela da Wikipédia.

    A tabela é localizada pelo cabeçalho (há várias na página) e as colunas
    pelo texto: a da UF e a do IDH com o ano mais recente. O resultado é
    validado: as 27 UFs, sem duplicidade e com valores em (0, 1].
    """

    soup = BeautifulSoup(html, "html.parser")
    for nota in soup.select("sup.reference, sup.mw-ref"):
        nota.decompose()
    for tabela in soup.select("table.wikitable"):
        linhas = tabela.find_all("tr")
        n_cab = 0
        while n_cab < len(linhas) and linhas[n_cab].find("th", recursive=False):
            n_cab += 1
        if not n_cab:
            continue
        grade = _grade_tabela(linhas)
        cabecalhos = [_sem_acento(t) for t in _cabecalhos_por_coluna(grade[:n_cab])]
        if not any("unidade federativa" in t for t in cabecalhos) or not any("idh" in t for t in cabecalhos):
            continue
        col_uf = next(i for i, t in enumerate(cabecalhos) if "unidade" in t and "federativa" in t)
        anos = {
            i: int(m.group())
            for i, t in enumerate(cabecalhos)
            if "idh" in t and (m := re.search(r"(?:19|20)\d{2}", t.replace("idh", "", 1)))
        }
        if not anos:
            raise ValueError("Tabela de IDH sem coluna com ano de referência.")
        ano = max(anos.values())
        col_idh = min(i for i, a in anos.items() if a == ano)
        return ano, _validar_idh(grade[n_cab:], col_uf, col_idh)
    raise ValueError("Tabela de IDH por unidade federativa não encontrada na página.")


def _validar_idh(linhas: list[list[str]], col_uf: int, col_idh: int) -> dict[str, float]:
    idh: dict[str, float] = {}
    invalidos: list[str] = []
    duplicados: list[str] = []
    for linha in linhas:
        nome, texto_idh = linha[col_uf], linha[col_idh]
        if not nome and not texto_idh:
            continue
        sigla = SIGLA_POR_NOME.get(_sem_acento(nome))
        valor = _valor_idh(texto_idh)
        if sigla is None:
            invalidos.append(nome or "(vazio)")
        elif valor is None or not 0 < valor <= 1:
            invalidos.append(f"{sigla}={texto_idh!r}")
        elif sigla in idh:
            duplicados.append(sigla)
        else:
            idh[sigla] = valor
    faltantes = sorted(set(REGIAO_POR_UF) - set(idh))
    problemas = []
    if faltantes:
        problemas.append(f"faltantes: {', '.join(faltantes)}")
    if invalidos:
        problemas.append(f"inválidas: {', '.join(invalidos)}")
    if duplicados:
        problemas.append(f"duplicadas: {', '.join(sorted(set(duplicados)))}")
    if problemas:
        raise ValueError(f"Validação do IDH falhou ({'; '.join(problemas)}).")
    return {sigla: idh[sigla] for sigla in sorted(idh)}


def _etapa(etapas: list[dict[str, Any]], nome: str, inicio: float, status: str, detalhe: str) -> None:
    etapas.append(
        {"nome": nome, "status": status, "detalhe": detalhe, "ms": int((time.perf_counter() - inicio) * 1000)}
    )


def coletar_idh_wikipedia(
    titulo: str = IDH_WIKIPEDIA_TITULO,
    path: Path = IDH_UF_PATH,
    esperar: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Coleta, valida e grava o IDH por UF, registrando cada etapa.

    Uma requisição por coleta, sem paralelismo; em HTTP 429/503 ou ``maxlag``
    espera o ``Retry-After`` e tenta uma única vez mais. A gravação anterior
    só é substituída depois da validação.
    """

    etapas: list[dict[str, Any]] = []
    url_artigo = url_artigo_wikipedia(titulo)
    endpoint = url_api_parse(titulo)

    inicio = time.perf_counter()
    try:
        permitido = verificar_robots(url_artigo)
    except TimeoutError as exc:
        _etapa(etapas, "robots", inicio, "erro", "robots.txt não respondeu no prazo")
        raise TempoColetaExcedido("robots.txt da Wikipédia não respondeu no prazo.", etapas) from exc
    except (OSError, ValueError) as exc:
        _etapa(etapas, "robots", inicio, "erro", f"falha ao ler robots.txt: {exc}")
        raise FonteIndisponivel(f"Não foi possível ler o robots.txt da Wikipédia: {exc}", etapas) from exc
    if not permitido:
        _etapa(etapas, "robots", inicio, "erro", f"robots.txt não permite {url_artigo}")
        raise ColetaNaoPermitida("O robots.txt da Wikipédia não permite o artigo ao User-Agent do projeto.", etapas)
    _etapa(
        etapas, "robots", inicio, "ok",
        "artigo permitido pelo robots.txt; /w/api.php segue a API:Etiquette da Wikimedia "
        f"(User-Agent identificado, requisições em série, maxlag={IDH_WIKIPEDIA_MAXLAG})",
    )

    inicio = time.perf_counter()
    tentativas = 0
    while True:
        tentativas += 1
        try:
            payload = _get_json_api(endpoint)
            break
        except _AguardarFonte as exc:
            if tentativas >= 2:
                _etapa(etapas, "requisicao", inicio, "erro", f"{exc.motivo} após nova tentativa")
                raise FonteLimitada(f"A Wikipédia pediu para aguardar ({exc.motivo}).", exc.retry_after, etapas) from exc
            esperar(exc.retry_after)
        except TimeoutError as exc:
            _etapa(etapas, "requisicao", inicio, "erro", "tempo excedido")
            raise TempoColetaExcedido("A API da Wikipédia não respondeu no prazo.", etapas) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                _etapa(etapas, "requisicao", inicio, "erro", "tempo excedido")
                raise TempoColetaExcedido("A API da Wikipédia não respondeu no prazo.", etapas) from exc
            _etapa(etapas, "requisicao", inicio, "erro", str(exc))
            raise FonteIndisponivel(f"Falha ao consultar a API da Wikipédia: {exc}", etapas) from exc
        except (OSError, ValueError) as exc:
            _etapa(etapas, "requisicao", inicio, "erro", str(exc))
            raise FonteIndisponivel(f"Falha ao consultar a API da Wikipédia: {exc}", etapas) from exc
    parse = payload.get("parse")
    if not isinstance(parse, dict) or not isinstance(parse.get("text"), str):
        _etapa(etapas, "requisicao", inicio, "erro", "resposta sem parse.text")
        raise FonteIndisponivel("Resposta da API sem o HTML renderizado (parse.text).", etapas)
    revid = parse.get("revid")
    titulo_final = str(parse.get("title") or titulo)
    _etapa(etapas, "requisicao", inicio, "ok", f"{tentativas} requisição(ões); revid {revid}; artigo \"{titulo_final}\"")

    inicio = time.perf_counter()
    try:
        ano, idh = extrair_idh_wikipedia(parse["text"])
    except ValueError as exc:
        nome = "validacao" if str(exc).startswith("Validação") else "parse"
        if nome == "validacao":
            _etapa(etapas, "parse", inicio, "ok", "tabela localizada pelo cabeçalho")
        _etapa(etapas, nome, inicio, "erro", str(exc))
        raise ValueError(str(exc)) from exc
    _etapa(etapas, "parse", inicio, "ok", f"tabela localizada pelo cabeçalho; coluna do ano mais recente: {ano}")
    _etapa(etapas, "validacao", inicio, "ok", "27 UFs, sem duplicidade, IDH entre 0 e 1")

    url_titulo = url_artigo_wikipedia(titulo_final)
    resultado = {
        "fonte": "Wikipédia (pt) — API action=parse + Beautiful Soup",
        "titulo": titulo_final,
        "url_artigo": url_titulo,
        "endpoint": endpoint,
        "revid": revid,
        "licenca": IDH_LICENCA,
        "atribuicao": (
            f"IDH-M por UF: \"{titulo_final}\", Wikipédia em português, revisão {revid} "
            f"({url_titulo}), licença {IDH_LICENCA}."
        ),
        "ano_referencia": ano,
        "coletado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "idh_por_uf": idh,
    }
    inicio = time.perf_counter()
    try:
        destino = salvar_idh_uf(resultado, path)
    except (OSError, ValueError) as exc:
        _etapa(etapas, "gravacao", inicio, "erro", str(exc))
        raise FalhaGravacao(f"Não foi possível gravar o IDH: {exc}", etapas) from exc
    _etapa(etapas, "gravacao", inicio, "ok", f"{destino.name} gravado")
    return {**resultado, "etapas": etapas, "total_ufs": len(idh)}


def _validar_payload_idh(payload: Any) -> dict[str, Any]:
    idh = payload.get("idh_por_uf") if isinstance(payload, dict) else None
    if not isinstance(idh, dict) or set(idh) != set(REGIAO_POR_UF) or not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 1 for v in idh.values()
    ):
        raise ValueError("Arquivo de IDH inválido: esperado 'idh_por_uf' com as 27 UFs e valores em (0, 1].")
    if not isinstance(payload.get("ano_referencia"), int):
        raise ValueError("Arquivo de IDH inválido: 'ano_referencia' deve ser inteiro.")
    return payload


def salvar_idh_uf(payload: dict[str, Any], path: Path = IDH_UF_PATH) -> Path:
    """Grava o IDH validado; um arquivo temporário evita corromper a versão anterior."""

    _validar_payload_idh(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporario = path.with_suffix(path.suffix + ".tmp")
    temporario.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporario, path)
    return path


def carregar_idh_uf(path: Path = IDH_UF_PATH) -> dict[str, Any]:
    """Carrega e valida o IDH por UF coletado da Wikipédia."""

    if not path.exists():
        raise FileNotFoundError(f"IDH por UF não encontrado: {path}")
    return _validar_payload_idh(json.loads(path.read_text(encoding="utf-8")))


def salvar_dados_processados(
    registros: list[dict[str, Any]],
    fontes: list[str],
    municipios_informantes: list[dict[str, Any]] | None = None,
) -> Path:
    """Salva registros consolidados e metadados no cache local."""

    PROCESSED_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"fontes": fontes, "registros": registros}
    if municipios_informantes is not None:
        payload["municipios_informantes"] = municipios_informantes
    PROCESSED_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return PROCESSED_PATH


def ler_csv_municipal(path: Path = MUNICIPAL_CSV_PATH) -> list[dict[str, str]]:
    """Lê o arquivo municipal SNIS preservando os valores como texto."""

    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def processar_csv_local(path: Path = MUNICIPAL_CSV_PATH) -> Path:
    """Consolida o CSV urbano municipal e atualiza o cache do dashboard."""

    linhas = ler_csv_municipal(path)
    registros = consolidar_dados_urbanos(linhas)
    if not registros:
        raise ValueError("O CSV não produziu registros urbanos consolidados.")
    return salvar_dados_processados(
        registros,
        ["SNIS municipal: br_mdr_snis_municipio_agua_esgoto.csv"],
        contar_municipios_informantes(linhas),
    )


def carregar_dados_processados(path: Path = PROCESSED_PATH) -> dict[str, Any]:
    """Carrega e valida o formato mínimo do cache local."""

    if not path.exists():
        raise FileNotFoundError(f"Cache de dados não encontrado: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("registros"), list):
        raise ValueError("Cache inválido: esperada uma lista em 'registros'.")
    return payload


if __name__ == "__main__":
    if os.getenv("SCRAPE_MUNICIPIOS") == "1":
        print(salvar_municipios_web(coletar_municipios_wikipedia()))
    elif os.getenv("IBGE_MUNICIPIOS") == "1":
        print(salvar_municipios_ibge(coletar_municipios_ibge()))
    elif os.getenv("IDH_WIKIPEDIA") == "1":
        coleta = coletar_idh_wikipedia()
        for etapa in coleta["etapas"]:
            print(f"[{etapa['status']}] {etapa['nome']} ({etapa['ms']} ms): {etapa['detalhe']}")
        print(f"{coleta['total_ufs']} UFs, IDH-M {coleta['ano_referencia']}, revid {coleta['revid']} -> {IDH_UF_PATH}")
    elif MUNICIPAL_CSV_PATH.exists():
        print(processar_csv_local())
    else:
        raise SystemExit(
            "CSV municipal ausente. Salve-o em data/br_mdr_snis_municipio_agua_esgoto.csv (instruções no README)."
        )
