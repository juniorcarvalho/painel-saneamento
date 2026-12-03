# Amostra da referência municipal

`municipios_brasil_wikipedia_amostra.csv` é um recorte do CSV local gerado
pelo scraper `coletar_municipios_wikipedia`, a partir da
[Lista de municípios do Brasil na Wikipédia](https://pt.wikipedia.org/wiki/Lista_de_munic%C3%ADpios_do_Brasil).

- Formato: CSV UTF-8, separado por vírgulas, com `municipio`, `uf`, `estado`
  e `observacao`.
- Conteúdo: os primeiros dois registros disponíveis de cada estado na ordem do
  arquivo coletado, ordenado por UF e município, mais Brasília/DF: 53
  registros das 27 UFs. A página cita o Distrito Federal (Brasília) só no
  texto introdutório, fora das tabelas, por isso a extração o acrescenta como
  ajuste documentado, identificado na coluna `observacao`.
- Finalidade: permitir consultar a referência territorial após clonar o
  projeto, sem rede nem execução prévia do scraper.
- Limitações: recorte demonstrativo, sem representatividade estatística,
  código IBGE ou indicadores de saneamento. Não participa do score.

O carregamento prefere `data/processed/municipios_brasil_wikipedia.csv` quando
esse arquivo existe; na ausência dele, utiliza automaticamente a amostra e
a interface identifica o recorte.
O cache da referência municipal na interface expira em 1 h e é limpo após uma
coleta pela página Coleta web.

Para atualizar a referência completa, a partir da raiz e com o ambiente ativo:

```bash
SCRAPE_MUNICIPIOS=1 python src/data_access.py
```

A execução não substitui esta amostra. Caso o recorte seja atualizado
futuramente, revise os registros, a proveniência e a data documentada.

# Contagem de municípios do IBGE

`ibge_municipios_por_uf.json` traz o total de municípios de cada uma das 27
UFs, contado a partir da
[API de Localidades do IBGE](https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado).

- Formato: JSON UTF-8 com `fonte`, `url`, `coletado_em` (UTC) e
  `municipios_por_uf`.
- Coleta: 03/12/2026, 5.571 municípios. Atualize com `make ibge`
  (`IBGE_MUNICIPIOS=1 python src/data_access.py`).
- Finalidade: denominador da representatividade IBGE × SNIS no Painel ESG.
  O arquivo é versionado para que o painel funcione sem rede.
- Limitações: é a divisão territorial atual, aplicada também aos anos
  anteriores do SNIS, em que o número de municípios podia ser diferente. Não
  participa do score.

# IDH por UF (Wikipédia)

`idh_uf_wikipedia.json` traz o IDH-M mais recente de cada uma das 27 UFs,
lido da
[Lista de unidades federativas do Brasil por IDH](https://pt.wikipedia.org/wiki/Lista_de_unidades_federativas_do_Brasil_por_%C3%8Dndice_de_Desenvolvimento_Humano)
pelo endpoint `https://pt.wikipedia.org/w/api.php?action=parse` (JSON com o
HTML renderizado), lido com Beautiful Soup.

- Formato: JSON UTF-8 com `fonte`, `titulo`, `url_artigo`, `endpoint`, `revid`
  (revisão do artigo, para reprodutibilidade), `licenca`, `atribuicao`,
  `ano_referencia`, `coletado_em` (UTC) e `idh_por_uf` (`{sigla: valor}`).
- Coleta: 02/12/2026, IDH-M 2024, revisão 73641961. Atualize pela página
  **Coleta web (IDH)** ou com `make idh` (`IDH_WIKIPEDIA=1 python src/data_access.py`).
- Validação: exatamente as 27 UFs, sem duplicidade e IDH em (0, 1]. Se a
  página mudar e a validação falhar, o arquivo anterior é mantido.
- Licença: texto da Wikipédia sob CC BY-SA 4.0; a atribuição aparece na
  página Coleta web.
- Finalidade: contexto ESG (dimensão Social) no Painel ESG (dispersão IDH ×
  esgoto, mapa) e nas ferramentas `indicadores_uf` e `comparar_ufs` do agente.
  O arquivo é versionado para que o painel funcione sem rede.
- Limitações: o IDH-M é de 2024 e o SNIS termina em 2021; a comparação é de
  contexto, não de causa. Não participa do score.

# Malha das UFs (IBGE)

`br_uf.geojson` é a malha das 27 UFs da
[API de Malhas do IBGE](https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson&qualidade=minima&intrarregiao=UF)
(qualidade mínima, cerca de 98 KB), baixada uma vez em 03/12/2026. Cada
feature tem a propriedade `codarea` com o código IBGE da UF (por exemplo,
`"21"` = MA), ligado à sigla por `CODIGO_IBGE_POR_UF` em
`src/data_processing.py`. Alimenta o mapa do score no Painel ESG.
