import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from src import agent_tools, api, api_client, data_access
from src.data_access import (
    ColetaNaoPermitida,
    FonteIndisponivel,
    FonteLimitada,
    _AguardarFonte,
    carregar_idh_uf,
    coletar_idh_wikipedia,
    extrair_idh_wikipedia,
    extrair_municipios_wikipedia,
)
from src.data_processing import REGIAO_POR_UF, anexar_idh

FIXTURE = Path(__file__).parent / "fixtures" / "idh_wikipedia_parse.json"
RESPOSTA = json.loads(FIXTURE.read_text(encoding="utf-8"))
HTML = RESPOSTA["parse"]["text"]


def tabela_simples(linhas, cabecalho=("Posição", "Unidade federativa", "IDH-M Em 2024", "IDH-M Em 2023")):
    """Tabela sintética com cabeçalho em uma linha e as colunas na ordem pedida."""
    cab = "".join(f"<th>{c}</th>" for c in cabecalho)
    corpo = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in linha) + "</tr>" for linha in linhas)
    return f'<table class="wikitable"><tr>{cab}</tr>{corpo}</table>'


# --- extração ----------------------------------------------------------------

def test_extrair_idh_da_fixture_real():
    ano, idh = extrair_idh_wikipedia(HTML)
    assert ano == 2024
    assert set(idh) == set(REGIAO_POR_UF) and len(idh) == 27
    assert idh["DF"] == 0.866 and idh["SP"] == 0.838 and idh["MA"] == 0.745
    # empates usam rowspan na fonte: TO repete o valor de MS, PE o do AM
    assert idh["TO"] == idh["MS"] == 0.797
    assert idh["PE"] == idh["AM"] == 0.767


def test_extrair_idh_sem_uma_uf_gera_value_error():
    sem_acre = re.sub(r"<tr[^>]*>(?:(?!</tr>).)*?>Acre</a>.*?</tr>", "", HTML, count=1, flags=re.S)
    assert sem_acre != HTML
    with pytest.raises(ValueError, match="faltantes: AC"):
        extrair_idh_wikipedia(sem_acre)


def test_extrair_idh_colunas_reordenadas():
    _, original = extrair_idh_wikipedia(HTML)
    linhas = [
        (f"0,{int(v * 1000) - 5}", f"{v:.3f}".replace(".", ","), data_access.ESTADO_POR_UF[s], str(i))
        for i, (s, v) in enumerate(original.items(), 1)
    ]
    html = tabela_simples(linhas, ("IDH-M Em 2023", "IDH-M Em 2024", "Unidade federativa", "Posição"))
    ano, idh = extrair_idh_wikipedia(html)
    assert ano == 2024 and idh == original


def test_extrair_idh_nomes_sem_acento_e_notas():
    linhas = [(1, f"{nome.replace('ã', 'a').replace('á', 'a')}<sup class=\"reference\">[1]</sup>", "0,8", "0,7") for nome in data_access.ESTADO_POR_UF.values()]
    ano, idh = extrair_idh_wikipedia(tabela_simples(linhas))
    assert ano == 2024 and idh["SP"] == 0.8 and idh["AP"] == 0.8


def test_extrair_idh_valor_invalido_e_duplicado():
    nomes = list(data_access.ESTADO_POR_UF.values())
    linhas = [(1, nome, "0,8", "0,7") for nome in nomes] + [(28, "Acre", "0,7", "0,7")]
    with pytest.raises(ValueError, match="duplicadas: AC"):
        extrair_idh_wikipedia(tabela_simples(linhas))
    linhas = [(1, nome, "1,8" if nome == "Bahia" else "0,8", "0,7") for nome in nomes]
    with pytest.raises(ValueError, match="BA="):
        extrair_idh_wikipedia(tabela_simples(linhas))


def test_extrair_idh_sem_tabela():
    with pytest.raises(ValueError, match="não encontrada"):
        extrair_idh_wikipedia("<p>sem tabelas</p>")


def test_extrair_municipios_inclui_brasilia_quando_ausente():
    html = '<table><tr><td><a title="Rio Branco">Rio Branco</a> (AC)</td></tr></table>'
    registros = extrair_municipios_wikipedia(html)
    df = [item for item in registros if item["uf"] == "DF"]
    assert len(df) == 1 and df[0]["municipio"] == "Brasília" and "ajuste documentado" in df[0]["observacao"]
    html_df = html.replace("</table>", '<tr><td><a title="Brasília">Brasília</a> (DF)</td></tr></table>')
    df = [item for item in extrair_municipios_wikipedia(html_df) if item["uf"] == "DF"]
    assert len(df) == 1 and "observacao" not in df[0]


