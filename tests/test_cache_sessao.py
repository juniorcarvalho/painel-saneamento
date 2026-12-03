import json

import streamlit as st
from streamlit.testing.v1 import AppTest

from src import api_client, ui_helpers
from src.data_access import carregar_dados_processados
from src.data_processing import calcular_prioridade

PAYLOAD = {"fontes": ["SNIS"], "registros": []}


def registros_oficiais():
    registros = calcular_prioridade(carregar_dados_processados()["registros"])
    for item in registros:
        item["Origem"] = "oficial"
    return registros


def voltar_a_pagina(app, arquivo, *chaves):
    """Simula sair e voltar à página: o Streamlit descarta o estado dos widgets
    e só as chaves comuns (chave-espelho) continuam na sessão."""
    nova = AppTest.from_file(arquivo, default_timeout=20)
    for chave in chaves:
        nova.session_state[chave] = app.session_state[chave]
    return nova.run()


def test_carregar_registros_usa_cache_e_invalidacao(monkeypatch):
    chamadas = []
    monkeypatch.setattr(api_client, "consultar_dados", lambda ano=None, regiao=None: chamadas.append((ano, regiao)) or PAYLOAD)
    ui_helpers.carregar_registros()
    ui_helpers.carregar_registros()
    assert chamadas == [(None, None)]
    ui_helpers.carregar_registros(2021, "Norte")
    assert chamadas == [(None, None), (2021, "Norte")]
    ui_helpers.invalidar_cache_dados()
    ui_helpers.carregar_registros()
    assert len(chamadas) == 3


def test_erro_da_api_nao_e_cacheado(monkeypatch):
    chamadas = []

    def falhar(ano=None, regiao=None):
        chamadas.append(1)
        raise api_client.APIError("fora do ar")

    monkeypatch.setattr(api_client, "consultar_dados", falhar)
    for _ in range(2):
        try:
            ui_helpers.carregar_registros()
        except api_client.APIError:
            pass
    assert len(chamadas) == 2


def test_idh_e_representatividade_em_cache(monkeypatch):
    idh, rep = [], []
    monkeypatch.setattr(api_client, "consultar_idh", lambda: idh.append(1) or {"itens": []})
    monkeypatch.setattr(api_client, "consultar_representatividade", lambda ano=None: rep.append(ano) or {"itens": []})
    for _ in range(2):
        ui_helpers.consultar_idh_cache()
        ui_helpers.consultar_representatividade_cache(2021)
    assert idh == [1] and rep == [2021]
    ui_helpers.invalidar_cache_dados()
    ui_helpers.consultar_idh_cache()
    assert idh == [1, 1]


def test_geojson_em_cache_de_recurso():
    assert ui_helpers.carregar_geojson_uf() is ui_helpers.carregar_geojson_uf()
    assert len(ui_helpers.carregar_geojson_uf()["features"]) == 27


class UploadFalso:
    file_id = "arquivo-1"

    def getvalue(self):
        return b"Ano,UF,Sigla,Regiao,Atendimento_Agua,Atendimento_Esgoto,Pop_Sem_Saneamento_Milhoes\n2021,Acre,AC,Norte,75,30,0.2\n"


def test_pagina_dados_envio_limpa_cache_e_preserva_previa(monkeypatch):
    consultas, leituras, envios = [], [], []
    monkeypatch.setattr(api_client, "consultar_dados", lambda ano=None, regiao=None: consultas.append(1) or PAYLOAD)
    monkeypatch.setattr(api_client, "enviar_dados", lambda registros: envios.append(registros) or {"fontes": [], "registros": registros})
    ler_original = ui_helpers.ler_upload
    monkeypatch.setattr(ui_helpers, "ler_upload", lambda arquivo: leituras.append(1) or ler_original(arquivo))
    # O AppTest não simula o file_uploader: um dublê devolve o arquivo.
    monkeypatch.setattr(st, "file_uploader", lambda *a, **k: UploadFalso())
    app = AppTest.from_file("pages/dados.py", default_timeout=15).run()
    assert not app.exception and len(consultas) == 1 and leituras == [1]
    assert app.session_state["upload_validado"]["id"] == "arquivo-1"
    app.run()
    assert leituras == [1] and len(consultas) == 1  # prévia e consulta vêm da sessão/cache
    next(b for b in app.button if b.label == "Enviar à API").click().run()
    assert not app.exception and len(envios) == 1
    assert len(consultas) == 2  # o envio invalidou o cache da consulta
    assert any("persistidos" in s.value for s in app.success)


def test_pagina_dados_filtros_persistem(monkeypatch):
    monkeypatch.setattr(api_client, "consultar_dados", lambda ano=None, regiao=None: PAYLOAD)
    app = AppTest.from_file("pages/dados.py", default_timeout=15).run()
    app.text_input(key="cons_ano").set_value("2020")
    app.selectbox(key="cons_regiao").select("Sul").run()
    assert app.session_state["filtros_consulta"] == {"ano": "2020", "regiao": "Sul"}
    volta = voltar_a_pagina(app, "pages/dados.py", "filtros_consulta")
    assert volta.text_input(key="cons_ano").value == "2020"
    assert volta.selectbox(key="cons_regiao").value == "Sul"


def test_exploracao_filtros_persistem(monkeypatch):
    registros = registros_oficiais()
    monkeypatch.setattr(api_client, "consultar_dados", lambda ano=None, regiao=None: {"fontes": ["SNIS"], "registros": registros})
    app = AppTest.from_file("pages/exploracao.py", default_timeout=20).run()
    assert not app.exception
    assert app.selectbox(key="exp_ano").value == 2021
    app.selectbox(key="exp_ano").select(2015).run()
    app.selectbox(key="exp_regiao").select("Nordeste").run()
    app.selectbox(key="exp_campo_heatmap").select("Score de prioridade").run()
    app.run()
    assert app.selectbox(key="exp_ano").value == 2015
    assert app.selectbox(key="exp_regiao").value == "Nordeste"
    volta = voltar_a_pagina(app, "pages/exploracao.py", "filtros_exploracao")
    assert not volta.exception
    assert volta.selectbox(key="exp_ano").value == 2015
    assert volta.selectbox(key="exp_regiao").value == "Nordeste"
    assert volta.selectbox(key="exp_campo_heatmap").value == "Score de prioridade"


def test_painel_mostra_graficos_e_aviso_sem_idh(monkeypatch):
    registros = registros_oficiais()
    monkeypatch.setattr(api_client, "consultar_dados", lambda ano=None, regiao=None: {"fontes": ["SNIS"], "registros": registros})

    def sem_idh():
        raise api_client.APIError("API retornou HTTP 503: IDH ainda não coletado.", status=503)

    monkeypatch.setattr(api_client, "consultar_idh", sem_idh)
    app = AppTest.from_file("app.py", default_timeout=20).run()
    assert not app.exception
    assert any("Coleta web" in i.value for i in app.info)
    assert app.selectbox(key="uf_foco_select").value == app.session_state["uf_foco"]
    app.selectbox(key="uf_foco_select").select("SP").run()
    assert app.session_state["uf_foco"] == "SP"
    # a caixa de seleção também move o contorno do mapa (segundo traço)
    mapa = json.loads(app.get("plotly_chart")[0].proto.spec)
    assert mapa["data"][0]["type"] == "choropleth" and mapa["data"][1]["locations"] == ["35"]
    volta = voltar_a_pagina(app, "app.py", "uf_foco")
    assert volta.selectbox(key="uf_foco_select").value == "SP"
