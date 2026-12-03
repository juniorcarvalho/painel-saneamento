"""Leitura da API com cache, conversão de CSV e estado compartilhados pelas páginas."""

import csv
import io
import json

import streamlit as st

from src import api_client
from src.data_access import PROJECT_ROOT, carregar_municipios_web
from src.data_processing import REQUIRED_FIELDS, URBAN_CSV_FIELDS, consolidar_dados_urbanos, normalizar_registros

CONTRACT_FIELDS = ("Ano", "UF", "Sigla", "Regiao", "Atendimento_Agua", "Atendimento_Esgoto", "Pop_Sem_Saneamento_Milhoes")
GEOJSON_UF_PATH = PROJECT_ROOT / "data" / "br_uf.geojson"
TTL_DADOS_S = 300
TTL_REFERENCIA_S = 3600


# As funções chamam ``api_client.*`` pelo módulo (e não por nome importado) para
# que os testes possam substituí-las. Exceções como ``APIError`` não são cacheadas.
@st.cache_data(ttl=TTL_DADOS_S, show_spinner="Carregando dados…")
def carregar_registros(ano=None, regiao=None):
    payload = api_client.consultar_dados(ano, regiao)
    return payload["registros"], payload["fontes"]


@st.cache_data(ttl=TTL_DADOS_S, show_spinner=False)
def consultar_representatividade_cache(ano=None):
    return api_client.consultar_representatividade(ano)


@st.cache_data(ttl=TTL_REFERENCIA_S, show_spinner=False)
def consultar_idh_cache():
    return api_client.consultar_idh()


@st.cache_resource
def carregar_geojson_uf():
    """Malha das UFs (IBGE), lida uma vez por processo."""
    return json.loads(GEOJSON_UF_PATH.read_text(encoding="utf-8"))


@st.cache_data(ttl=TTL_REFERENCIA_S)
def carregar_referencia_municipios():
    return carregar_municipios_web()


def invalidar_cache_dados():
    """Limpa os dados vindos da API após importação ou coleta."""
    carregar_registros.clear()
    consultar_representatividade_cache.clear()
    consultar_idh_cache.clear()


def valor_salvo(chave_estado, campo, opcoes, padrao=None):
    """Índice do valor salvo em ``st.session_state[chave_estado][campo]`` nas opções.

    O Streamlit descarta o estado dos widgets de páginas não exibidas; os filtros
    ficam num dicionário próprio (chave-espelho) e voltam como valor inicial.
    Se o valor salvo não existir mais nas opções, usa o padrão.
    """
    salvo = st.session_state.get(chave_estado, {}).get(campo, padrao)
    opcoes = list(opcoes)
    if salvo in opcoes:
        return opcoes.index(salvo)
    return opcoes.index(padrao) if padrao in opcoes else 0


def salvar_valor(chave_estado, campo, valor):
    st.session_state.setdefault(chave_estado, {})[campo] = valor


def ler_upload(uploaded_file):
    if uploaded_file is None:
        return []
    try:
        reader = csv.DictReader(io.StringIO(uploaded_file.getvalue().decode("utf-8-sig")))
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("Cabeçalho CSV ausente ou com colunas duplicadas.")
        registros = list(reader)
    except UnicodeDecodeError as exc:
        raise ValueError("O CSV deve estar codificado em UTF-8.") from exc
    except csv.Error as exc:
        raise ValueError("Não foi possível interpretar o CSV.") from exc
    if not registros:
        raise ValueError("O CSV enviado não contém registros.")
    if any(None in item or any(value is None for value in item.values()) for item in registros):
        raise ValueError("CSV com linhas que não correspondem ao cabeçalho.")
    campos = set(registros[0])
    if (REQUIRED_FIELDS | {"Ano"}).issubset(campos):
        registros = normalizar_registros(registros)
    elif set(URBAN_CSV_FIELDS).issubset(campos):
        registros = normalizar_registros(consolidar_dados_urbanos(registros))
    else:
        raise ValueError("Envie as sete colunas consolidadas (incluindo Ano, Sigla e Pop_Sem_Saneamento_Milhoes) ou as seis colunas urbanas municipais SNIS.")
    if not registros:
        raise ValueError("O CSV não produziu registros urbanos válidos.")
    return [{field: item[field] for field in CONTRACT_FIELDS} for item in registros]


def csv_bytes(registros):
    if not registros:
        return b""
    buffer = io.StringIO()
    campos = list(dict.fromkeys(field for item in registros for field in item))
    writer = csv.DictWriter(buffer, fieldnames=campos)
    writer.writeheader()
    writer.writerows(registros)
    return buffer.getvalue().encode("utf-8-sig")


def _tabela_da_saida(saida):
    """Extrai (chave, registros) do JSON de uma ferramenta, ou None."""
    try:
        dados = json.loads(saida)
    except (TypeError, ValueError):
        return None
    if not isinstance(dados, dict):
        return None
    for chave in ("ranking", "ufs", "regioes", "serie"):
        if isinstance(dados.get(chave), list) and dados[chave] and all(isinstance(i, dict) for i in dados[chave]):
            return chave, dados[chave]
    return None


def renderizar_passos(passos):
    """Mostra ferramenta, entrada e os dados que embasaram a resposta do agente."""
    for passo in passos:
        st.markdown(f"**{passo.ferramenta}** `{json.dumps(passo.entrada, ensure_ascii=False)}`")
        if passo.saida.startswith("ERRO:"):
            st.warning(passo.saida)
            continue
        tabela = _tabela_da_saida(passo.saida)
        if tabela is None:
            st.code(passo.saida, language="json")
            continue
        chave, linhas = tabela
        st.dataframe(linhas, width="stretch", hide_index=True)
        rotulo = "ano" if chave == "serie" else next((c for c in ("sigla", "regiao") if c in linhas[0]), None)
        colunas = [c for c in ("agua", "esgoto") if c in linhas[0]] if chave == "serie" else [c for c in ("agua", "esgoto") if c in linhas[0]] or [c for c in ("score",) if c in linhas[0]]
        if rotulo and colunas:
            st.bar_chart(linhas, x=rotulo, y=colunas)
