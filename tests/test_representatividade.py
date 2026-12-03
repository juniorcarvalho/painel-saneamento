import json

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from src import api, api_client, data_access, ui_helpers
from src.data_access import (
    carregar_dados_processados,
    carregar_municipios_ibge,
    coletar_municipios_ibge,
    salvar_municipios_ibge,
)
from src.data_processing import (
    REGIAO_POR_UF,
    calcular_prioridade,
    calcular_representatividade,
    contar_municipios_informantes,
)


def linha(ano="2021", municipio="1", uf="AC", agua="100", esgoto="100"):
    return {
        "ano": ano,
        "id_municipio": municipio,
        "sigla_uf": uf,
        "populacao_urbana_residente_agua": agua,
        "populacao_urbana_residente_esgoto": esgoto,
    }


IBGE = {sigla: 10 for sigla in REGIAO_POR_UF}
INFORMANTES = [
    {"Ano": 2020, "Sigla": "AC", "Municipios_Informantes": 4},
    {"Ano": 2021, "Sigla": "AC", "Municipios_Informantes": 5},
    {"Ano": 2021, "Sigla": "SP", "Municipios_Informantes": 12},
]


def test_contar_municipios_informantes():
    rows = [
        linha(municipio="1"),
        linha(municipio="1"),  # id repetido conta uma vez
        linha(municipio="2", agua=""),  # denominador vazio
        linha(municipio="3", esgoto="0"),  # denominador zero
        linha(municipio="4", agua="abc"),  # denominador inválido
        linha(ano="x", municipio="5"),  # ano inválido
        linha(municipio="6", uf=" "),  # UF vazia
        linha(municipio="7", uf="sp"),
        linha(ano="2020", municipio="1"),
    ]
    assert contar_municipios_informantes(rows) == [
        {"Ano": 2020, "Sigla": "AC", "Municipios_Informantes": 1},
        {"Ano": 2021, "Sigla": "AC", "Municipios_Informantes": 1},
        {"Ano": 2021, "Sigla": "SP", "Municipios_Informantes": 1},
    ]


def test_calcular_representatividade_limita_e_omite_uf_ausente():
    itens = calcular_representatividade(INFORMANTES, {"AC": 20, "SP": 10}, 2021)
    assert itens == [
        {"Sigla": "AC", "Regiao": "Norte", "Municipios_Informantes": 5, "Municipios_IBGE": 20, "Representatividade": 25.0},
        {"Sigla": "SP", "Regiao": "Sudeste", "Municipios_Informantes": 12, "Municipios_IBGE": 10, "Representatividade": 100.0},
    ]
    assert calcular_representatividade(INFORMANTES, {"SP": 10}, 2020) == []


def test_coletar_municipios_ibge(monkeypatch):
    resposta = [{"UF-sigla": sigla} for sigla in REGIAO_POR_UF] + [{"UF-sigla": "SP"}]
    monkeypatch.setattr(data_access, "_get_json", lambda url: resposta)
    contagem = coletar_municipios_ibge()
    assert len(contagem) == 27 and contagem["SP"] == 2 and contagem["AC"] == 1

    monkeypatch.setattr(data_access, "_get_json", lambda url: resposta[1:])
    with pytest.raises(ValueError, match="sem as UFs"):
        coletar_municipios_ibge()


def test_salvar_e_carregar_municipios_ibge(tmp_path):
    path = salvar_municipios_ibge(IBGE, tmp_path / "ibge.json")
    payload = carregar_municipios_ibge(path)
    assert payload["fonte"] == "IBGE Localidades" and payload["municipios_por_uf"] == IBGE
    assert payload["coletado_em"]
    path.write_text(json.dumps({"municipios_por_uf": {"AC": 0}}), encoding="utf-8")
    with pytest.raises(ValueError):
        carregar_municipios_ibge(path)
    with pytest.raises(FileNotFoundError):
        carregar_municipios_ibge(tmp_path / "ausente.json")