# --- coleta ----------------------------------------------------------------

@pytest.fixture
def fonte(monkeypatch):
    """Robots permitido e uma fila de respostas para a API da Wikipédia."""
    respostas = []
    urls = []

    def get_json_api(url, timeout=30):
        urls.append(url)
        item = respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(data_access, "verificar_robots", lambda url: True)
    monkeypatch.setattr(data_access, "_get_json_api", get_json_api)
    return respostas, urls


def test_coletar_idh_etapas_revid_e_gravacao(fonte, tmp_path):
    respostas, urls = fonte
    respostas.append(RESPOSTA)
    destino = tmp_path / "idh.json"
    resultado = coletar_idh_wikipedia(path=destino, esperar=lambda s: pytest.fail("não deveria esperar"))
    assert [e["nome"] for e in resultado["etapas"]] == ["robots", "requisicao", "parse", "validacao", "gravacao"]
    assert all(e["status"] == "ok" and isinstance(e["ms"], int) for e in resultado["etapas"])
    assert resultado["total_ufs"] == 27 and resultado["revid"] == RESPOSTA["parse"]["revid"]
    assert resultado["ano_referencia"] == 2024 and "CC BY-SA 4.0" in resultado["atribuicao"]
    assert len(urls) == 1 and "maxlag=5" in urls[0] and "redirects=1" in urls[0] and "action=parse" in urls[0]
    salvo = carregar_idh_uf(destino)
    assert salvo["idh_por_uf"]["DF"] == 0.866 and salvo["licenca"] == "CC BY-SA 4.0" and salvo["revid"]
    assert "etapas" not in salvo


def test_coletar_idh_maxlag_espera_e_tenta_uma_vez(fonte, tmp_path):
    respostas, urls = fonte
    respostas.extend([_AguardarFonte(7, "maxlag"), RESPOSTA])
    esperas = []
    resultado = coletar_idh_wikipedia(path=tmp_path / "idh.json", esperar=esperas.append)
    assert esperas == [7] and len(urls) == 2
    assert "2 requisição" in resultado["etapas"][1]["detalhe"]


def test_coletar_idh_limite_persistente(fonte, tmp_path):
    respostas, urls = fonte
    respostas.extend([_AguardarFonte(5, "HTTP 429"), _AguardarFonte(9, "HTTP 429")])
    with pytest.raises(FonteLimitada) as erro:
        coletar_idh_wikipedia(path=tmp_path / "idh.json", esperar=lambda s: None)
    assert erro.value.retry_after == 9 and len(urls) == 2
    assert erro.value.etapas[-1]["status"] == "erro"
    assert not (tmp_path / "idh.json").exists()


def test_coletar_idh_robots_negado_interrompe(monkeypatch, tmp_path):
    monkeypatch.setattr(data_access, "verificar_robots", lambda url: False)
    monkeypatch.setattr(data_access, "_get_json_api", lambda *a, **k: pytest.fail("não deveria requisitar"))
    with pytest.raises(ColetaNaoPermitida) as erro:
        coletar_idh_wikipedia(path=tmp_path / "idh.json")
    assert [e["nome"] for e in erro.value.etapas] == ["robots"]


def test_coletar_idh_html_alterado_preserva_arquivo(fonte, tmp_path):
    respostas, _ = fonte
    respostas.append({"parse": {"title": "x", "revid": 1, "text": "<p>mudou</p>"}})
    destino = tmp_path / "idh.json"
    destino.write_text("anterior", encoding="utf-8")
    with pytest.raises(ValueError):
        coletar_idh_wikipedia(path=destino)
    assert destino.read_text(encoding="utf-8") == "anterior"


def test_coletar_idh_resposta_sem_parse(fonte, tmp_path):
    respostas, _ = fonte
    respostas.append({"batchcomplete": True})
    with pytest.raises(FonteIndisponivel):
        coletar_idh_wikipedia(path=tmp_path / "idh.json")


