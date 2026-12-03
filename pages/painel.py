"""Painel ESG: do dado ao insight."""

from uuid import uuid4

import streamlit as st

from src.api_client import APIError, perguntar_agente
from src.data_processing import CODIGO_IBGE_POR_UF, anexar_idh
from src.graficos import boxplot_regiao, dispersao_idh_esgoto, mapa_score, serie_uf
from src.ui_helpers import (
    carregar_geojson_uf,
    carregar_registros,
    consultar_idh_cache,
    consultar_representatividade_cache,
    renderizar_passos,
)

META_AGUA, META_ESGOTO = 99.0, 90.0
UF_POR_CODIGO = {codigo: sigla for sigla, codigo in CODIGO_IBGE_POR_UF.items()}
CAMPOS_BOXPLOT = {
    "Score de prioridade": "Score_Prioridade",
    "Esgoto (%)": "Atendimento_Esgoto",
    "Água (%)": "Atendimento_Agua",
    "Pop. sem saneamento (mi)": "Pop_Sem_Saneamento_Milhoes",
}


def _sigla_do_ponto(ponto):
    """Sigla de um ponto selecionado no mapa (``location`` = codarea) ou num gráfico (``customdata``)."""
    if ponto.get("location") in UF_POR_CODIGO:
        return UF_POR_CODIGO[ponto["location"]]
    dados = ponto.get("customdata")
    if isinstance(dados, (list, tuple)) and dados:
        return dados[0]
    return None


def _ao_clicar_mapa():
    """Callback do mapa: roda antes do script, então pode atualizar a caixa de seleção."""
    evento = st.session_state.get("mapa_sel") or {}
    pontos = (evento.get("selection") or {}).get("points") or []
    sigla = next((s for p in pontos if (s := _sigla_do_ponto(p)) in CODIGO_IBGE_POR_UF), None)
    if sigla:  # um novo clique na UF já selecionada desmarca; o foco continua
        st.session_state["uf_foco"] = sigla
        st.session_state["uf_foco_select"] = sigla


def _ao_trocar_uf():
    st.session_state["uf_foco"] = st.session_state["uf_foco_select"]


st.header("Painel ESG — do dado ao insight")
try:
    registros, fontes = carregar_registros()
except APIError as exc:
    st.error(str(exc))
    st.stop()
oficiais = [item for item in registros if item["Origem"] == "oficial"]
if not oficiais:
    st.info("Nenhum registro oficial disponível.")
    st.stop()

ano = max(item["Ano"] for item in oficiais)
do_ano = [item for item in oficiais if item["Ano"] == ano]
anos = sorted({item["Ano"] for item in oficiais})
try:
    idh = consultar_idh_cache()
except APIError as exc:
    idh, erro_idh = None, exc
else:
    erro_idh = None
idh_por_uf = {item["Sigla"]: item["IDH"] for item in idh["itens"]} if idh else {}
do_ano_idh = anexar_idh(do_ano, idh_por_uf)

st.subheader("Ciclo de Ciência de Dados")
etapas = st.columns(4)
with etapas[0]:
    st.markdown("**1. Coleta**")
    st.caption("SNIS (CSV Base dos Dados), Wikipédia (IDH por UF, via API + BS4; municípios) e IBGE (API Localidades)")
    st.page_link("pages/coleta.py", label="Coleta web (IDH)")
with etapas[1]:
    st.markdown("**2. Processamento**")
    st.caption("Consolidação urbana por UF e ano")
    st.page_link("pages/dados.py", label=f"{len(oficiais)} registros UF×ano")
with etapas[2]:
    st.markdown("**3. Análise**")
    st.caption("Score = 40% água + 60% esgoto")
    st.page_link("pages/exploracao.py", label=f"Ranking de {ano}")
with etapas[3]:
    st.markdown("**4. IA**")
    st.caption("Agente Groq (decisão) + resumo Qwen local")
    st.page_link("pages/agente.py", label="Agente de decisão")
st.page_link("pages/metodologia.py", label=f"{len(fontes)} fonte(s) oficiais declaradas · metodologia")

abaixo = [item for item in do_ano if item["Atendimento_Agua"] < META_AGUA or item["Atendimento_Esgoto"] < META_ESGOTO]
col1, col2, col3, col4 = st.columns(4)
col1.metric(f"Água (média, {ano})", f"{sum(i['Atendimento_Agua'] for i in do_ano) / len(do_ano):.1f}%")
col2.metric(f"Esgoto (média, {ano})", f"{sum(i['Atendimento_Esgoto'] for i in do_ano) / len(do_ano):.1f}%")
col3.metric("Pop. urbana sem saneamento", f"{sum(i['Pop_Sem_Saneamento_Milhoes'] for i in do_ano):.1f} M")
col4.metric("UFs abaixo da meta de 2033", f"{len(abaixo)} de {len(do_ano)}")
st.caption("Médias simples entre UFs, dados oficiais do SNIS (cobertura urbana). Meta: 99% água e 90% esgoto até 2033 (Lei 14.026/2020; ODS 6.1/6.2).")

graf1, graf2 = st.columns(2)
with graf1:
    st.subheader("Evolução nacional")
    serie = []
    for a in anos:
        grupo = [i for i in oficiais if i["Ano"] == a]
        serie.append({"Ano": a, "Água (%)": sum(i["Atendimento_Agua"] for i in grupo) / len(grupo), "Esgoto (%)": sum(i["Atendimento_Esgoto"] for i in grupo) / len(grupo)})
    st.line_chart(serie, x="Ano", y=["Água (%)", "Esgoto (%)"])
