"""Normalização e priorização determinística dos dados de saneamento."""

from __future__ import annotations

from math import isfinite
from typing import Any


REQUIRED_FIELDS = {
    "UF",
    "Sigla",
    "Regiao",
    "Atendimento_Agua",
    "Atendimento_Esgoto",
    "Pop_Sem_Saneamento_Milhoes",
}

URBAN_CSV_FIELDS = (
    "ano",
    "sigla_uf",
    "populacao_urbana_residente_agua",
    "populacao_urbana_atendida_agua",
    "populacao_urbana_residente_esgoto",
    "populacao_urbana_atendida_esgoto",
)

REGIAO_POR_UF = {
    **dict.fromkeys(("AC", "AP", "AM", "PA", "RO", "RR", "TO"), "Norte"),
    **dict.fromkeys(("AL", "BA", "CE", "MA", "PB", "PE", "PI", "RN", "SE"), "Nordeste"),
    **dict.fromkeys(("ES", "MG", "RJ", "SP"), "Sudeste"),
    **dict.fromkeys(("PR", "RS", "SC"), "Sul"),
    **dict.fromkeys(("DF", "GO", "MS", "MT"), "Centro-Oeste"),
}

# Código IBGE da UF, igual à propriedade ``codarea`` da malha do IBGE.
CODIGO_IBGE_POR_UF = {
    "RO": "11", "AC": "12", "AM": "13", "RR": "14", "PA": "15", "AP": "16", "TO": "17",
    "MA": "21", "PI": "22", "CE": "23", "RN": "24", "PB": "25", "PE": "26", "AL": "27",
    "SE": "28", "BA": "29", "MG": "31", "ES": "32", "RJ": "33", "SP": "35", "PR": "41",
    "SC": "42", "RS": "43", "MS": "50", "MT": "51", "GO": "52", "DF": "53",
}


def _to_float(value: Any) -> float:
    if isinstance(value, str):
        value = value.strip()
        if "," in value:
            value = value.replace(".", "").replace(",", ".")
    return float(value)


def _optional_float(value: Any) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return _to_float(value)
    except (TypeError, ValueError):
        return None


def consolidar_dados_urbanos(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agrega o CSV municipal em indicadores urbanos por UF e ano.

    Os percentuais são ponderados pela população residente informada pelo
    SNIS, e não calculados como média simples dos municípios.
    """

    grupos: dict[tuple[int, str], dict[str, float]] = {}
    for row in rows:
        if any(field not in row for field in URBAN_CSV_FIELDS):
            raise ValueError("CSV sem uma ou mais colunas urbanas obrigatórias.")
        try:
            ano = int(row["ano"])
        except (TypeError, ValueError):
            continue
        sigla = str(row["sigla_uf"]).strip().upper()
        if not sigla:
            continue
        key = (ano, sigla)
        grupo = grupos.setdefault(
            key,
            {
                "residente_agua": 0.0,
                "atendida_agua": 0.0,
                "residente_esgoto": 0.0,
                "atendida_esgoto": 0.0,
            },
        )
        for source, target in (
            ("populacao_urbana_residente_agua", "residente_agua"),
            ("populacao_urbana_atendida_agua", "atendida_agua"),
            ("populacao_urbana_residente_esgoto", "residente_esgoto"),
            ("populacao_urbana_atendida_esgoto", "atendida_esgoto"),
        ):
            value = _optional_float(row[source])
            if value is not None and value >= 0:
                grupo[target] += value

    registros = []
    for (ano, sigla), grupo in sorted(grupos.items()):
        if grupo["residente_agua"] <= 0 or grupo["residente_esgoto"] <= 0:
            continue
        agua = min(100.0, grupo["atendida_agua"] / grupo["residente_agua"] * 100)
        esgoto = min(100.0, grupo["atendida_esgoto"] / grupo["residente_esgoto"] * 100)
        atendida_completa = min(grupo["atendida_agua"], grupo["atendida_esgoto"])
        residente_completa = min(grupo["residente_agua"], grupo["residente_esgoto"])
        registros.append(
            {
                "Ano": ano,
                "UF": sigla,
                "Sigla": sigla,
                "Regiao": REGIAO_POR_UF.get(sigla, "Não informada"),
                "Atendimento_Agua": round(agua, 2),
                "Atendimento_Esgoto": round(esgoto, 2),
                "Pop_Sem_Saneamento_Milhoes": round(
                    max(residente_completa - atendida_completa, 0) / 1_000_000, 4
                ),
            }
        )
    return registros


def normalizar_registros(registros: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Converte valores numéricos e rejeita registros estruturalmente inválidos."""

    if not isinstance(registros, list):
        raise ValueError("Esperada uma lista de registros consolidados.")
    normalizados = []
    for registro in registros:
        if not isinstance(registro, dict):
            raise ValueError("Cada registro deve ser um objeto.")
        missing = REQUIRED_FIELDS - registro.keys()
        if missing:
            raise ValueError(f"Campos ausentes para {registro.get('UF', '?')}: {sorted(missing)}")

        item = dict(registro)
        for field in ("UF", "Sigla", "Regiao"):
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(f"Campo {field} deve ser um texto não vazio.")
            item[field] = item[field].strip()
        item["Sigla"] = item["Sigla"].upper()
        if item["Sigla"] not in REGIAO_POR_UF:
            raise ValueError("Sigla da UF inválida.")
        if item["Regiao"] != REGIAO_POR_UF[item["Sigla"]]:
            raise ValueError("Região incompatível com a sigla da UF.")
        if "Ano" in item:
            try:
                ano = _to_float(item["Ano"])
                if isinstance(item["Ano"], bool) or not isfinite(ano) or not ano.is_integer() or not 1 <= ano <= 9999:
                    raise ValueError
                item["Ano"] = int(ano)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Ano deve ser um inteiro entre 1 e 9999.") from exc
        for field in ("Atendimento_Agua", "Atendimento_Esgoto", "Pop_Sem_Saneamento_Milhoes"):
            try:
                if isinstance(item[field], bool):
                    raise ValueError
                item[field] = _to_float(item[field])
                if not isfinite(item[field]):
                    raise ValueError
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"Campo {field} deve ser um número finito.") from exc
        if not 0 <= item["Atendimento_Agua"] <= 100:
            raise ValueError(f"Atendimento de água inválido para {item['UF']}")
        if not 0 <= item["Atendimento_Esgoto"] <= 100:
            raise ValueError(f"Atendimento de esgoto inválido para {item['UF']}")
        if item["Pop_Sem_Saneamento_Milhoes"] < 0:
            raise ValueError(f"População inválida para {item['UF']}")
        normalizados.append(item)
    return normalizados


