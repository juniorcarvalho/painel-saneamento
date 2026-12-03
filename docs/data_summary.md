# Data Summary Report

## 1. Fontes de dados

| Fonte | Tipo e obtenção | Objetivo de uso | Arquivo |
| --- | --- | --- | --- |
| SNIS municipal (Base dos Dados) | CSV, download manual | Indicadores de água e esgoto, score | `data/br_mdr_snis_municipio_agua_esgoto.csv` (não versionado) |
| IBGE Localidades | API JSON (`make ibge`) | Total de municípios por UF, para a representatividade | `data/ibge_municipios_por_uf.json` |
| Wikipédia: IDH por UF | API `action=parse` + Beautiful Soup | Contexto social (IDH-M) no painel e no agente | `data/idh_uf_wikipedia.json` |
| Wikipédia: lista de municípios | HTML estático + Beautiful Soup (`make scrape`) | Referência territorial e nuvem de palavras | `data/processed/municipios_brasil_wikipedia.csv` e amostra versionada |
| IBGE Malhas | GeoJSON, baixado uma vez | Mapa coroplético das UFs | `data/br_uf.geojson` |
| Usuário | CSV via `POST /dados` | Dados complementares, separados dos oficiais | `data/processed/dados_complementares.json` |

**SNIS.** Dataset do Base dos Dados:
<https://basedosdados.org/dataset/2a543ad8-3cdb-4047-9498-efe7fb8ed697?table=df7cf198-4889-4baf-bb77-4e0e28eb90ca>.
CSV com granularidade município × ano, cerca de 119 mil registros, 133
colunas, 27 UFs, de 1995 a 2022. Não há coleta automática do SNIS.

**IBGE Localidades.** `coletar_municipios_ibge` conta os municípios de cada UF
e grava o arquivo versionado com fonte, URL, data de coleta (UTC) e o total
das 27 UFs.

## 2. Indicadores urbanos utilizados

- `ano` e `sigla_uf`;
- `populacao_urbana_residente_agua` e `populacao_urbana_atendida_agua`;
- `populacao_urbana_residente_esgoto` e `populacao_urbana_atendida_esgoto`.

O campo original `populacao_atentida_esgoto` tem erro de nomenclatura na fonte
e não é usado.

## 3. Transformação e agregação

Etapas em `src/data_processing.py`, disparadas por `make data`
(`processar_csv_local`):

1. Ler o CSV com a biblioteca padrão `csv`.
2. Converter ano e valores numéricos, ignorando células vazias ou inválidas.
3. Agrupar os municípios por `ano` e `sigla_uf`.
4. Somar separadamente as populações residentes e atendidas de água e esgoto.
5. Calcular a cobertura estadual pela razão entre as somas (não pela média
   simples dos municípios):

```text
Cobertura de água  = soma(atendida água)  / soma(residente água)  x 100
Cobertura de esgoto = soma(atendida esgoto) / soma(residente esgoto) x 100
```

6. Calcular `Pop_Sem_Saneamento_Milhoes` com o menor atendimento entre água e
   esgoto e o menor denominador urbano disponível.
7. Associar cada UF à sua região.
8. Gravar `data/processed/dados_saneamento.json`: 723 registros UF × ano
   (1995–2021), as fontes e `municipios_informantes` (seção 6).

## 4. Priorização

```text
Score de prioridade = 0,4 x déficit de água + 0,6 x déficit de esgoto
Déficit = 100 - cobertura
```

A população sem saneamento é o impacto absoluto e desempata o ranking. O score
não usa LLM nem variáveis socioeconômicas.

## 5. Limitações e qualidade

- O arquivo tem linhas de 2022, mas os quatro campos urbanos estão vazios nesse
  ano: 2021 é o último ano válido. Índices de outra metodologia não são
  misturados.
- Municípios sem população residente válida não contribuem para o indicador
  da UF.
- O indicador é de cobertura **urbana**, não da população estadual total, e
  não há análise municipal no painel.
- Nem todo município informa ao SNIS; a seção 6 mede isso por UF.

## 6. Representatividade IBGE × SNIS

