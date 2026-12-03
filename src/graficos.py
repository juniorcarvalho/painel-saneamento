"""Gráficos Plotly e nuvem de palavras do painel.

Funções puras: recebem registros (dicts da API) e devolvem figuras ou imagens,
para serem testadas sem o Streamlit.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Iterable

import plotly.express as px
import plotly.graph_objects as go
from PIL.Image import Image
from wordcloud import WordCloud

from src.data_processing import CODIGO_IBGE_POR_UF

META_AGUA, META_ESGOTO = 99.0, 90.0
ORDEM_REGIOES = ["Norte", "Nordeste", "Sudeste", "Sul", "Centro-Oeste"]
CORES_REGIAO = {
    "Norte": "#2a9d8f",
    "Nordeste": "#e76f51",
    "Sudeste": "#264653",
    "Sul": "#8ab17d",
    "Centro-Oeste": "#e9c46a",
}
ROTULOS = {
    "Atendimento_Agua": "Água (%)",
    "Atendimento_Esgoto": "Esgoto (%)",
    "Score_Prioridade": "Score de prioridade",
    "Pop_Sem_Saneamento_Milhoes": "Pop. sem saneamento (mi)",
    "IDH": "IDH-M",
    "Regiao": "Região",
    "Sigla": "UF",
    "Ano": "Ano",
}
STOPWORDS_PT = frozenset(
    """
    a ao aos as até com como da das de do dos e é em entre era essa esse esta este
    for foi há isso já mais mas na nas não no nos o os ou para pela pelas pelo pelos
    por que se sem ser seu sua são também tem um uma umas uns à às sobre ser foram
    está estão será pode podem muito cada qual quais quando onde ainda após anos ano
    """.split()
)


def _colunas(registros: list[dict[str, Any]], campos: Iterable[str]) -> dict[str, list[Any]]:
    return {campo: [item.get(campo) for item in registros] for campo in campos}


def _area_com_sinal(anel: list[list[float]]) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1, *_), (x2, y2, *_) in zip(anel, anel[1:] + anel[:1])) / 2


def _anel_no_sentido(anel: list[list[float]], horario: bool) -> list[list[float]]:
    return anel[::-1] if (_area_com_sinal(anel) < 0) != horario else list(anel)


def sentido_horario(geojson: dict[str, Any]) -> dict[str, Any]:
    """Cópia da malha com anéis externos no sentido horário e buracos no anti-horário.

    O Plotly desenha com o d3-geo, que lê um anel anti-horário (padrão RFC 7946,
    usado pelo IBGE) como "o globo inteiro menos o polígono": o mapa vira um
    retângulo preenchido com só uma UF visível.
    """

    def poligono(aneis):
        return [_anel_no_sentido(anel, horario=(i == 0)) for i, anel in enumerate(aneis)]

    features = []
    for feature in geojson.get("features", []):
        geometria = feature.get("geometry") or {}
        if geometria.get("type") == "Polygon":
            geometria = {**geometria, "coordinates": poligono(geometria["coordinates"])}
        elif geometria.get("type") == "MultiPolygon":
            geometria = {**geometria, "coordinates": [poligono(p) for p in geometria["coordinates"]]}
        features.append({**feature, "geometry": geometria})
    return {**geojson, "features": features}


def mapa_score(do_ano: list[dict[str, Any]], geojson: dict[str, Any], foco: str | None = None) -> go.Figure:
    """Coroplético do score de prioridade por UF (malha do IBGE, ``codarea``).

    ``foco`` contorna a UF escolhida, num traço próprio que não entra na escala de cor.
    """

    linhas = [
        {**item, "codarea": CODIGO_IBGE_POR_UF[item["Sigla"]]}
        for item in do_ano
        if item.get("Sigla") in CODIGO_IBGE_POR_UF
    ]
    hover = ["Atendimento_Agua", "Atendimento_Esgoto", "Pop_Sem_Saneamento_Milhoes"]
    if any(item.get("IDH") is not None for item in linhas):
        hover.append("IDH")
    dados = _colunas(linhas, ["codarea", "Sigla", "UF", "Score_Prioridade", *hover])
    malha = sentido_horario(geojson)
    fig = px.choropleth(
        dados,
        geojson=malha,
        locations="codarea",
        featureidkey="properties.codarea",
        color="Score_Prioridade",
        color_continuous_scale="YlOrRd",
        hover_name="UF",
        hover_data={"codarea": False, "Sigla": True, **{campo: ":.2f" for campo in hover}},
        custom_data=["Sigla"],
        labels=ROTULOS,
    )
    if foco in CODIGO_IBGE_POR_UF:
        fig.add_trace(
            go.Choropleth(
                geojson=malha,
                featureidkey="properties.codarea",
                locations=[CODIGO_IBGE_POR_UF[foco]],
                z=[0],
                colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
                showscale=False,
                marker={"line": {"color": "#1d3557", "width": 3}},
                hoverinfo="skip",
                name=f"UF em foco: {foco}",
            )
        )
    fig.update_geos(fitbounds="locations", visible=False)
    fig.update_layout(margin={"l": 0, "r": 0, "t": 10, "b": 0}, height=480, clickmode="event+select")
    return fig


def boxplot_regiao(do_ano: list[dict[str, Any]], campo: str) -> go.Figure:
    """Distribuição do campo por região, com cada UF como ponto."""

    fig = px.box(
        _colunas(do_ano, ["Regiao", "Sigla", campo]),
        x="Regiao",
        y=campo,
        color="Regiao",
        points="all",
        hover_name="Sigla",
        category_orders={"Regiao": ORDEM_REGIOES},
        color_discrete_map=CORES_REGIAO,
        labels=ROTULOS,
    )
    fig.update_layout(showlegend=False, margin={"t": 30})
    return fig


def dispersao_agua_esgoto(do_ano: list[dict[str, Any]]) -> go.Figure:
    """Água × esgoto por UF, com tamanho pela população sem saneamento e as metas de 2033."""

    fig = px.scatter(
        _colunas(do_ano, ["Sigla", "Regiao", "Atendimento_Agua", "Atendimento_Esgoto", "Pop_Sem_Saneamento_Milhoes", "Score_Prioridade"]),
        x="Atendimento_Agua",
        y="Atendimento_Esgoto",
        color="Regiao",
        size="Pop_Sem_Saneamento_Milhoes",
        text="Sigla",
        custom_data=["Sigla"],
        hover_data={"Score_Prioridade": ":.2f"},
        category_orders={"Regiao": ORDEM_REGIOES},
        color_discrete_map=CORES_REGIAO,
        labels=ROTULOS,
    )
    fig.update_traces(textposition="top center")
    fig.add_vline(x=META_AGUA, line_dash="dash", line_color="gray", annotation_text=f"Meta água {META_AGUA:.0f}%")
    fig.add_hline(y=META_ESGOTO, line_dash="dash", line_color="gray", annotation_text=f"Meta esgoto {META_ESGOTO:.0f}%")
    fig.update_layout(margin={"t": 30})
    return fig


def regressao_linear(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    """Mínimos quadrados simples e r de Pearson: devolve (inclinação, intercepto, r)."""

    n = len(xs)
    if n != len(ys) or n < 2:
        raise ValueError("São necessários ao menos dois pares (x, y).")
    media_x, media_y = sum(xs) / n, sum(ys) / n
    sxx = sum((x - media_x) ** 2 for x in xs)
    syy = sum((y - media_y) ** 2 for y in ys)
    sxy = sum((x - media_x) * (y - media_y) for x, y in zip(xs, ys))
    if sxx == 0:
        raise ValueError("Os valores de x não variam.")
    inclinacao = sxy / sxx
    r = sxy / math.sqrt(sxx * syy) if syy else 0.0
    return inclinacao, media_y - inclinacao * media_x, r


def dispersao_idh_esgoto(do_ano_com_idh: list[dict[str, Any]]) -> go.Figure:
    """IDH-M × cobertura de esgoto, com reta OLS e r de Pearson calculados à mão."""

    validos = [item for item in do_ano_com_idh if item.get("IDH") is not None]
    fig = px.scatter(
        _colunas(validos, ["Sigla", "Regiao", "IDH", "Atendimento_Esgoto", "Score_Prioridade"]),
        x="IDH",
        y="Atendimento_Esgoto",
        color="Regiao",
        text="Sigla",
        custom_data=["Sigla"],
        hover_data={"Score_Prioridade": ":.2f"},
        category_orders={"Regiao": ORDEM_REGIOES},
        color_discrete_map=CORES_REGIAO,
        labels=ROTULOS,
    )
    fig.update_traces(textposition="top center")
    titulo = "IDH-M × cobertura de esgoto"
    if len(validos) >= 2:
        xs = [item["IDH"] for item in validos]
        ys = [item["Atendimento_Esgoto"] for item in validos]
        try:
            inclinacao, intercepto, r = regressao_linear(xs, ys)
        except ValueError:
            pass
        else:
            x0, x1 = min(xs), max(xs)
            fig.add_trace(
                go.Scatter(
                    x=[x0, x1],
                    y=[intercepto + inclinacao * x0, intercepto + inclinacao * x1],
                    mode="lines",
                    name="Tendência (MQO)",
                    line={"color": "black", "dash": "dot"},
                )
            )
            titulo += f" (r de Pearson = {r:.2f}; n = {len(validos)})"
    fig.update_layout(title=titulo, margin={"t": 50})
    return fig


def heatmap_uf_ano(oficiais: list[dict[str, Any]], campo: str) -> go.Figure:
    """UF (linhas, por região e sigla) × ano (colunas); ausências ficam vazias."""

    ordem_regiao = {regiao: i for i, regiao in enumerate(ORDEM_REGIOES)}
    siglas = sorted(
        {item["Sigla"]: item["Regiao"] for item in oficiais}.items(),
        key=lambda par: (ordem_regiao.get(par[1], len(ORDEM_REGIOES)), par[0]),
    )
    anos = sorted({item["Ano"] for item in oficiais})
    valores = {(item["Sigla"], item["Ano"]): item.get(campo) for item in oficiais}
    matriz = [
        [v if (v := valores.get((sigla, ano))) is not None else math.nan for ano in anos]
        for sigla, _ in siglas
    ]
    escala = "YlOrRd" if campo == "Score_Prioridade" else "Blues"
    fig = px.imshow(
        matriz,
        x=[str(ano) for ano in anos],
        y=[sigla for sigla, _ in siglas],
        color_continuous_scale=escala,
        aspect="auto",
        labels={"x": "Ano", "y": "UF", "color": ROTULOS.get(campo, campo)},
    )
    fig.update_layout(height=max(400, 22 * len(siglas)), margin={"t": 30})
    return fig


def serie_uf(oficiais: list[dict[str, Any]], sigla: str) -> go.Figure:
    """Água e esgoto da UF ao longo do tempo, com as metas de 2033."""

    serie = sorted((item for item in oficiais if item["Sigla"] == sigla), key=lambda item: item["Ano"])
    fig = go.Figure()
    for campo in ("Atendimento_Agua", "Atendimento_Esgoto"):
        fig.add_trace(
            go.Scatter(
                x=[item["Ano"] for item in serie],
                y=[item[campo] for item in serie],
                mode="lines+markers",
                name=ROTULOS[campo],
            )
        )
    fig.add_hline(y=META_AGUA, line_dash="dash", line_color="gray", annotation_text="Meta água 2033")
    fig.add_hline(y=META_ESGOTO, line_dash="dot", line_color="gray", annotation_text="Meta esgoto 2033")
    fig.update_layout(
        title=f"Evolução de {sigla}", xaxis_title="Ano", yaxis_title="Cobertura urbana (%)", margin={"t": 50}
    )
    return fig


def frequencias_palavras(textos: Iterable[str], stopwords: Iterable[str] = STOPWORDS_PT) -> dict[str, int]:
    """Conta palavras em minúsculas, sem stopwords, números e tokens de até 2 caracteres."""

    excluir = {palavra.casefold() for palavra in stopwords}
    contagem: Counter[str] = Counter()
    for texto in textos:
        for token in re.findall(r"\w+", str(texto or "").casefold()):
            if len(token) <= 2 or token in excluir or any(c.isdigit() for c in token) or "_" in token:
                continue
            contagem[token] += 1
    return dict(contagem.most_common())


def nuvem_palavras(frequencias: dict[str, int]) -> Image:
    """Nuvem de palavras a partir das frequências (sem colocações)."""

    nuvem = WordCloud(width=800, height=400, background_color="white", collocations=False)
    return nuvem.generate_from_frequencies(frequencias).to_image()