def test_verificar_robots_respeita_disallow(monkeypatch):
    monkeypatch.setattr(data_access, "_get_text", lambda url: "User-agent: *\nDisallow: /w/\n")
    assert data_access.verificar_robots("https://pt.wikipedia.org/wiki/Lista")
    assert not data_access.verificar_robots("https://pt.wikipedia.org/w/index.php?title=Lista")


def test_carregar_idh_ausente_e_invalido(tmp_path):
    with pytest.raises(FileNotFoundError):
        carregar_idh_uf(tmp_path / "x.json")
    (tmp_path / "x.json").write_text(json.dumps({"idh_por_uf": {"AC": 2}, "ano_referencia": 2024}), encoding="utf-8")
    with pytest.raises(ValueError):
        carregar_idh_uf(tmp_path / "x.json")


def test_idh_versionado_e_valido():
    payload = carregar_idh_uf()
    assert len(payload["idh_por_uf"]) == 27 and payload["licenca"] == "CC BY-SA 4.0" and payload["revid"]


def test_anexar_idh_nao_altera_score():
    registros = [{"Sigla": "MA", "Score_Prioridade": 70.0}, {"Sigla": "XX", "Score_Prioridade": 1.0}]
    com_idh = anexar_idh(registros, {"MA": 0.745})
    assert com_idh == [{"Sigla": "MA", "Score_Prioridade": 70.0, "IDH": 0.745}, {"Sigla": "XX", "Score_Prioridade": 1.0, "IDH": None}]
    assert "IDH" not in registros[0]


def test_ferramentas_do_agente_trazem_idh():
    base = [
        {"UF": s, "Sigla": s, "Regiao": REGIAO_POR_UF[s], "Ano": 2021, "Atendimento_Agua": 80.0, "Atendimento_Esgoto": 40.0 + i, "Pop_Sem_Saneamento_Milhoes": 1.0}
        for i, s in enumerate(("MA", "PI", "SP"))
    ]
    idh = {"ano_referencia": 2024, "idh_por_uf": {"MA": 0.745, "PI": 0.764}}
    assert agent_tools.indicadores_uf(base, "MA", idh=idh)["idh"] == 0.745
    ufs = agent_tools.comparar_ufs(base, ["MA", "SP"], idh=idh)["ufs"]
    assert [(u["idh"], u["idh_ano"]) for u in ufs] == [(0.745, 2024), (None, 2024)]
    assert agent_tools.indicadores_uf(base, "MA")["idh"] is None


# --- API -------------------------------------------------------------------

class Falso:
    modelo = "teste"
    revisao = "teste"

    def carregar(self): pass
    def fechar(self): pass


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(api, "ServicoResumoLocal", Falso)
    with TestClient(api.app) as client:
        yield client


RESULTADO = {
    "etapas": [{"nome": "robots", "status": "ok", "detalhe": "permitido", "ms": 1}],
    "total_ufs": 27, "revid": 1, "ano_referencia": 2024,
    "coletado_em": "2026-12-03T00:00:00+00:00", "atribuicao": "Wikipédia, CC BY-SA 4.0",
}


def test_post_coleta_200_e_intervalo_minimo(cliente, monkeypatch):
    chamadas = []
    monkeypatch.setattr(api, "coletar_idh_wikipedia", lambda: chamadas.append(1) or RESULTADO)
    r = cliente.post("/coleta/idh")
    assert r.status_code == 200 and r.json()["total_ufs"] == 27 and r.json()["etapas"][0]["nome"] == "robots"
    r = cliente.post("/coleta/idh")
    assert r.status_code == 429 and "intervalo mínimo" in r.json()["detail"] and int(r.headers["Retry-After"]) > 0
    assert len(chamadas) == 1


@pytest.mark.parametrize("erro,status", [
    (ValueError("Validação do IDH falhou"), 502),
    (FonteIndisponivel("fora do ar"), 502),
    (ColetaNaoPermitida("robots"), 502),
    (data_access.TempoColetaExcedido("prazo"), 504),
    (data_access.FalhaGravacao("disco"), 500),
])
def test_post_coleta_erros(cliente, monkeypatch, erro, status):
    def falhar():
        raise erro
    monkeypatch.setattr(api, "coletar_idh_wikipedia", falhar)
    assert cliente.post("/coleta/idh").status_code == status


