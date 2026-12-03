# Saneamento em Foco

Aplicação Streamlit multipágina integrada a uma API FastAPI para análise e
priorização de investimentos em saneamento urbano por Unidade Federativa
(ODS 6). Os dados municipais do SNIS são agregados por UF e ano. A prioridade
combina 40% do déficit de água e 60% do déficit de esgoto.

O projeto integra dois usos de LLM: um **agente de decisão** (Groq) com
ferramentas determinísticas e memória de conversa, e um **resumo de textos** com
modelo local (Qwen3-0.6B). Nenhum deles altera o score de prioridade.

A base é enriquecida com o **IDH-M por UF**, coletado na Wikipédia pela API
`action=parse` e lido com Beautiful Soup, por ação explícita na página
**Coleta web (IDH)** ou com `make idh`. O IDH é contexto ESG e não entra no
score. Os gráficos usam Plotly, e há nuvens de palavras (`wordcloud`).

| Caminho | Conteúdo |
| --- | --- |
| `app.py`, `pages/` | Painel Streamlit (7 páginas) |
| `src/api.py` | API FastAPI |
| `src/graficos.py` | Gráficos Plotly e nuvem de palavras (funções puras) |
| `src/agent_*.py` | Agente: configuração, ferramentas, serviço e contratos |
| `src/llm_*.py` | Resumo local com Qwen |
| `src/data_*.py`, `src/api_data_access.py` | Coleta, agregação, score e dados complementares |
| `tests/` | Testes sem rede, sem chave e sem download de modelos |
| `docs/` | `project_charter.md`, `data_summary.md`, `agente.md`, `llm_local.md` |
| `deploy/` | Serviços systemd da VPS |

## Demonstração

![Painel ESG](docs/img/painel-esg.png)

*Painel ESG (captura de 03/12/2026): ciclo dos dados, KPIs de 2021, evolução nacional, Top 5 de prioridade e representatividade IBGE × SNIS. As recomendações com IA (Groq, `openai/gpt-oss-20b`) aparecem ao clicar em "Gerar recomendações com IA"; os números vêm das ferramentas sobre o SNIS.*

![Agente de decisão respondendo](docs/img/agente-resposta.png)

*Agente de decisão (captura de 03/12/2026): "Quais UFs priorizar em 2021?" seguida de "E só no Nordeste?", que usa a memória da conversa, com "Como o agente chegou a isso" aberto. Esta captura usou `MODEL_NAME=openai/gpt-oss-120b`; o padrão do projeto é `openai/gpt-oss-20b`.*

## Instalação

Requer Python 3.11 ou superior e GNU Make, em Linux/macOS, na raiz do repositório.

```bash
git clone https://github.com/juniorcarvalho/painel-saneamento.git
cd painel-saneamento
make setup        # cria .venv e instala requirements.txt (a 1ª vez baixa o PyTorch CPU)
cp .env.example .env   # opcional: GROQ_API_KEY para o agente
make download-model    # opcional: Qwen3-0.6B para o resumo local
```

## Dados

