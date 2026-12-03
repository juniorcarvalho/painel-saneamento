# Project Charter: Saneamento em Foco

## 1. Título e ODS

**Título:** Saneamento em Foco: Priorização de Investimentos em Saneamento
Básico por Unidade Federativa.

**ODS 6 – Água Potável e Saneamento**, metas 6.1 (acesso universal e
equitativo à água potável segura) e 6.2 (acesso a saneamento e higiene
adequados). O Brasil tem grandes disparidades regionais de cobertura; o projeto
consolida os dados urbanos do SNIS por UF para identificar os estados com
maiores déficits de água e esgoto.

**Pilares ESG:**
- **G (governança):** critério de alocação de recurso público transparente e
  rastreável (fórmula pública, dados visíveis, IA que não altera o score).
- **E/S (ambiental e social):** saúde, dignidade e proteção de corpos hídricos;
  o IDH-M por UF entra como contexto social.

O benchmark é a universalização de 2033 do Marco Legal do Saneamento
(Lei 14.026/2020): **99% de água e 90% de esgoto**.

## 2. Problema de negócio

Pergunta principal: "Quais Unidades Federativas apresentam os maiores déficits
urbanos de água e esgoto e devem ser priorizadas para alocação de recursos?"

Decisores públicos, organizações sociais e analistas de impacto precisam
comparar indicadores de diferentes anos e estados sem consolidar manualmente
milhares de registros municipais. O projeto transforma a base municipal em
indicadores estaduais comparáveis, exportáveis e explicados por IA.

## 3. Público-alvo e stakeholders

- **Tomadores de decisão (gestores públicos):** ranking, mapa e recomendações do agente.
- **Analistas de impacto e ONGs:** comparação de anos, regiões, coberturas e déficits.
- **Usuários técnicos:** API, tabelas e exportação dos registros filtrados.
- **Avaliadores acadêmicos (professores e estudantes):** reprodutibilidade e documentação.

## 4. Escopo

### No escopo

- CSV municipal do SNIS (`data/br_mdr_snis_municipio_agua_esgoto.csv`),
  agregado por UF e ano com ponderação pela população urbana residente.
- Score de prioridade determinístico (seção 6), ranking, filtros, gráficos,
  tabela e download.
- Aplicação Streamlit multipágina integrada a uma API FastAPI local.
- Importação de CSV complementar via `POST /dados`, separada do dado oficial e
  com proveniência.
- Representatividade por UF: municípios que informaram ao SNIS ÷ municípios do
  IBGE (API de Localidades).
- Coleta ética do IDH-M por UF na Wikipédia (API `action=parse` + Beautiful
  Soup) e lista de municípios da Wikipédia (Beautiful Soup → CSV).
- Resumo de textos de saneamento com modelo local (Qwen3-0.6B).
- Agente de decisão (Groq, `openai/gpt-oss-20b`) com ferramentas
  determinísticas e memória de conversa.
- Organização com CRISP-DM e TDSP.
- Extra: VPS de demonstração com deploy automatizado (`make deploy`).

### Fora do escopo

- Análise municipal, de bairros ou da cobertura não urbana.
- LLM alterar ou recalcular o score; recomendações sem os dados das
  ferramentas exibidos.
- Variáveis socioeconômicas (PIB, IDH, renda) no score. O IDH é só contexto.
- Coleta automática durante a navegação: só por ação explícita (página Coleta
  web, `make idh`, `make ibge`, `make scrape`).
- Transações financeiras ou contratos.

## 5. Dados e pipeline

| Fonte | Tipo | Uso |
| --- | --- | --- |
| SNIS municipal (CSV, Base dos Dados) | Tabular, download manual | Indicadores e score |
| IBGE Localidades (API) | JSON | Total de municípios por UF (representatividade) |
| Wikipédia, IDH por UF (API + Beautiful Soup) | HTML renderizado | Contexto social no painel e no agente |
| Wikipédia, lista de municípios (Beautiful Soup) | HTML estático → CSV | Referência territorial e nuvem de palavras |
| CSV do usuário (`POST /dados`) | Tabular | Dados complementares, identificados por origem |

Fluxo: CSV municipal → `make data` (`processar_csv_local`) → cache
`data/processed/dados_saneamento.json` → API FastAPI → páginas Streamlit →
agente e resumo. Os percentuais estaduais são a razão entre as somas das
populações atendidas e residentes; 2021 é o último ano com denominadores
urbanos (os campos de 2022 estão vazios). Detalhes em `docs/data_summary.md`.

Módulos: `src/data_access.py` (leitura, coletas e cache), `src/data_processing.py`
(agregação, score, representatividade), `src/api_data_access.py` (dados
complementares), `src/api.py` (rotas), `src/api_client.py` (cliente HTTP do
Streamlit), `src/agent_*.py` (agente), `src/llm_*.py` (resumo local),
`app.py` e `pages/` (interface).

