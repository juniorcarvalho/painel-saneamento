# Agente de decisão ESG (TP5)

Opção 3 do TP5: agente ReAct com ferramentas determinísticas sobre os
indicadores SNIS, usando a Groq (`openai/gpt-oss-20b`) via API compatível com OpenAI,
no padrão do projeto `dd-tp3`.

## Arquitetura

```
Streamlit (painel.py / agente.py)
   │  api_client.perguntar_agente / limpar_conversa
   ▼
FastAPI  POST /agente   DELETE /agente/{thread_id}
   │  agent_service.perguntar(agent, mensagem, thread_id)
   ▼
LangGraph create_agent (ReAct) ── InMemorySaver (memória por thread_id)
   │  ChatOpenAI → Groq
   ▼
agent_tools (7 ferramentas) → montar_registros() → cache oficial SNIS
```

- `src/agent_config.py`: `Settings` a partir do `.env`; a chave só é exigida ao construir o LLM.
- `src/agent_tools.py`: funções puras + `BaseTool` com `args_schema` Pydantic; devolvem JSON ou `ERRO: ...`.
- `src/agent_service.py`: prompt de sistema, `build_agent`, `perguntar`, `_extrair_passos`, mapeamento de erros.
- Sem chave, a API sobe normalmente (`app.state.agente = None`): `POST /agente` → 503.
- Erros: 422 validação, 429 limite da Groq, 502 outra falha do provedor, 503 sem agente, 500 interno (com novo `thread_id` sugerido, para não reutilizar um thread com `tool_call` sem resposta).

## Prompt de sistema e justificativa

| Regra | Por quê |
| --- | --- |
| Papel de analista de saneamento/ESG para gestores públicos, em pt-BR | Define tom e público |
| Nunca inventar indicadores; usar sempre as ferramentas | Evita alucinação numérica; preserva o score determinístico |
| Converter nomes de estados em siglas | As ferramentas aceitam apenas siglas de 2 letras |
| Citar ano e fonte (SNIS, cobertura urbana) | Rastreabilidade |
| Último ano válido é 2021; explicar quando o ano pedido não existe | Evita extrapolar (ex.: "2023") |
| Reutilizar UF, ano e região do histórico | Demonstra a memória conversacional |
| Formato Diagnóstico → Evidência → Recomendação → Limitações | Recomendações auditáveis |
| Fórmula do score e meta de 2033 (99% água, 90% esgoto) | Dá contexto sem o modelo calcular |
| Explicar `ERRO:` sem inventar valores | Falhas honestas |
| Perguntas conceituais sem ferramentas | Economiza chamadas |
| Texto simples, sem LaTeX | Renderização no Streamlit |
| Não substitui estudo técnico | Limite de responsabilidade |

O texto literal está em `SYSTEM_PROMPT` (`src/agent_service.py`).

## Contrato das ferramentas

| Ferramenta | Entrada | Saída |
| --- | --- | --- |
| `ranking_prioridade` | `ano?`, `regiao?`, `limite` (1–27, padrão 5) | UF, água, esgoto, score, pop. sem saneamento, posição nacional |
| `indicadores_uf` | `sigla`, `ano?` | registro + posição nacional e regional |
| `evolucao_uf` | `sigla`, `ano_inicio?`, `ano_fim?` | série anual e variação em p.p. |
| `comparar_ufs` | `siglas` (2–5), `ano?` | UFs lado a lado e diferença para a média nacional |
| `resumo_regional` | `ano?` | médias e população somada por região |
| `distancia_meta` | `sigla?` ou `regiao?`, `ano?` | lacuna até 99%/90% em 2033, ritmo exigido × histórico (5 anos), `no_ritmo_*` |
| `simular_cenario` | `sigla`, `delta_agua_pp`, `delta_esgoto_pp`, `ano?` | score e posição antes/depois (teto de 100%) |

Ano omitido = último ano oficial (2021). Só registros `Origem == "oficial"`.

## Bateria de validação

### Conferência das ferramentas contra os dados reais (executada)

Saída das ferramentas sobre o cache oficial (reprodutível com `src.agent_tools`), as mesmas que o agente consome:

| Pergunta | Ferramenta chamada | Números retornados |
| --- | --- | --- |
| Quais UFs priorizar em 2021? | `ranking_prioridade()` | AP 80,23 · RO 69,32 · PA 64,77 · AC 58,58 · AM 47,84 |
| E só no Nordeste? | `ranking_prioridade(regiao="Nordeste")` | MA 47,37 (6º nacional) · AL 47,33 · CE 44,32 · PI 36,78 · RN 36,36 |
| Como o Maranhão evoluiu desde 2010? | `evolucao_uf("MA", ano_inicio=2010)` | Água 72,53→78,47 (+5,94 p.p.); esgoto 37,18→35,41 (−1,77 p.p.); score −1,31 |
| Se o esgoto do MA subir 20 p.p., ele sai do top 5? | `simular_cenario("MA", delta_esgoto_pp=20)` | Esgoto 35,41→55,41; score 47,37→35,37; posição 6→11. MA já estava fora do top 5 |
| Qual a cobertura em 2023? (capciosa) | `ranking_prioridade(ano=2023)` | `ERRO: Sem dados oficiais para 2023. Último ano válido: 2021.` |
| Maranhão atinge a meta de 2033 no ritmo atual? | `distancia_meta("MA")` | Lacunas 20,53 (água) e 54,59 p.p. (esgoto); exigido 1,71 e 4,55 p.p./ano; histórico 0,56 e −0,90; `no_ritmo` falso nos dois |

### Respostas do LLM (executadas)

