.DEFAULT_GOAL := help

PYTHON ?= python3
VENV ?= .venv
ENV_PYTHON := $(VENV)/bin/python
DEPENDENCIES := $(VENV)/.requirements-installed
DEV_DEPENDENCIES := $(VENV)/.requirements-dev-installed
API_HOST ?= 127.0.0.1
API_PORT ?= 8000
WEB_HOST ?= 127.0.0.1
WEB_PORT ?= 8501
VPS_HOST ?= vps-saneamento
VPS_DIR ?= painel-saneamento
RSYNC_EXCLUDES := --exclude=.git/ --exclude=.venv/ --exclude=.env --exclude=.env.local \
	--exclude=models/ --exclude=data/raw/ --exclude=data/processed/ --exclude=__pycache__/ \
	--exclude=.pytest_cache/ --exclude=.claude/ --exclude=entrega-pdf/

.PHONY: help setup dev up api web prepare-data data scrape ibge idh

help:
	@echo "make dev    Prepara o ambiente e inicia API + Streamlit (Ctrl+C encerra ambos)"
	@echo "make setup  Cria o ambiente virtual e instala as dependências"
	@echo "make api    Prepara os dados e inicia somente a API com recarga automática"
	@echo "make web    Inicia somente o Streamlit; requer a API em execução"
	@echo "make data   Regenera o cache oficial a partir do CSV municipal local"
	@echo "make scrape Coleta a referência completa de municípios na Wikipédia"
	@echo "make ibge   Atualiza a contagem de municípios por UF (API IBGE Localidades)"
	@echo "make idh    Coleta o IDH-M por UF na Wikipédia (API action=parse + Beautiful Soup)"
	@echo "make download-model Baixa o modelo local do resumo (Qwen3-0.6B)"
	@echo "make test   Instala as dependências de teste e roda os testes (sem rede e sem chave)"
	@echo "make deploy-diff Mostra o que o deploy enviaria para a VPS (sem alterar nada)"
	@echo "make deploy Roda os testes, envia o código para a VPS e reinicia os serviços"
	@echo "Configuração: make dev API_PORT=8001 WEB_PORT=8502 | make deploy VPS_HOST=outro-host"

$(ENV_PYTHON):
	$(PYTHON) -m venv "$(VENV)"

$(DEPENDENCIES): requirements.txt $(ENV_PYTHON)
	"$(ENV_PYTHON)" -m pip install --no-cache-dir -r requirements.txt
	@touch "$(DEPENDENCIES)"

$(DEV_DEPENDENCIES): requirements-dev.txt $(DEPENDENCIES)
	"$(ENV_PYTHON)" -m pip install --no-cache-dir -r requirements-dev.txt
	@touch "$(DEV_DEPENDENCIES)"

setup: $(DEPENDENCIES)

prepare-data: setup
	@if [ ! -f data/processed/dados_saneamento.json ]; then \
		if [ ! -f data/br_mdr_snis_municipio_agua_esgoto.csv ]; then \
			echo "CSV municipal ausente. Salve-o em data/br_mdr_snis_municipio_agua_esgoto.csv (instruções no README)." >&2; \
			exit 1; \
		fi; \
		"$(ENV_PYTHON)" -c 'from src.data_access import processar_csv_local; print(processar_csv_local())'; \
	fi

dev: prepare-data
	@"$(ENV_PYTHON)" scripts/dev.py --api-host "$(API_HOST)" --api-port "$(API_PORT)" --web-host "$(WEB_HOST)" --web-port "$(WEB_PORT)"

up: dev

api: prepare-data
	"$(ENV_PYTHON)" -m uvicorn src.api:app --host "$(API_HOST)" --port "$(API_PORT)" --reload --reload-dir src

web: setup
	SANEAMENTO_API_URL="http://127.0.0.1:$(API_PORT)" "$(ENV_PYTHON)" -m streamlit run app.py --server.address "$(WEB_HOST)" --server.port "$(WEB_PORT)"

data: setup
	"$(ENV_PYTHON)" -c 'from src.data_access import processar_csv_local; print(processar_csv_local())'

scrape: setup
	SCRAPE_MUNICIPIOS=1 "$(ENV_PYTHON)" src/data_access.py

ibge: setup
	IBGE_MUNICIPIOS=1 "$(ENV_PYTHON)" src/data_access.py

idh: setup
	IDH_WIKIPEDIA=1 "$(ENV_PYTHON)" src/data_access.py

.PHONY: download-model test
download-model: setup
	"$(ENV_PYTHON)" scripts/baixar_modelo.py

test: $(DEV_DEPENDENCIES)
	"$(ENV_PYTHON)" -m pytest -q

.PHONY: deploy deploy-diff
deploy-diff:
	rsync -avzn --delete $(RSYNC_EXCLUDES) ./ "$(VPS_HOST):$(VPS_DIR)/"

deploy: test
	rsync -az --delete $(RSYNC_EXCLUDES) ./ "$(VPS_HOST):$(VPS_DIR)/"
	ssh "$(VPS_HOST)" 'set -e; cd "$(VPS_DIR)" && make setup && make data && make download-model \
		&& sudo cp deploy/saneamento-*.service /etc/systemd/system/ \
		&& sudo systemctl daemon-reload && sudo systemctl restart saneamento-api saneamento-web \
		&& sleep 3 && systemctl is-active saneamento-api saneamento-web'
