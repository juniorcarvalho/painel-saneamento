import urllib.request
from urllib.error import URLError

import pytest
import streamlit as st

from src import api, api_client


def _sem_rede(*args, **kwargs):
    raise URLError("rede desativada nos testes")


@pytest.fixture(autouse=True)
def limpar_caches_streamlit():
    """Isola os testes: sem isto, um AppTest leria dados cacheados por outro teste."""
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    """Nenhum teste alcança a API local, a Wikipédia ou o IBGE sem um dublê explícito."""
    monkeypatch.setattr(api_client, "urlopen", _sem_rede)
    monkeypatch.setattr(urllib.request, "urlopen", _sem_rede)


@pytest.fixture(autouse=True)
def reiniciar_intervalo_coleta(monkeypatch):
    monkeypatch.setattr(api, "_ultima_coleta", None)