`processar_csv_local` grava em `municipios_informantes`, para cada ano e UF, o
número de `id_municipio` distintos com `populacao_urbana_residente_agua` e
`populacao_urbana_residente_esgoto` válidas e maiores que zero. A
representatividade é `informantes / total IBGE × 100`, limitada a 100 e
arredondada a uma casa (`GET /representatividade`, Painel ESG).

Em 2021, 2.787 dos 5.571 municípios (50,0%) informaram os dois denominadores.
O de água tem cobertura quase completa (5.312 municípios); o de esgoto, não. Os
menores percentuais estão em AM (8,1%), MA (8,8%) e PI (12,9%): o ranking
dessas UFs se apoia numa parcela pequena dos municípios. A contagem atual do
IBGE é aplicada também aos anos anteriores. A representatividade não altera o
score.

## 7. Coleta web e ética

### IDH por UF (página renderizada pelo MediaWiki)

**Fonte.** [Lista de unidades federativas do Brasil por IDH](https://pt.wikipedia.org/wiki/Lista_de_unidades_federativas_do_Brasil_por_%C3%8Dndice_de_Desenvolvimento_Humano)
(o título curto é um redirect, por isso `redirects=1`).

**Endpoint.** Em vez de um navegador headless (Selenium/Playwright), que pesaria
na RAM da VPS onde o modelo local fica carregado, a coleta chama o endpoint
que entrega o conteúdo da página:
`https://pt.wikipedia.org/w/api.php?action=parse&page=<título>&prop=text|revid&redirects=1&format=json&formatversion=2&maxlag=5`.
A resposta traz o HTML renderizado em `parse.text` e a revisão em
`parse.revid`; o fragmento é lido com Beautiful Soup.

**Adaptação à estrutura.** Entre as várias tabelas `wikitable`, a coleta
escolhe a primeira cujo cabeçalho tem "Unidade federativa" e "IDH", sem índice
fixo. Células mescladas (`colspan`/`rowspan`, inclusive empates) são expandidas
numa grade; a coluna do ano mais recente é achada por regex no cabeçalho; notas
de rodapé são removidas; a vírgula decimal é convertida; os nomes são
comparados sem acento e sem caixa ("Sao Paulo" → `SP`).

**Validação.** Exatamente as 27 siglas, sem duplicidade e IDH em (0, 1]. Se
falhar, um `ValueError` lista o problema e o arquivo anterior é mantido
(gravação por arquivo temporário e substituição atômica).

**Ética.**
- `robots.txt` lido com o User-Agent do projeto: o artigo é permitido. O
  `Disallow: /w/` vale para crawlers; `/w/api.php` segue a API:Etiquette e a
  User-Agent policy da Wikimedia.
- User-Agent identificado:
  `SaneamentoEmFoco/1.0 (educational project; https://github.com/juniorcarvalho/painel-saneamento)`.
- Uma requisição por coleta, sem paralelismo, com `maxlag=5`; em 429/503 ou
  `maxlag`, espera o `Retry-After` (5 s por padrão) e tenta uma única vez mais.
- Intervalo mínimo de 60 s entre coletas (429) e trava contra disparos
  simultâneos (409).
- Coleta só por ação explícita (botão na página Coleta web ou `make idh`).
- Licença CC BY-SA 4.0, com atribuição (título, link, revisão) visível na
  página Coleta web.
- **IBGE Cidades descartado:** responde com um desafio anti-bot da Cloudflare;
  contorná-lo seria antiético.

**Resultado.** Coleta de 03/12/2026: IDH-M 2024, revisão 73641961, DF 0,866
(maior) e MA 0,745 (menor). O arquivo guarda `fonte`, `titulo`, `url_artigo`,
`endpoint`, `revid`, `licenca`, `atribuicao`, `ano_referencia`, `coletado_em` e
`idh_por_uf`.

**Uso.** Contexto ESG (dimensão Social): dispersão IDH × esgoto no Painel ESG
(r de Pearson ≈ 0,65 com o esgoto urbano de 2021), hover do mapa e campos
`idh`/`idh_ano` nas ferramentas `indicadores_uf` e `comparar_ufs`, via
`GET /contexto/idh`. O IDH é de 2024 e o SNIS termina em 2021: a relação é de
contexto, não de causa, e o IDH não entra no score.

### Lista de municípios (HTML estático)

`coletar_municipios_wikipedia` baixa a
[Lista de municípios do Brasil](https://pt.wikipedia.org/wiki/Lista_de_munic%C3%ADpios_do_Brasil)
com uma requisição identificada, percorre as tabelas alfabéticas com Beautiful
Soup, normaliza município e UF, remove vazios e duplicatas e grava
`data/processed/municipios_brasil_wikipedia.csv` (`make scrape`). A página não
lista Brasília nas tabelas; a extração acrescenta Brasília/DF como ajuste
documentado, marcado na coluna `observacao`. Sem a coleta completa, o painel
usa a amostra versionada `data/municipios_brasil_wikipedia_amostra.csv`
(53 registros das 27 UFs, dois por estado e Brasília), identificada como
amostra na tela. Não é amostra estatística. Critérios em `data/README.md`.

## 8. Dados complementares

`POST /dados` recebe as sete colunas `Ano`, `UF`, `Sigla`, `Regiao`,
`Atendimento_Agua`, `Atendimento_Esgoto` e `Pop_Sem_Saneamento_Milhoes`
(percentuais de 0 a 100, população finita e não negativa, sigla coerente com a
região, sem campos extras). Score e déficits são calculados no servidor. A
página de importação também aceita as seis colunas municipais da seção 2 e as
agrega por UF e ano antes do envio, com as mesmas regras do pipeline.

Os lotes vão para `data/processed/dados_complementares.json`, nunca para o
cache oficial. Cada registro recebe `Origem: complementar` e `Importado_Em`
(UTC, data da importação, não da coleta pelo usuário). Não há verificação de
autenticidade nem deduplicação: reenvios criam novas linhas para a mesma
UF/ano, e somas populacionais podem contar a mesma população duas vezes. A
Exploração começa pela origem oficial, e as ferramentas do agente usam só
`Origem == "oficial"`.

## 9. Do dado ao insight

```text
CSV SNIS → processar_csv_local → dados_saneamento.json → calcular_prioridade
  → montar_registros (oficial + complementar) → GET /dados → Painel e Exploração
  → ferramentas do agente (só oficial) → POST /agente → recomendações
API IBGE → ibge_municipios_por_uf.json → GET /representatividade → Painel ESG
Wikipédia → idh_uf_wikipedia.json → GET /contexto/idh → Painel ESG e agente
```

As ferramentas do agente devolvem JSON com os números, ou `ERRO:` quando
faltam dados; o LLM não os recalcula (`docs/agente.md`). O resumo local
(Qwen3-0.6B) trabalha sobre textos fornecidos pelo usuário, com título e
origem declarados, sem persistência (`docs/llm_local.md`). Nenhum dos dois
altera os indicadores ou o score.

## 10. Visualizações, cache e estado de sessão

- **Plotly** (`src/graficos.py`, funções puras testadas sem o Streamlit):
  - Painel ESG: mapa coroplético do score com seleção por clique, série da UF
    em foco, boxplot por região e dispersão IDH × esgoto com reta de mínimos
    quadrados.
  - Exploração: dispersão água × esgoto com as metas de 2033 e mapa de calor
    UF × ano.
- **Nuvens de palavras** (`wordcloud`): nomes de municípios (Metodologia) e
  texto enviado ao resumo. Descartam stopwords em português, números e tokens
  de até 2 caracteres.
- **Cache:** `carregar_registros` e a representatividade com
  `st.cache_data(ttl=300)`; IDH e referência municipal com `ttl=3600`; malha
  com `st.cache_resource`. `invalidar_cache_dados()` limpa os caches após
  importação ou coleta. Erros da API não são cacheados.
- **Estado de sessão:** filtros da exploração e da consulta com chave-espelho
  (`filtros_exploracao`, `filtros_consulta`), porque o Streamlit descarta o
  estado de widgets de páginas não exibidas; UF em foco do painel; prévia
  validada do upload (relida só quando o arquivo muda); histórico e
  `thread_id` do agente; `coleta_em_andamento` desativa o botão durante a
  coleta.
