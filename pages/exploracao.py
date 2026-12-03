import streamlit as st

from src.api_client import APIError
from src.graficos import dispersao_agua_esgoto, heatmap_uf_ano
from src.ui_helpers import carregar_registros, csv_bytes, salvar_valor, valor_salvo

FILTROS = "filtros_exploracao"
ORIGENS = ["oficial", "complementar", "Todas"]
CRITERIOS = ["Prioridade", "Menor cobertura de água", "Menor cobertura de esgoto", "Maior população sem saneamento", "Alfabética (UF)"]
CAMPOS_HEATMAP = {"Esgoto (%)": "Atendimento_Esgoto", "Água (%)": "Atendimento_Agua", "Score de prioridade": "Score_Prioridade"}

st.header("Exploração e ranking")
try:
    registros, fontes = carregar_registros()
except APIError as exc:
    st.error(str(exc))
    st.stop()
if not registros:
    st.info("Nenhum registro disponível para exploração.")
    st.stop()

# Filtros com chave-espelho: continuam escolhidos ao voltar de outra página.
origem = st.sidebar.selectbox("Origem", ORIGENS, index=valor_salvo(FILTROS, "origem", ORIGENS), key="exp_origem")
salvar_valor(FILTROS, "origem", origem)
disponiveis = [item for item in registros if origem == "Todas" or item["Origem"] == origem]
if not disponiveis:
    st.info("Nenhum registro disponível para a origem selecionada.")
    st.stop()
anos = sorted({item["Ano"] for item in disponiveis}, reverse=True)
ano = st.sidebar.selectbox("Ano", anos, index=valor_salvo(FILTROS, "ano", anos), key="exp_ano")
salvar_valor(FILTROS, "ano", ano)
regioes = ["Todas"] + sorted({item["Regiao"] for item in disponiveis if item["Ano"] == ano})
regiao = st.sidebar.selectbox("Região geográfica", regioes, index=valor_salvo(FILTROS, "regiao", regioes), key="exp_regiao")
salvar_valor(FILTROS, "regiao", regiao)
st.caption("A visão inicial usa os dados oficiais. Você pode selecionar os dados complementares pelo filtro de origem.")
criterio = st.sidebar.radio("Ordenar por", CRITERIOS, index=valor_salvo(FILTROS, "criterio", CRITERIOS), key="exp_criterio")
salvar_valor(FILTROS, "criterio", criterio)
filtrados = [item for item in registros if item["Ano"] == ano and (regiao == "Todas" or item["Regiao"] == regiao) and (origem == "Todas" or item["Origem"] == origem)]
if not filtrados:
    st.info("Nenhum dado atende aos filtros selecionados.")
    st.stop()

top = ", ".join(item["UF"] for item in filtrados[:3])
st.info(f"O ranking combina 40% do déficit de água e 60% do déficit de esgoto. Maiores prioridades em {ano}: **{top}**.")
if criterio == "Menor cobertura de água":
    filtrados.sort(key=lambda item: item["Atendimento_Agua"])
elif criterio == "Menor cobertura de esgoto":
    filtrados.sort(key=lambda item: item["Atendimento_Esgoto"])
elif criterio == "Maior população sem saneamento":
    filtrados.sort(key=lambda item: -item["Pop_Sem_Saneamento_Milhoes"])
elif criterio == "Alfabética (UF)":
    filtrados.sort(key=lambda item: item["UF"])

col1, col2, col3 = st.columns(3)
col1.metric("Média de atendimento de água", f"{sum(item['Atendimento_Agua'] for item in filtrados) / len(filtrados):.1f}%")
col2.metric("Média de atendimento de esgoto", f"{sum(item['Atendimento_Esgoto'] for item in filtrados) / len(filtrados):.1f}%")
col3.metric("População sem saneamento", f"{sum(item['Pop_Sem_Saneamento_Milhoes'] for item in filtrados):.2f} M")
st.caption("Médias simples dos registros exibidos. Lotes complementares podem repetir uma UF e ano; nesses casos, o total populacional pode contar a mesma população mais de uma vez.")
st.subheader("Cobertura por UF")
st.bar_chart([
    {"Registro": f"{index + 1} · {item['Sigla']} ({item['Origem']})", "Água (%)": item["Atendimento_Agua"], "Esgoto (%)": item["Atendimento_Esgoto"]}
    for index, item in enumerate(filtrados)
], x="Registro", y=["Água (%)", "Esgoto (%)"])
st.subheader("Água × esgoto")
oficiais_filtrados = [item for item in filtrados if item["Origem"] == "oficial"]
if oficiais_filtrados:
    st.plotly_chart(dispersao_agua_esgoto(oficiais_filtrados), key="disp_agua_esgoto")
    st.caption("Dados oficiais do ano e da região selecionados. Tamanho do círculo = população urbana sem saneamento. Linhas tracejadas = metas de 2033. UFs abaixo e à esquerda estão mais longe das metas.")
else:
    st.info("O gráfico água × esgoto usa só dados oficiais; selecione a origem oficial ou Todas.")
st.subheader("Mapa de calor UF × ano")
rotulo_campo = st.selectbox("Indicador do mapa de calor", list(CAMPOS_HEATMAP), index=valor_salvo(FILTROS, "campo_heatmap", list(CAMPOS_HEATMAP)), key="exp_campo_heatmap")
salvar_valor(FILTROS, "campo_heatmap", rotulo_campo)
serie_filtrada = [item for item in disponiveis if regiao == "Todas" or item["Regiao"] == regiao]
st.plotly_chart(heatmap_uf_ano(serie_filtrada, CAMPOS_HEATMAP[rotulo_campo]), key="heatmap_uf_ano")
st.caption("Todos os anos da origem e da região selecionadas; UFs ordenadas por região e sigla, células vazias = ano sem dado. Com lotes complementares repetidos, vale o último registro da UF no ano.")
st.dataframe(filtrados, width="stretch", hide_index=True)
st.download_button("Baixar CSV filtrado", data=csv_bytes(filtrados), file_name="saneamento_filtrado.csv", mime="text/csv")
st.caption(f"Fontes oficiais declaradas: {', '.join(fontes) or 'não informadas'}. Complementares: importação via API.")