O CSV municipal do SNIS é baixado à mão no
[Base dos Dados](https://basedosdados.org/dataset/2a543ad8-3cdb-4047-9498-efe7fb8ed697?table=df7cf198-4889-4baf-bb77-4e0e28eb90ca)
e salvo em `data/br_mdr_snis_municipio_agua_esgoto.csv`. `make data` gera o
cache `data/processed/dados_saneamento.json` (não versionado); 2021 é o último
ano com os denominadores urbanos. A API e o painel só leem arquivos locais.

Já versionados, para o painel funcionar sem rede: contagem de municípios do
IBGE (`make ibge` atualiza), IDH-M por UF (`make idh`), malha das UFs e uma
amostra da lista de municípios da Wikipédia (`make scrape` coleta a lista
completa). Detalhes em [`data/README.md`](data/README.md) e em
[`docs/data_summary.md`](docs/data_summary.md).

## Executar

```bash
make dev    # prepara o que faltar e sobe API (8000) e Streamlit (8501); Ctrl+C encerra os dois
```

Painel em [localhost:8501](http://localhost:8501); documentação da API em
[127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Portas e endereços:
`make dev API_PORT=8001 WEB_PORT=8502` ou `API_HOST=0.0.0.0 WEB_HOST=0.0.0.0`.
`make help` lista todos os comandos.

Manualmente, em dois terminais com a `.venv` ativa:

```bash
python -m uvicorn src.api:app --host 127.0.0.1 --port 8000
SANEAMENTO_API_URL=http://127.0.0.1:8000 python -m streamlit run app.py
```

## Páginas

- **Painel ESG:** ciclo coleta → processamento → análise → IA, KPIs, evolução
  nacional, Top 5, mapa do score (clique numa UF para ver a evolução dela),
  boxplot por região, IDH × esgoto (r de Pearson), representatividade
  IBGE × SNIS e "Gerar recomendações com IA".
- **Exploração e ranking:** filtros (mantidos ao trocar de página), métricas,
  gráfico por UF, água × esgoto com as metas de 2033, mapa de calor UF × ano,
  tabela e download do CSV filtrado.
- **Agente de decisão (IA):** chat com memória e "Como o agente chegou a isso".
- **Resumo com IA local:** resumo de textos com o Qwen3-0.6B e nuvem de palavras.
- **Consulta e importação:** consulta na API, download CSV, prévia e envio de
  CSV complementar (formato no texto de ajuda do campo de upload).
- **Coleta web (IDH):** coleta com o progresso de cada etapa e as regras éticas.
- **Metodologia e fontes:** regra do score, fontes, limitações e lista de
  municípios com nuvem de palavras.

**Cache e sessão:** dados da API em `st.cache_data` por 5 min, IDH e
referência municipal por 1 h, malha das UFs em `st.cache_resource`; o cache é
limpo após importar um lote ou coletar o IDH. Filtros, UF em foco, prévia do
upload e conversa do agente ficam em `st.session_state`.

## API

Rotas, modelos de resposta e códigos de erro estão documentados em
`/docs` (Swagger), `/redoc` e `/openapi.json`. Exemplo:

```bash
curl 'http://127.0.0.1:8000/dados?ano=2021&regiao=Norte'
```

Os lotes enviados por `POST /dados` vão para
`data/processed/dados_complementares.json`, separados do cache oficial. Rode a
API com **um worker**: a gravação complementar, a memória do agente e o modelo
local ficam no processo.

## Agente de decisão (Groq)

Agente ReAct (LangGraph, `openai/gpt-oss-20b`) com 7 ferramentas
determinísticas sobre o SNIS; usado na página do agente e no botão do Painel
ESG. Requer `GROQ_API_KEY` no `.env` (modelo em `.env.example`); sem ela, o
resto funciona e `POST /agente` responde 503. O plano gratuito da Groq tem
cerca de 8000 tokens/min: em caso de 429, aguarde ou use "Nova conversa".
Prompt, ferramentas e validação em [`docs/agente.md`](docs/agente.md).

## Resumo com IA local

Qwen3-0.6B em CPU, carregado em `bfloat16` (~1,6 GB de RAM), via
`POST /processar_texto`. `make download-model` baixa os pesos (rede só nessa
etapa). Escolha do modelo e medições em [`docs/llm_local.md`](docs/llm_local.md).

## Hospedagem (VPS de demonstração)

O painel público fica em <https://painel.tisolutio.com.br>, numa VPS Debian 13
com 2 vCPUs, 4 GB de RAM e 2 GB de swap.

- **API:** [Granian](https://github.com/emmett-framework/granian) (ASGI) com
  um worker em `127.0.0.1:8000`. Localmente, `make dev` usa Uvicorn com recarga.
- **Painel:** Streamlit em `127.0.0.1:8501`.
- **Acesso público:** Cloudflare Tunnel, sem portas abertas na VPS; HTTPS na
  Cloudflare e API não exposta. Cloudflare Access libera só e-mails
  autorizados (código por e-mail, sessão de 24 h), o que protege a cota da Groq.
- **Serviços:** `deploy/saneamento-*.service` (systemd, reinício automático).

```bash
make deploy-diff   # lista o que seria enviado, sem alterar nada
make deploy        # testes → rsync → setup, dados, modelo → restart dos serviços
```

O `rsync` não envia `.git`, `.venv`, `.env`, `models/` nem `data/processed/`.
Outro host: `make deploy VPS_HOST=usuario@ip`.

## Testes

```bash
make test   # instala requirements-dev.txt (pytest, httpx) e roda os testes
```

Sem rede, sem `GROQ_API_KEY` e sem download de modelos: o `conftest.py`
bloqueia conexões, o agente e o resumo usam modelos falsos e a coleta do IDH
usa uma resposta real gravada como fixture.

# Uso de IA

Usado claude code modelo opus 5.5 para planejamento das tarefas e revisão do que foi implementado