with graf2:
    st.subheader(f"Top 5 de prioridade em {ano}")
    st.bar_chart([{"UF": i["Sigla"], "Score": i["Score_Prioridade"]} for i in do_ano[:5]], x="UF", y="Score")

st.subheader(f"Mapa do score de prioridade ({ano})")
st.caption("Quanto mais escura a UF, maior a prioridade. Clique numa UF (ou escolha na caixa abaixo) para ver a evolução dela; a UF em foco fica contornada.")
siglas = sorted(i["Sigla"] for i in do_ano)
# ``uf_foco`` é a chave comum (vale entre páginas); a caixa de seleção e o mapa
# a atualizam por callbacks, que rodam antes do script.
if st.session_state.get("uf_foco") not in siglas:
    st.session_state["uf_foco"] = do_ano[0]["Sigla"]
foco = st.session_state["uf_foco"]
try:
    geojson = carregar_geojson_uf()
except (OSError, ValueError) as exc:
    st.info(f"Malha das UFs indisponível ({exc}).")
else:
    st.plotly_chart(
        mapa_score(do_ano_idh, geojson, foco=foco),
        on_select=_ao_clicar_mapa,
        selection_mode="points",
        key="mapa_sel",
    )

st.subheader("Evolução da UF selecionada")
if st.session_state.get("uf_foco_select") != foco:
    st.session_state["uf_foco_select"] = foco
st.selectbox("UF em foco (também pelo clique no mapa)", siglas, key="uf_foco_select", on_change=_ao_trocar_uf)
st.plotly_chart(serie_uf(oficiais, foco), key="serie_foco")

st.subheader("Distribuição e relações")
aba_regiao, aba_idh = st.tabs(["Por região", "IDH × esgoto"])
with aba_regiao:
    rotulo = st.radio("Indicador", list(CAMPOS_BOXPLOT), horizontal=True, key="painel_campo_box")
    st.plotly_chart(boxplot_regiao(do_ano, CAMPOS_BOXPLOT[rotulo]), key="box_regiao")
    st.caption(f"Cada ponto é uma UF em {ano}; a caixa mostra mediana e quartis da região.")
with aba_idh:
    if idh is None:
        st.info(f"IDH por UF indisponível ({erro_idh}). Colete-o na página Coleta web ou com `make idh`.")
        st.page_link("pages/coleta.py", label="Ir para Coleta web (IDH)")
    else:
        st.plotly_chart(dispersao_idh_esgoto(do_ano_idh), key="disp_idh")
        st.caption(
            f"IDH-M {idh['ano_referencia']} (Wikipédia, revisão {idh.get('revid')}, {idh['licenca']}) × esgoto urbano SNIS {ano}. "
            "Reta de mínimos quadrados e r de Pearson calculados sobre as 27 UFs. "
            "O IDH é contexto ESG (dimensão Social): não entra no score. Correlação não implica causalidade."
        )

st.subheader("Representatividade dos dados (IBGE × SNIS)")
try:
    representatividade = consultar_representatividade_cache(ano)
except APIError as exc:
    st.info(f"Representatividade indisponível ({exc}). Gere os arquivos com `make data` e `make ibge`.")
else:
    itens = representatividade["itens"]
    if itens:
        informantes = sum(i["Municipios_Informantes"] for i in itens)
        total_ibge = sum(i["Municipios_IBGE"] for i in itens)
        st.metric(
            f"Municípios que informaram ao SNIS ({representatividade['ano']})",
            f"{informantes:,} de {total_ibge:,} ({informantes / total_ibge * 100:.1f}%)".replace(",", "."),
        )
        st.bar_chart(
            sorted(({"UF": i["Sigla"], "Representatividade (%)": i["Representatividade"]} for i in itens), key=lambda i: i["Representatividade (%)"]),
            x="UF",
            y="Representatividade (%)",
            sort=False,
        )
    else:
        st.info("Nenhuma UF com municípios informantes neste ano.")
    st.caption(
        f"Fonte: {representatividade['fonte_ibge']}, coletado em {representatividade.get('coletado_em') or 'data não informada'}. "
        "Informante = município com população urbana residente de água e de esgoto válida no SNIS. "
        "A contagem do IBGE é a atual e é aplicada a todos os anos; a representatividade não altera o score."
    )

st.subheader("Recomendações com IA")
if st.button("Gerar recomendações com IA"):
    prompt = f"Analise o ranking de {ano} e a distância à meta de 2033 das 5 UFs prioritárias e recomende onde investir primeiro"
    try:
        with st.spinner("Consultando o agente…"):
            st.session_state["recomendacao_painel"] = perguntar_agente(prompt, uuid4().hex)
    except APIError as exc:
        if "HTTP 503" in str(exc) and "GROQ_API_KEY" in str(exc):
            st.warning("Agente não configurado. Copie `.env.example` para `.env`, preencha `GROQ_API_KEY` e reinicie a API (`make dev`). O restante do painel funciona sem a chave.")
        else:
            st.error(str(exc))
if "recomendacao_painel" in st.session_state:
    resposta = st.session_state["recomendacao_painel"]
    st.write(resposta.resposta)
    with st.expander("Dados das ferramentas que embasam a resposta"):
        renderizar_passos(resposta.passos)
    st.caption(f"{resposta.modelo} | {resposta.tempo_processamento_ms} ms. Análise assistida por IA; os números vêm das ferramentas sobre o SNIS.")
