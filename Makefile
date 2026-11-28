.PHONY: install servers record build serve test lint format
install:  ## venv, and the browser the tests use
	uv sync
	uv run playwright install chromium-headless-shell
servers:  ## The published images, on loopback (needs record/.env: see record/compose.yaml)
	docker compose -f record/compose.yaml --env-file record/.env up -d
record:  ## Record the tape again from the running servers
	uv run python -m record
build:  ## Static site in out/
	uv run python -m scripts.build
serve: build  ## http://127.0.0.1:8201 with the headers it ships
	uv run python -c "from tests.serve import start; import threading; start(8201); print('http://127.0.0.1:8201'); threading.Event().wait()"
test: build
	uv run pytest -q
lint:
	uv run ruff check . && uv run ruff format --check .
format:
	uv run ruff format . && uv run ruff check --fix .
