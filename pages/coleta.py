"""Coleta web do IDH por UF (Wikipédia), disparada só por ação explícita do usuário."""

import streamlit as st

from src.api_client import APIError, coletar_idh
from src.ui_helpers import carregar_referencia_municipios, consultar_idh_cache, invalidar_cache_dados

st.header("Coleta web (IDH por UF)")
st.write(
    "Enriquece a base com o **IDH-M por unidade federativa**, lido da Wikipédia em português "
    "(\"Lista de unidades federativas do Brasil por IDH\"). O IDH é variável de contexto ESG "
    "(dimensão Social): aparece no Painel ESG e nas ferramentas do agente, mas **não entra no score**."
)
with st.expander("Como a coleta funciona e regras éticas aplicadas"):
    st.markdown(
        "- **Conteúdo dinâmico sem navegador:** o cliente chama o mesmo endpoint que entrega o conteúdo da página, "
        "`/w/api.php?action=parse` (resposta JSON com o HTML renderizado), e lê o fragmento com Beautiful Soup. "
        "Não há navegador headless, para poupar a memória do servidor.\n"
        "- **Adaptação à estrutura:** a tabela é localizada pelo cabeçalho (\"Unidade federativa\" e \"IDH\"), "
        "não por posição; células mescladas (`colspan`/`rowspan`, inclusive empates) são expandidas; "
        "a coluna usada é a do ano mais recente; notas de rodapé são removidas; \"0,866\" vira 0.866.\n"
        "- **Validação:** exatamente as 27 UFs, sem duplicidade, IDH entre 0 e 1. Se falhar, o arquivo anterior é mantido.\n"
        "- **Ética:** o `robots.txt` é consultado para o artigo; a API segue a API:Etiquette e a User-Agent policy da "
        "Wikimedia (User-Agent identificado com o endereço do projeto, uma requisição por coleta, sem paralelismo, "
        "`maxlag=5`, espera do `Retry-After` e uma única nova tentativa). Há intervalo mínimo de 60 s entre coletas.\n"
        "- **Licença:** texto da Wikipédia sob CC BY-SA 4.0; a atribuição com a revisão (`revid`) fica visível abaixo.\n"
        "- **Fonte descartada:** o IBGE Cidades responde com um desafio anti-bot; contorná-lo seria antiético."
    )

st.session_state.setdefault("coleta_em_andamento", False)
clicou = st.button("Coletar IDH agora", type="primary", disabled=st.session_state["coleta_em_andamento"])
if clicou:
    st.session_state["coleta_em_andamento"] = True
    with st.status("Coletando…", expanded=True) as status:
        try:
            resultado = coletar_idh()
        except APIError as exc:
            status.update(label="Falha na coleta", state="error")
            st.error(str(exc))
        else:
            for etapa in resultado["etapas"]:
                marca = "✓" if etapa.get("status") == "ok" else "✗"
                st.write(f"{marca} **{etapa.get('nome')}**: {etapa.get('detalhe')} ({etapa.get('ms')} ms)")
            status.update(
                label=f"Coleta concluída: {resultado['total_ufs']} UFs, IDH-M {resultado.get('ano_referencia')}",
                state="complete",
            )
            st.session_state["ultima_coleta_idh"] = resultado
            invalidar_cache_dados()
            carregar_referencia_municipios.clear()
        finally:
            st.session_state["coleta_em_andamento"] = False

st.subheader("IDH por UF disponível")
try:
    idh = consultar_idh_cache()
except APIError as exc:
    st.info(f"Ainda não há IDH coletado ({exc}). Use o botão acima ou `make idh`.")
else:
    st.caption(
        f"IDH-M {idh['ano_referencia']}, coletado em {idh.get('coletado_em') or 'data não informada'}. "
        "O cache da interface expira em 1 h ou é limpo após uma coleta."
    )
    st.dataframe(sorted(idh["itens"], key=lambda item: -item["IDH"]), width="stretch", hide_index=True)
    titulo = idh.get("titulo") or "Wikipédia"
    link = idh.get("url_artigo")
    st.markdown(
        f"**Atribuição:** [{titulo}]({link}), Wikipédia em português, revisão {idh.get('revid')}, "
        f"licença [{idh['licenca']}](https://creativecommons.org/licenses/by-sa/4.0/deed.pt-br)."
        if link else f"**Atribuição:** {idh['atribuicao']}"
    )
