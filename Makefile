PYTHON ?= python3
NPM ?= npm
TS_DIR := typescript

.PHONY: dev test test-py test-ts conformance lint build

dev:
	$(PYTHON) -m pip install -e ".[dev]"
	$(NPM) --prefix $(TS_DIR) install

test: test-py test-ts conformance

test-py:
	$(PYTHON) -m pytest

test-ts:
	$(NPM) --prefix $(TS_DIR) test

conformance:
	@if [ -f $(TS_DIR)/test/conformance/py_side.py ] && [ -f $(TS_DIR)/test/conformance/ts_side.ts ]; then \
		$(PYTHON) $(TS_DIR)/test/conformance/py_side.py > /tmp/tigermem-conformance-py.json && \
		$(NPM) --prefix $(TS_DIR) exec tsx test/conformance/ts_side.ts > /tmp/tigermem-conformance-ts.json && \
		diff -u /tmp/tigermem-conformance-py.json /tmp/tigermem-conformance-ts.json; \
		rm -f /tmp/tigermem-conformance-py.json /tmp/tigermem-conformance-ts.json; \
	else \
		echo "Conformance harness not yet present; skipping."; \
	fi

lint:
	$(PYTHON) -m ruff check src tests
	$(PYTHON) -m ruff format --check src tests
	$(PYTHON) -m pyright
	$(NPM) --prefix $(TS_DIR) run lint
	$(NPM) --prefix $(TS_DIR) run typecheck

build:
	$(PYTHON) -m build
	$(NPM) --prefix $(TS_DIR) run build