## 6. Regra de priorização

```text
Score de prioridade = 0,4 x déficit de água + 0,6 x déficit de esgoto
Déficit = 100 - cobertura
```

A população sem saneamento é o impacto absoluto e desempata o ranking. A IA
redige recomendações a partir do score, sem alterá-lo.

## 7. Metas e indicadores de sucesso

| Meta | Indicador mensurável |
| --- | --- |
| Justificar as prioridades de qualquer ano | Top 3 de cada ano (1995–2021) identificado no ranking, com água, esgoto e score visíveis |
| Medir a distância até a universalização | Lacuna de cada UF até 99%/90% em 2033, em p.p., e ritmo exigido × histórico de 5 anos (`distancia_meta`) |
| IA sem números inventados | Números das respostas vindos de ferramentas e exibidos em "Como o agente chegou a isso". Validação de 22/11/2026: 7 de 7 com os números das ferramentas corretos; 1 com uma média calculada pelo modelo (aritmética certa, contra a regra do prompt) |
| Agente validado | 7 perguntas de teste (incluindo memória e uma capciosa sobre 2023) conferidas contra `GET /dados`: 4 sem ressalvas, 3 com falhas de leitura registradas (`docs/agente.md`) |
| Qualidade da coleta web | IDH gravado só com as 27 UFs, sem duplicidade e com valor entre 0 e 1 |
| Transparência da base | Representatividade publicada para as 27 UFs em cada ano |
| Desempenho do resumo local | ~8 s por resumo e ~1,6 GB de RAM na VPS de 4 GB |
| Reprodutibilidade | `make test` passa sem rede, sem chave e sem baixar modelos; `make dev` sobe o ambiente completo |

Metas de impacto no uso real (por exemplo, redução do tempo de análise)
exigiriam medição com usuários e não são consideradas comprovadas.

## 8. Escolhas de IA

**Por que a Opção 3 (agentes) do TP5:** o ativo do projeto são indicadores
estruturados, não um corpus textual. Um agente com ferramentas automatiza a
análise e recomenda com base no benchmark de 2033. A memória conversacional
(Opção 1) vem junto, pela memória por `thread_id` do LangGraph ("E só no
Nordeste?"). A sumarização (Opção 2) já existe como resumo local.

**Engenharia de prompts** (`docs/agente.md`): papel de analista ESG, formato
Diagnóstico → Evidência → Recomendação → Limitações, proibição de inventar
números, ano e fonte citados.

**Groq/`gpt-oss-20b` no agente:** precisa de *tool calling* confiável, que o
Qwen3-0.6B em CPU não entrega com latência aceitável. A Groq oferece baixa
latência, custo zero no plano gratuito e API compatível com OpenAI.

**Qwen3-0.6B no resumo:** roda localmente em CPU, sem enviar o texto a
terceiros; venceu o Qwen2.5-1.5B-Instruct em latência, memória e fidelidade
(`docs/llm_local.md`).

## 9. Riscos e mitigações

| Risco | Mitigação |
| --- | --- |
| CSV ausente ou alterado | Validação das colunas, erro claro (`make dev`/`make data`), último cache válido mantido |
| Campos urbanos vazios em alguns anos | Combinações sem denominador descartadas; limitação documentada |
| Inconsistência entre municípios | Conversão validada; percentuais por soma ponderada, não por média |
| API local indisponível | Mensagens na interface; a metodologia continua acessível |
| Lotes complementares sobrepostos ou corrompidos | Origem por linha, gravação atômica, erro explícito sem descarte silencioso |
| Fonte web muda ou nega acesso | `robots.txt`, validação das 27 UFs, 502/429 tratados; o arquivo anterior é mantido |
| Limite de taxa ou falha da Groq | 429/502 com mensagem clara; o resto do painel funciona sem o agente |
| Alucinação de números | O LLM não calcula; o prompt proíbe inventar; os dados das ferramentas ficam visíveis |
| Envio de dados a terceiros | Só a pergunta e saídas agregadas vão à Groq; sem dados pessoais; chave no `.env` |
| Memória volátil do agente | Perde-se ao reiniciar a API; "Nova conversa" descarta o thread |
| Várias instâncias da API | Uso suportado com um worker; escalar exigiria banco de dados |

## 10. Histórico por TP

- **TP1:** problema, ODS, artefatos TDSP e demo Streamlit com amostra dos dados.
- **TP2:** interatividade, Beautiful Soup (municípios), cache, sessão e upload/download.
- **TP3:** múltiplas páginas, API FastAPI (GET/POST) e planejamento do uso de LLM.
- **TP4:** resumo local com Qwen3-0.6B, response models e tratamento de erros.
- **TP5:** agente de decisão, painel final com o ciclo completo, coleta do IDH e representatividade.
