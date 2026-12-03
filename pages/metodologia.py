import streamlit as st

from src.data_access import MUNICIPIOS_WEB_PATH
from src.graficos import STOPWORDS_PT, frequencias_palavras, nuvem_palavras
from src.ui_helpers import carregar_referencia_municipios

# "São" é verbo nos textos, mas em nomes de municípios é parte do topônimo.
STOPWORDS_MUNICIPIOS = STOPWORDS_PT - {"são"}

st.header("Metodologia e fontes")
st.subheader("Pergunta de negócio")
st.write("Quais Unidades Federativas apresentam os maiores déficits urbanos de água e esgoto e devem ser priorizadas para alocação de recursos?")
st.subheader("Regra de priorização")
st.latex(r"Score = 0{,}4(100 - Agua) + 0{,}6(100 - Esgoto)")
st.write("A população sem saneamento representa impacto absoluto e desempata o ranking. O processamento segue as etapas de entendimento, preparação e análise do CRISP-DM e do TDSP.")
st.write("Os percentuais estaduais são calculados pela razão entre as somas das populações urbanas atendidas e residentes. O último ano válido do cache original é 2021: os campos urbanos de 2022 estão vazios. Os indicadores representam cobertura urbana e não a população estadual total.")
st.subheader("Fontes e proveniência")
st.markdown(
    "- [SNIS](https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/snis): fonte oficial dos indicadores.\n"
    "- [Base dos Dados](https://basedosdados.org/dataset/2a543ad8-3cdb-4047-9498-efe7fb8ed697?table=df7cf198-4889-4baf-bb77-4e0e28eb90ca): distribuição do CSV municipal utilizado.\n"
    "- [Wikipédia — municípios](https://pt.wikipedia.org/wiki/Lista_de_munic%C3%ADpios_do_Brasil): referência territorial de municípios, UF e estado (o DF entra como ajuste documentado), sem participação no score.\n"
    "- [Wikipédia — IDH por UF](https://pt.wikipedia.org/wiki/Lista_de_unidades_federativas_do_Brasil_por_%C3%8Dndice_de_Desenvolvimento_Humano): IDH-M mais recente de cada UF, coletado na página Coleta web ou com `make idh` (CC BY-SA 4.0). É contexto no Painel ESG e no agente e não participa do score.\n"
    "- [IBGE Localidades](https://servicodados.ibge.gov.br/api/docs/localidades): total de municípios por UF, coletado offline (`make ibge`). No Painel ESG, a representatividade é a razão entre os municípios que informaram ao SNIS dados urbanos válidos no ano e esse total; indica quanto da UF sustenta o indicador e não altera o score.\n"
    "- [ODS 6 da ONU](https://brasil.un.org/pt-br/sdgs/6): contexto e metas do projeto."
)
st.info("A navegação consulta os indicadores na API local, com cache de 5 min na interface (limpo após importação ou coleta). A preparação do SNIS é executada separadamente; a coleta do IDH só acontece por ação explícita na página Coleta web ou com `make idh`. Os dados complementares têm origem e data de importação próprias e não substituem registros oficiais.")
st.subheader("Funcionalidades e onde são explicadas")
st.page_link("pages/coleta.py", label="Coleta web (IDH): fonte, etapas, regras éticas e licença")
st.page_link("pages/agente.py", label="Agente de decisão (IA): ferramentas, memória e \"Como o agente chegou a isso\"")
st.page_link("pages/resumo.py", label="Resumo com IA local: Qwen3-0.6B, limites e proveniência do texto")
st.markdown(
    "- **Benchmark do agente:** universalização de 2033 do Marco Legal do Saneamento (Lei 14.026/2020), com 99% de água e 90% de esgoto, alinhada às metas 6.1 e 6.2 da ODS 6. O ritmo exigido é comparado à variação média dos últimos 5 anos.\n"
    "- **Limitações:** a base termina em 2021, os indicadores são urbanos, o provedor de IA tem limite de taxa e a redação do modelo pode conter imprecisões. O score não é alterado pela IA; confira os dados em \"Como o agente chegou a isso\". A resposta não substitui estudo técnico."
)

with st.expander("Referência territorial extraída da Wikipédia"):
    try:
        municipios = carregar_referencia_municipios()
    except (OSError, ValueError) as exc:
        st.error(f"Não foi possível ler a referência municipal: {exc}")
    else:
        if not municipios:
            st.info("Referência municipal ainda não disponível. A coleta é uma etapa separada da navegação.")
        else:
            if not MUNICIPIOS_WEB_PATH.exists():
                st.info("Exibindo a amostra incluída no projeto: dois municípios por estado presente na coleta. A coleta completa é opcional e pode ser preparada separadamente.")
            st.write(f"{len(municipios):,} municípios disponíveis.".replace(",", "."))
            busca = st.text_input("Buscar município ou UF")
            encontrados = [item for item in municipios if not busca or busca.casefold() in item.get("municipio", "").casefold() or busca.casefold() == item.get("uf", "").casefold()]
            st.dataframe(encontrados[:1000], width="stretch", hide_index=True)
            palavras = frequencias_palavras((item.get("municipio", "") for item in encontrados), STOPWORDS_MUNICIPIOS)
            st.markdown("#### Nuvem de palavras nos nomes de municípios")
            if len(palavras) < 5:
                st.info("Poucas palavras para formar uma nuvem; amplie a busca.")
            else:
                st.image(nuvem_palavras(palavras), width="stretch")
                with st.expander("20 palavras mais frequentes"):
                    st.dataframe([{"Palavra": p, "Frequência": n} for p, n in list(palavras.items())[:20]], width="stretch", hide_index=True)