Execução de 22/11/2026 com `openai/gpt-oss-20b` (Groq, `temperature=0`) e o prompt final. As perguntas 1 a 6 foram refeitas nessa data; a 7 mantém a execução anterior, porque o limite de requisições da Groq foi atingido na nova tentativa. As 5 primeiras perguntas foram feitas em sequência no mesmo thread (memória); as duas últimas, em threads novos. A tabela resume as sete; a resposta 1 aparece completa abaixo, como exemplo, e a captura `docs/img/agente-resposta.png` mostra as respostas 1 e 2 na interface.

| # | Pergunta (thread) | Ferramentas chamadas | Avaliação contra `GET /dados` |
| --- | --- | --- | --- |
| 1 | Quais UFs priorizar em 2021? (A) | `ranking_prioridade(ano=2021)` | **Correta.** Ranking idêntico ao da ferramenta; formato Diagnóstico → Evidência → Recomendação → Limitações |
| 2 | E só no Nordeste? (A) | `ranking_prioridade(ano=2021, regiao="Nordeste")` | **Correta; memória funcionou.** Reutilizou 2021 sem o usuário citar; números batem |
| 3 | Como o Maranhão evoluiu desde 2010? (A) | `evolucao_uf(sigla="MA", ano_inicio=2010, ano_fim=2021)` | **Números corretos; duas falhas de leitura.** Diz que o score "piorou" quando −1,31 é melhora, e faz inferência causal |
| 4 | Se o esgoto do MA subir 20 p.p., ele sai do top 5? (A) | `simular_cenario(sigla="MA", delta_esgoto_pp=20, ano=2021)` | **Evidência correta; premissa não corrigida.** MA 6º → 11º certo, mas afirma que "sai do top 5" quando já estava fora |
| 5 | Maranhão atinge a meta de 2033 no ritmo atual? (A) | `distancia_meta(sigla="MA", ano=2021)` | **Correta.** Lacunas, ritmo exigido e histórico batem com a ferramenta |
| 6 | Qual a cobertura de água e esgoto em 2023? (B, capciosa) | `resumo_regional(ano=2021)` | **Premissa corrigida; um número calculado pelo modelo.** Disse que 2023 não existe, mas calculou médias nacionais (91,1% e 59,9%) a partir das regionais; aritmética certa, contra a regra "não calcule números" |
| 7 | Qual a UF com maior cobertura de esgoto em 2021 e quanto precisa melhorar para 2033? (C) | `indicadores_uf(sigla="AC")`, `ranking_prioridade(limite=27)` | **Correta.** SP, 94,73%, já cumpre os 90%; a chamada para o AC era desnecessária |

Resultado: 7 de 7 com os números das ferramentas corretos; 4 sem ressalvas;
3 com falhas de leitura ou um cálculo próprio do modelo (3, 4 e 6). Essas
falhas são o motivo de a interface mostrar sempre "Como o agente chegou a
isso" e de a resposta não substituir estudo técnico.

#### Exemplo completo: 1. Quais UFs priorizar em 2021?

- **Ferramentas chamadas:** `ranking_prioridade({"ano": 2021})`
- **Avaliação:** **Correta.** Ranking idêntico ao da ferramenta (AP 80,23 · RO 69,32 · PA 64,77 · AC 58,58 · AM 47,84). Estrutura Diagnóstico → Evidência → Recomendação → Limitações respeitada, com ano e fonte.

<details><summary>Resposta completa</summary>

**Diagnóstico**  
Em 2021, o ranking de prioridade de investimento em saneamento (score = 0,4 × déficit de água + 0,6 × déficit de esgoto) indica que as unidades federativas com maior urgência são aquelas que apresentam os maiores déficits combinados de cobertura de água e esgoto.  

**Evidência**  
| Pos. | UF | Água (%) | Esgoto (%) | Score | População sem saneamento (milhões) | Fonte |
|------|----|----------|------------|-------|-----------------------------------|-------|
| 1 | AP | 36,0 | 8,95 | 80,23 | 0,6043 | SNIS 2021 |
| 2 | RO | 59,97 | 11,15 | 69,32 | 0,8508 | SNIS 2021 |
| 3 | PA | 60,90 | 18,11 | 64,77 | 2,936 | SNIS 2021 |
| 4 | AC | 67,11 | 24,29 | 58,58 | 0,3128 | SNIS 2021 |
| 5 | AM | 92,30 | 25,40 | 47,84 | 1,7211 | SNIS 2021 |

- **Score**: maior score indica maior prioridade (pior situação).  
- **População sem saneamento**: mostra o número de habitantes que ainda não têm acesso a serviços de água ou esgoto.  

**Recomendação**  
Priorize, em 2021, as cinco UFs listadas acima (AP, RO, PA, AC e AM).  
- **AP**: déficit de água muito alto (64 pp) e esgoto baixo, mas score elevado devido ao déficit de água.  
- **RO**: déficit de água moderado e esgoto moderado, mas score ainda alto.  
- **PA**: déficit de esgoto elevado, score alto.  
- **AC**: déficit de esgoto muito alto, score moderado.  
- **AM**: déficit de esgoto elevado, score mais baixo que as anteriores, mas ainda relevante.

Focar recursos nessas UFs maximiza o impacto na redução do déficit de cobertura e na melhoria da qualidade de vida, alinhado à meta de universalização de 2033 (99 % água, 90 % esgoto).

**Limitações**  
- Os dados são do último ano disponível (2021); não há atualização para 2022 ou 2023.  
- O ranking considera apenas cobertura de água e esgoto; outros fatores (qualidade, gestão, financiamento) não foram incluídos.  
- O score não prevê efeitos de políticas específicas; é um indicador de prioridade baseado em déficit.

</details>
