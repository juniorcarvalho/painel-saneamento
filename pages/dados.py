import streamlit as st

from src.api_client import APIError, enviar_dados
from src.data_processing import REGIAO_POR_UF
from src.ui_helpers import carregar_registros, csv_bytes, invalidar_cache_dados, ler_upload, salvar_valor, valor_salvo

FILTROS = "filtros_consulta"
REGIOES = ["Todas"] + sorted(set(REGIAO_POR_UF.values()))

st.header("Consulta e importação")
st.subheader("Adicionar dados complementares")
st.write("Envie CSV UTF-8 separado por vírgulas, consolidado por UF e ano ou municipal SNIS. Os registros aceitos são persistidos como complementares.")
st.code("Ano,UF,Sigla,Regiao,Atendimento_Agua,Atendimento_Esgoto,Pop_Sem_Saneamento_Milhoes\n2021,Acre,AC,Norte,75,30,0.2", language="text")
uploaded = st.file_uploader(
    "CSV complementar",
    type=["csv"],
    help=(
        "UTF-8 (BOM opcional), separador vírgula e ponto decimal (vírgula decimal só entre aspas). "
        "Formato consolidado: Ano, UF, Sigla, Regiao, Atendimento_Agua, Atendimento_Esgoto, Pop_Sem_Saneamento_Milhoes. "
        "Ou as seis colunas urbanas municipais do SNIS: ano, sigla_uf, populacao_urbana_residente_agua, "
        "populacao_urbana_atendida_agua, populacao_urbana_residente_esgoto, populacao_urbana_atendida_esgoto, "
        "agregadas por UF e ano antes do envio. Score e origem são recalculados pela API."
    ),
)
if uploaded is None:
    st.session_state.pop("upload_validado", None)
else:
    # A prévia validada fica na sessão: o CSV só é lido de novo se o arquivo mudar.
    validado = st.session_state.get("upload_validado")
    if not validado or validado["id"] != uploaded.file_id:
        try:
            validado = {"id": uploaded.file_id, "registros": ler_upload(uploaded), "erro": None}
        except ValueError as exc:
            validado = {"id": uploaded.file_id, "registros": None, "erro": str(exc)}
        st.session_state["upload_validado"] = validado
    if validado["erro"]:
        st.error(validado["erro"])
    else:
        registros_upload = validado["registros"]
        st.dataframe(registros_upload[:1000], width="stretch", hide_index=True)
        st.caption(f"{len(registros_upload)} registros prontos. Cada envio acrescenta um novo lote, inclusive se o CSV já tiver sido enviado.")
        if st.button("Enviar à API", type="primary"):
            try:
                resposta = enviar_dados(registros_upload)
            except APIError as exc:
                st.error(str(exc))
            else:
                invalidar_cache_dados()
                st.session_state.pop("upload_validado", None)
                st.success(f"{len(resposta['registros'])} registros complementares persistidos. As consultas já refletem o novo lote.")

st.subheader("Consultar e exportar")
ano_texto = st.text_input("Ano (vazio para todos)", value=st.session_state.get(FILTROS, {}).get("ano", ""), key="cons_ano")
salvar_valor(FILTROS, "ano", ano_texto)
regiao = st.selectbox("Região", REGIOES, index=valor_salvo(FILTROS, "regiao", REGIOES), key="cons_regiao")
salvar_valor(FILTROS, "regiao", regiao)
ano = None
if ano_texto.strip():
    try:
        ano = int(ano_texto)
        if not 1 <= ano <= 9999:
            raise ValueError
    except ValueError:
        st.error("Informe um ano inteiro entre 1 e 9999.")
        st.stop()
try:
    registros, fontes = carregar_registros(ano, None if regiao == "Todas" else regiao)
except APIError as exc:
    st.error(str(exc))
else:
    st.caption(f"{len(registros)} registros. A coluna Origem distingue dados oficiais e complementares. O cache da consulta expira em 5 min ou é limpo após uma importação.")
    if registros:
        st.dataframe(registros, width="stretch", hide_index=True)
        st.download_button("Baixar CSV da consulta", data=csv_bytes(registros), file_name="consulta_saneamento.csv", mime="text/csv")
    else:
        st.info("Nenhum registro atende aos filtros.")