class Falso:
    modelo = "teste"
    revisao = "teste"

    def carregar(self): pass
    def fechar(self): pass


def sem_arquivo():
    raise FileNotFoundError("ausente")


def corrompido():
    raise ValueError("inválido")


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(api, "ServicoResumoLocal", Falso)
    monkeypatch.setattr(api, "carregar_dados_processados", lambda: {"registros": [], "municipios_informantes": INFORMANTES})
    monkeypatch.setattr(api, "carregar_municipios_ibge", lambda: {"fonte": "IBGE Localidades", "coletado_em": "2026-12-03T00:00:00+00:00", "municipios_por_uf": IBGE})
    with TestClient(api.app) as client:
        yield client


def test_get_representatividade_200(cliente):
    r = cliente.get("/representatividade")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["ano"] == 2021 and corpo["fonte_ibge"] == "IBGE Localidades"
    assert [i["Sigla"] for i in corpo["itens"]] == ["AC", "SP"]
    assert corpo["itens"][0]["Representatividade"] == 50.0
    assert cliente.get("/representatividade?ano=2020").json()["itens"][0]["Municipios_Informantes"] == 4


def test_get_representatividade_404(cliente):
    assert cliente.get("/representatividade?ano=1999").status_code == 404


@pytest.mark.parametrize("alvo,carregador", [
    ("carregar_dados_processados", sem_arquivo),
    ("carregar_dados_processados", lambda: {"registros": []}),
    ("carregar_municipios_ibge", sem_arquivo),
])
def test_get_representatividade_503(cliente, monkeypatch, alvo, carregador):
    monkeypatch.setattr(api, alvo, carregador)
    r = cliente.get("/representatividade")
    assert r.status_code == 503 and "make ibge" in r.json()["detail"]


@pytest.mark.parametrize("alvo,carregador", [
    ("carregar_dados_processados", corrompido),
    ("carregar_municipios_ibge", corrompido),
    ("carregar_dados_processados", lambda: {"registros": [], "municipios_informantes": "x"}),
])
def test_get_representatividade_500(cliente, monkeypatch, alvo, carregador):
    monkeypatch.setattr(api, alvo, carregador)
    assert cliente.get("/representatividade").status_code == 500


def registros_oficiais():
    registros = calcular_prioridade(carregar_dados_processados()["registros"])
    for item in registros:
        item["Origem"] = "oficial"
    return registros


def test_painel_exibe_representatividade(monkeypatch):
    registros = registros_oficiais()
    monkeypatch.setattr(ui_helpers, "consultar_dados", lambda ano=None, regiao=None: {"fontes": ["SNIS"], "registros": registros})
    chamadas = []
    resposta = {
        "ano": 2021,
        "fonte_ibge": "IBGE Localidades",
        "coletado_em": "2026-12-03",
        "itens": [{"Sigla": "AC", "Regiao": "Norte", "Municipios_Informantes": 5, "Municipios_IBGE": 20, "Representatividade": 25.0}],
    }
    monkeypatch.setattr(api_client, "consultar_representatividade", lambda ano=None: chamadas.append(ano) or resposta)
    app = AppTest.from_file("app.py", default_timeout=20).run()
    assert not app.exception
    assert chamadas == [2021]
    assert any("5 de 20 (25.0%)" in m.value for m in app.metric)


def test_painel_sem_representatividade_nao_para(monkeypatch):
    registros = registros_oficiais()
    monkeypatch.setattr(ui_helpers, "consultar_dados", lambda ano=None, regiao=None: {"fontes": ["SNIS"], "registros": registros})

    def falhar(ano=None):
        raise api_client.APIError("API retornou HTTP 503: ausente", status=503)

    monkeypatch.setattr(api_client, "consultar_representatividade", falhar)
    app = AppTest.from_file("app.py", default_timeout=20).run()
    assert not app.exception
    assert any("make ibge" in i.value for i in app.info)
    assert any(b.label == "Gerar recomendações com IA" for b in app.button)
