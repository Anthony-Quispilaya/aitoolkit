.PHONY: bootstrap install dev test lint format clean

PYTHON ?= python3
VENV ?= .venv
VENV_PY := $(VENV)/bin/python

bootstrap:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PY) -m pip install --upgrade pip setuptools wheel

install: bootstrap
	$(VENV_PY) -m pip install -e .

dev: bootstrap
	$(VENV_PY) -m pip install -e ".[dev]"

test: dev
	$(VENV)/bin/pytest -q

lint: dev
	$(VENV)/bin/ruff check .

format: dev
	$(VENV)/bin/ruff format .

clean:
	rm -rf $(VENV) .pytest_cache .ruff_cache build dist *.egg-info