def test_post_coleta_limite_da_fonte_repassa_retry_after(cliente, monkeypatch):
    def falhar():
        raise FonteLimitada("maxlag", 12.2)
    monkeypatch.setattr(api, "coletar_idh_wikipedia", falhar)
    r = cliente.post("/coleta/idh")
    assert r.status_code == 429 and r.headers["Retry-After"] == "13"


def test_post_coleta_409_com_lock_ocupado(cliente, monkeypatch):
    monkeypatch.setattr(api, "coletar_idh_wikipedia", lambda: pytest.fail("não deveria coletar"))
    api._coleta_lock.acquire()
    try:
        r = cliente.post("/coleta/idh")
    finally:
        api._coleta_lock.release()
    assert r.status_code == 409


def test_get_contexto_idh(cliente, monkeypatch):
    corpo = cliente.get("/contexto/idh").json()
    assert len(corpo["itens"]) == 27 and corpo["licenca"] == "CC BY-SA 4.0"
    df = next(i for i in corpo["itens"] if i["Sigla"] == "DF")
    assert df["UF"] == "Distrito Federal" and df["Regiao"] == "Centro-Oeste"

    def ausente():
        raise FileNotFoundError("x")
    monkeypatch.setattr(api, "carregar_idh_uf", ausente)
    r = cliente.get("/contexto/idh")
    assert r.status_code == 503 and "make idh" in r.json()["detail"]


def test_dados_mantem_contrato_sem_idh(cliente):
    registros = cliente.get("/dados?ano=2021").json()["registros"]
    assert registros and "IDH" not in registros[0]


# --- cliente e página ------------------------------------------------------

def test_api_client_coleta_e_consulta(monkeypatch):
    chamadas = []

    def requisicao(method, registros=None, filtros=None, caminho="/dados", timeout=15):
        chamadas.append((method, caminho, timeout))
        return RESULTADO if caminho == "/coleta/idh" else {"itens": [], "ano_referencia": 2024}

    monkeypatch.setattr(api_client, "_requisicao", requisicao)
    assert api_client.coletar_idh()["total_ufs"] == 27
    assert api_client.consultar_idh()["ano_referencia"] == 2024
    assert chamadas == [("POST", "/coleta/idh", 60), ("GET", "/contexto/idh", 15)]
    monkeypatch.setattr(api_client, "_requisicao", lambda *a, **k: {"itens": "x"})
    with pytest.raises(api_client.APIError):
        api_client.consultar_idh()
    with pytest.raises(api_client.APIError):
        api_client.coletar_idh()


IDH_RESPOSTA = {
    "fonte": "Wikipédia", "titulo": "Lista", "url_artigo": "https://pt.wikipedia.org/wiki/Lista",
    "licenca": "CC BY-SA 4.0", "atribuicao": "Wikipédia", "revid": 1, "ano_referencia": 2024,
    "coletado_em": "2026-12-03", "itens": [{"Sigla": "DF", "UF": "Distrito Federal", "Regiao": "Centro-Oeste", "IDH": 0.866}],
}


def test_pagina_coleta_mostra_etapas(monkeypatch):
    coletas = []
    monkeypatch.setattr(api_client, "coletar_idh", lambda: coletas.append(1) or RESULTADO)
    monkeypatch.setattr(api_client, "consultar_idh", lambda: IDH_RESPOSTA)
    app = AppTest.from_file("pages/coleta.py", default_timeout=15).run()
    assert not app.exception
    assert any("revisão 1" in m.value for m in app.markdown)
    next(b for b in app.button if b.label == "Coletar IDH agora").click().run()
    assert not app.exception and coletas == [1]
    assert any("✓" in m.value and "robots" in m.value for m in app.markdown)
    assert "concluída" in app.status[0].label and "27 UFs" in app.status[0].label
    assert app.session_state["coleta_em_andamento"] is False


def test_pagina_coleta_mostra_erro(monkeypatch):
    def falhar():
        raise api_client.APIError("API retornou HTTP 502: A página mudou", status=502)

    monkeypatch.setattr(api_client, "coletar_idh", falhar)
    monkeypatch.setattr(api_client, "consultar_idh", lambda: IDH_RESPOSTA)
    app = AppTest.from_file("pages/coleta.py", default_timeout=15).run()
    next(b for b in app.button if b.label == "Coletar IDH agora").click().run()
    assert not app.exception
    assert any("HTTP 502" in e.value for e in app.error)
    assert "Falha" in app.status[0].label
