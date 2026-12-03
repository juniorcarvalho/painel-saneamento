import json
import math

import plotly.graph_objects as go
import pytest
from PIL.Image import Image

from src import graficos
from src.data_access import carregar_dados_processados, carregar_idh_uf
from src.data_processing import CODIGO_IBGE_POR_UF, anexar_idh, calcular_prioridade
from src.ui_helpers import GEOJSON_UF_PATH


@pytest.fixture(scope="module")
def oficiais():
    return calcular_prioridade(carregar_dados_processados()["registros"])


@pytest.fixture(scope="module")
def do_ano(oficiais):
    ano = max(item["Ano"] for item in oficiais)
    return [item for item in oficiais if item["Ano"] == ano]


def test_mapa_score_usa_codarea(do_ano):
    geojson = json.loads(GEOJSON_UF_PATH.read_text(encoding="utf-8"))
    assert {f["properties"]["codarea"] for f in geojson["features"]} == set(CODIGO_IBGE_POR_UF.values())
    fig = graficos.mapa_score(anexar_idh(do_ano, carregar_idh_uf()["idh_por_uf"]), geojson)
    assert isinstance(fig, go.Figure)
    trace = fig.data[0]
    assert trace.type == "choropleth" and trace.featureidkey == "properties.codarea"
    assert len(trace.locations) == 27 and "21" in trace.locations
    assert "IDH" in trace.hovertemplate
    assert len(fig.data) == 1
    com_foco = graficos.mapa_score(do_ano, geojson, foco="MA")
    assert len(com_foco.data) == 2 and list(com_foco.data[1].locations) == ["21"]
    assert com_foco.data[1].showscale is False and com_foco.data[1].hoverinfo == "skip"


def test_sentido_horario_corrige_aneis_sem_alterar_original():
    def area(anel):
        return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(anel, anel[1:] + anel[:1])) / 2

    geojson = json.loads(GEOJSON_UF_PATH.read_text(encoding="utf-8"))
    corrigido = graficos.sentido_horario(geojson)
    for feature in corrigido["features"]:
        geometria = feature["geometry"]
        poligonos = [geometria["coordinates"]] if geometria["type"] == "Polygon" else geometria["coordinates"]
        assert all(area(p[0]) < 0 for p in poligonos)  # externo horário
        assert all(area(buraco) > 0 for p in poligonos for buraco in p[1:])
    # a malha original (RFC 7946, anti-horária) não é modificada
    assert area(geojson["features"][0]["geometry"]["coordinates"][0]) > 0
    # idempotente
    assert graficos.sentido_horario(corrigido) == corrigido
    quadrado = {"features": [{"geometry": {"type": "Polygon", "coordinates": [
        [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
        [[2, 2], [2, 4], [4, 4], [4, 2], [2, 2]],
    ]}}]}
    externo, buraco = graficos.sentido_horario(quadrado)["features"][0]["geometry"]["coordinates"]
    assert area(externo) < 0 and area(buraco) > 0


def test_boxplot_regiao(do_ano):
    fig = graficos.boxplot_regiao(do_ano, "Atendimento_Esgoto")
    assert [t.type for t in fig.data] == ["box"] * 5
    assert {t.name for t in fig.data} == set(graficos.ORDEM_REGIOES)
    assert all(t.boxpoints == "all" for t in fig.data)


def test_dispersao_agua_esgoto_tem_metas_e_customdata(do_ano):
    fig = graficos.dispersao_agua_esgoto(do_ano)
    assert all(t.type == "scatter" for t in fig.data)
    assert sum(len(t.customdata) for t in fig.data) == 27
    linhas = [s for s in fig.layout.shapes if s.type == "line"]
    assert {(s.x0, s.y0) for s in linhas} >= {(graficos.META_AGUA, 0), (0, graficos.META_ESGOTO)}


def test_regressao_linear_e_pearson_calculados_a_mao():
    inclinacao, intercepto, r = graficos.regressao_linear([1, 2, 3, 4], [2, 4, 5, 8])
    # x̄ = 2,5; ȳ = 4,75; Sxy = 9,5; Sxx = 5; Syy = 18,75
    assert inclinacao == pytest.approx(1.9)
    assert intercepto == pytest.approx(4.75 - 1.9 * 2.5)
    assert r == pytest.approx(9.5 / math.sqrt(5 * 18.75))
    assert graficos.regressao_linear([0, 1], [3, 3])[2] == 0.0
    with pytest.raises(ValueError):
        graficos.regressao_linear([1, 1], [1, 2])


def test_dispersao_idh_esgoto_tem_tendencia_e_r(do_ano):
    com_idh = anexar_idh(do_ano, carregar_idh_uf()["idh_por_uf"])
    fig = graficos.dispersao_idh_esgoto(com_idh)
    tendencia = [t for t in fig.data if t.name == "Tendência (MQO)"]
    assert len(tendencia) == 1 and tendencia[0].mode == "lines"
    xs = [i["IDH"] for i in com_idh]
    ys = [i["Atendimento_Esgoto"] for i in com_idh]
    _, _, r = graficos.regressao_linear(xs, ys)
    assert f"r de Pearson = {r:.2f}" in fig.layout.title.text and "n = 27" in fig.layout.title.text


def test_dispersao_idh_sem_idh_nao_traca_reta(do_ano):
    fig = graficos.dispersao_idh_esgoto(anexar_idh(do_ano, {}))
    assert not any(t.name == "Tendência (MQO)" for t in fig.data)


def test_heatmap_uf_ano_ordena_por_regiao_e_deixa_ausencias_vazias(oficiais):
    parcial = [i for i in oficiais if not (i["Sigla"] == "AC" and i["Ano"] == 2010)]
    fig = graficos.heatmap_uf_ano(parcial, "Atendimento_Agua")
    trace = fig.data[0]
    assert trace.type == "heatmap"
    linhas = list(trace.y)
    assert linhas[0] == "AC" and linhas.index("PR") < linhas.index("DF")
    coluna = list(trace.x).index("2010")
    assert math.isnan(trace.z[0][coluna])


def test_serie_uf(oficiais):
    fig = graficos.serie_uf(oficiais, "MA")
    assert [t.name for t in fig.data] == ["Água (%)", "Esgoto (%)"]
    assert list(fig.data[0].x) == sorted(fig.data[0].x)
    assert len(fig.layout.shapes) == 2


def test_frequencias_palavras_remove_stopwords_curtos_e_numeros():
    freq = graficos.frequencias_palavras(["O esgoto e a água em 2021: esgoto tratado, R$ 10 no rio"])
    assert freq == {"esgoto": 2, "água": 1, "tratado": 1, "rio": 1}
    assert graficos.frequencias_palavras(["São Paulo"], graficos.STOPWORDS_PT - {"são"}) == {"são": 1, "paulo": 1}


def test_nuvem_palavras_devolve_imagem():
    imagem = graficos.nuvem_palavras({"saneamento": 5, "esgoto": 3, "água": 2})
    assert isinstance(imagem, Image) and imagem.size == (800, 400)
