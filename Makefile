SHELL := /bin/bash
RUN := uv run python
NPM := npm --prefix web
API_PORT ?= 0
UI_PORT ?= 0
export API_PORT UI_PORT RIFT_ASSET_DIR

define prepare-assets
if [[ -n "$${RIFT_ASSET_DIR}" ]]; then \
	$(NPM) run assets:copy -- "$${RIFT_ASSET_DIR}" $(1); \
else \
	$(NPM) run assets:fetch -- $(1); \
fi
endef

# `all` is an ordered pipeline (fetch -> core -> db -> validate); keep it ordered under make -j.
.NOTPARALLEL:

.PHONY: fetch-grid fetch-leaguepedia fetch-gptilt fetch-oracles_elixir fetch-cdragon \
	core db etl samples docs validate test test-python test-go test-ui build build-api dev-api dev-ui all clean-grid

fetch-grid fetch-leaguepedia fetch-gptilt fetch-oracles_elixir fetch-cdragon:
	$(RUN) scripts/fetch_$(patsubst fetch-%,%,$@).py

core:
	$(RUN) scripts/build_core.py

db:
	$(RUN) scripts/build_duckdb.py

etl:
	$(RUN) -m c9data.etl.cli

samples:
	$(RUN) scripts/make_samples.py

docs:
	$(RUN) scripts/render_docs.py --render
	$(RUN) scripts/render_docs.py --check

validate:
	$(RUN) scripts/validate.py --all --write-manifest --require-content-guard

test: test-go test-ui test-python

test-python:
	uv run pytest -q

test-go:
	go test -count=1 ./...

test-ui:
	$(NPM) run typecheck
	$(NPM) test

build: build-api
	$(NPM) run build
	$(call prepare-assets,--dist)

build-api:
	go build -o bin/rift-console ./cmd/rift-console

dev-api: build-api
	exec ./bin/rift-console -port "$${API_PORT}" -dist=''

dev-ui:
	$(call prepare-assets)
	exec $(NPM) run dev -- --port "$${UI_PORT}"

all: fetch-grid fetch-leaguepedia fetch-gptilt fetch-oracles_elixir fetch-cdragon core db validate

clean-grid:
	$(RUN) scripts/clean_grid.py --yes