def calcular_prioridade(registros: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Calcula prioridade: 40% déficit de água e 60% déficit de esgoto.

    A população sem atendimento permanece disponível como impacto absoluto e
    desempate, evitando misturar escalas sem uma regra de negócio documentada.
    """

    resultado = []
    for registro in normalizar_registros(registros):
        deficit_agua = 100 - registro["Atendimento_Agua"]
        deficit_esgoto = 100 - registro["Atendimento_Esgoto"]
        item = dict(registro)
        item["Deficit_Agua"] = round(deficit_agua, 2)
        item["Deficit_Esgoto"] = round(deficit_esgoto, 2)
        item["Score_Prioridade"] = round(0.4 * deficit_agua + 0.6 * deficit_esgoto, 2)
        resultado.append(item)
    return sorted(
        resultado,
        key=lambda item: (
            -item["Score_Prioridade"],
            -item["Pop_Sem_Saneamento_Milhoes"],
            item["UF"],
        ),
    )


def contar_municipios_informantes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Conta, por ano e UF, os municípios distintos com denominadores urbanos válidos.

    Um município é informante quando ``populacao_urbana_residente_agua`` e
    ``populacao_urbana_residente_esgoto`` são números maiores que zero, com a
    mesma conversão usada em ``consolidar_dados_urbanos``.
    """

    grupos: dict[tuple[int, str], set[str]] = {}
    for row in rows:
        try:
            ano = int(row["ano"])
        except (KeyError, TypeError, ValueError):
            continue
        sigla = str(row.get("sigla_uf") or "").strip().upper()
        municipio = str(row.get("id_municipio") or "").strip()
        if not sigla or not municipio:
            continue
        agua = _optional_float(row.get("populacao_urbana_residente_agua"))
        esgoto = _optional_float(row.get("populacao_urbana_residente_esgoto"))
        if agua is None or esgoto is None or agua <= 0 or esgoto <= 0:
            continue
        grupos.setdefault((ano, sigla), set()).add(municipio)
    return [
        {"Ano": ano, "Sigla": sigla, "Municipios_Informantes": len(ids)}
        for (ano, sigla), ids in sorted(grupos.items())
    ]


def calcular_representatividade(
    informantes: list[dict[str, Any]], municipios_ibge: dict[str, int], ano: int
) -> list[dict[str, Any]]:
    """Compara informantes do SNIS no ano com o total de municípios do IBGE por UF.

    UFs ausentes no IBGE são omitidas; o percentual é limitado a 100.
    """

    resultado = []
    for item in informantes:
        if item["Ano"] != ano:
            continue
        sigla = item["Sigla"]
        total = municipios_ibge.get(sigla)
        if not total:
            continue
        percentual = min(100.0, item["Municipios_Informantes"] / total * 100)
        resultado.append(
            {
                "Sigla": sigla,
                "Regiao": REGIAO_POR_UF.get(sigla, "Não informada"),
                "Municipios_Informantes": item["Municipios_Informantes"],
                "Municipios_IBGE": total,
                "Representatividade": round(percentual, 1),
            }
        )
    return sorted(resultado, key=lambda item: item["Sigla"])


def anexar_idh(registros: list[dict[str, Any]], idh_por_uf: dict[str, float]) -> list[dict[str, Any]]:
    """Devolve cópias dos registros com ``IDH`` pela sigla (``None`` se ausente).

    O IDH é variável de contexto: o ``Score_Prioridade`` não é alterado.
    """

    return [{**item, "IDH": idh_por_uf.get(item.get("Sigla"))} for item in registros]
