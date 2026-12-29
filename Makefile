SRC_DIRS = src/quickapp src/scripts src/tests
MYPY_DIRS = src/quickapp src/scripts
FILES ?= $(SRC_DIRS)
POETRY ?= poetry
PYTHON ?= python3
WORKERS ?= 4

# Any non-empty CI value (even 'false' or '0') means that CI is enabled
CI ?=

-include .env
export

# AI DIAL SDK: pydantic v2 mode
export PYDANTIC_V2=True

.PHONY: init_venv install install_dev install_integration install_all clean \
	lint mypy format install_pre_commit_hooks run_chat run_error_injection_app test test_unit test_cov \
	test_component test_component_record test_component_summaries \
	dump_app_schema dump_internal_tools dump_config_support_openapi generate_dial_config generate_certs test_server_start test_server_stop \
	test_integration test_integration_no_server test_integration_all test_integration_models \
	test_e2e run_python \
	black black_check isort isort_check autoflake autoflake_check flake8

init_venv:
	$(if $(CI),,$(POETRY) env use $(PYTHON))

install: init_venv
	$(POETRY) install

install_dev: init_venv
	$(POETRY) install --with dev

install_integration: init_venv
	$(POETRY) install --with integration

install_all: init_venv
	$(POETRY) install --with dev,integration

clean:
	-$(POETRY) run python -m src.scripts.clean
	-$(POETRY) env remove --all

# --- Linting ---

lint: install_dev
	$(POETRY) check --lock
	$(POETRY) run flake8 $(SRC_DIRS)
	$(POETRY) run black $(SRC_DIRS) --check
	$(POETRY) run isort $(SRC_DIRS) --check-only --diff
	$(POETRY) run autoflake $(SRC_DIRS) --check
	$(POETRY) run mypy --show-error-codes $(MYPY_DIRS)
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_app_schema.py docs/generated-app-schema.json --check
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_internal_tools.py docs/generated-internal-tools.json --check
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_config_support_openapi.py docs/generated-config-support-openapi.json --check

mypy: install_dev
	$(POETRY) run mypy --show-error-codes $(MYPY_DIRS)

# --- Formatting ---

format: install_dev
	$(POETRY) run autoflake $(FILES)
	$(POETRY) run black $(FILES)
	$(POETRY) run isort $(FILES)
ifeq ($(FILES), $(SRC_DIRS))
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_app_schema.py docs/generated-app-schema.json
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_internal_tools.py docs/generated-internal-tools.json
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_config_support_openapi.py docs/generated-config-support-openapi.json
endif

# --- Individual tool targets (honor FILES variable) ---

black: install_dev
	$(POETRY) run black $(FILES)

black_check: install_dev
	$(POETRY) run black $(FILES) --check

isort: install_dev
	$(POETRY) run isort $(FILES)

isort_check: install_dev
	$(POETRY) run isort $(FILES) --check-only --diff

autoflake: install_dev
	$(POETRY) run autoflake $(FILES)

autoflake_check: install_dev
	$(POETRY) run autoflake $(FILES) --check

flake8: install_dev
	$(POETRY) run flake8 $(FILES)

# --- Running ---

install_pre_commit_hooks:
	pre-commit install

run_chat: install_dev
	$(POETRY) run python src/quickapp/app.py

# Error-injection sample model for testing QuickApps error handling end-to-end.
# Listens on :5002; Core reaches it via host.docker.internal (see docker-compose.yml).
# Override host/port with ERROR_INJECTION_APP_HOST / ERROR_INJECTION_APP_PORT.
run_error_injection_app: install_dev
	$(POETRY) run python src/tests/sample_apps/error_injection_app/error_injection_app.py

run_python: install_dev
	$(if $(SCRIPT),,$(error SCRIPT is required, e.g. make run_python SCRIPT=path/to/script.py))
	$(POETRY) run python $(SCRIPT)

# --- Testing ---

PYTEST_UNIT = $(POETRY) run pytest src/tests/unit_tests src/tests/component_tests -m "not integration and not e2e"

test: install_dev
	$(PYTEST_UNIT) --junitxml=reports/tests-unit.xml $(ARGS)

# Unit tests only (no component tests).
test_unit: install_dev
	$(POETRY) run pytest src/tests/unit_tests -m "not integration and not e2e" $(ARGS)

test_cov: install_dev
	$(PYTEST_UNIT) --cov=src/quickapp --cov-report=term-missing $(ARGS)

# --- Component tests (src/tests/component_tests) ---------------------------------------------
# Real app + recorded DIAL Core traffic (cassettes). Also part of `make test`.
# TEST selects tests by a pytest -k expression; empty runs them all.
COMPONENT_PYTEST = $(POETRY) run pytest src/tests/component_tests -k "$(TEST)"

# Replay from cassettes: no network, no secrets.
test_component: install_dev
	$(COMPONENT_PYTEST) $(ARGS)

# Re-record cassettes against the DIAL Core from .env (DIAL_URL / DIAL_API_KEY).
# Files are replaced only when the test passes.
test_component_record: install_dev
	RECORD=1 $(COMPONENT_PYTEST) $(ARGS)

# Regenerate the readable summary.md in each case folder (no network).
test_component_summaries: install_dev
	PYTHONPATH=src $(POETRY) run python -m tests.component_tests.harness.summary

dump_app_schema: install_dev
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_app_schema.py docs/generated-app-schema.json

dump_internal_tools: install_dev
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_internal_tools.py docs/generated-internal-tools.json

dump_config_support_openapi: install_dev
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run python src/scripts/dump_config_support_openapi.py docs/generated-config-support-openapi.json

generate_dial_config: install_dev
	$(POETRY) run python src/scripts/generate_dial_config.py --models \
	--template docker_compose_files/core/configuration/models-template.json \
	--config docker_compose_files/core/configuration/generated/models.json \
	--applications dial-rag

# TLS certificate for the local Keycloak used by the docker-compose stack.
generate_certs:
	./docker_compose_files/keycloak/generate-certs.sh

test_server_start: test_server_stop
	echo "Starting MCP + REST servers..."
	PYTHONPATH=src $(POETRY) run python src/tests/integration_tests/data_server_for_tests.py & echo $$! > .mcp_rest_server.pid
	sleep 1
	echo "Servers started with PID `cat .mcp_rest_server.pid`"

test_server_stop:
	@$(POETRY) run python src/tests/integration_tests/stop_data_server_for_tests.py stop || true

# Canonical integration-test matrix (one per provider family). Update when DIAL deployments change.
INTEGRATION_TEST_MODELS ?= \
	gemini-3.5-flash \
	gpt-5.5-2026-04-24 \
	anthropic.claude-opus-4-6-v1

# Filesystem-safe JUnit report suffix (Claude deployment IDs may contain ':').
MODEL_REPORT_SUFFIX = $(subst /,-,$(subst :,-,$(MODEL)))

INTEGRATION_PYTEST = ENABLE_PREVIEW_FEATURES=true $(POETRY) run pytest -n $(or ${WORKERS},logical) \
	src/tests/integration_tests --model=$(MODEL) \
	--junitxml=reports/tests-integration-$(MODEL_REPORT_SUFFIX).xml \
	-m "integration" $(ARGS)

test_integration_models:
	@printf '%s\n' $(INTEGRATION_TEST_MODELS)

test_integration: install_integration
	$(MAKE) test_server_start
	@status=0; \
	$(INTEGRATION_PYTEST) || status=$$?; \
	$(MAKE) test_server_stop; \
	exit $$status

test_integration_no_server:
	$(INTEGRATION_PYTEST)

test_integration_all: install_integration
	$(MAKE) test_server_start
	@failed=""; \
	for model in $(INTEGRATION_TEST_MODELS); do \
		echo "=== Integration tests: $$model ==="; \
		if ! $(MAKE) test_integration_no_server MODEL="$$model"; then \
			echo "=== FAILED: $$model ==="; \
			failed="$$failed $$model"; \
		fi; \
	done; \
	$(MAKE) test_server_stop; \
	if [ -n "$$failed" ]; then \
		echo "Integration tests failed for:$$failed"; \
		exit 1; \
	fi

test_e2e: install_integration
	ENABLE_PREVIEW_FEATURES=true $(POETRY) run pytest -n $(or ${WORKERS},logical) --no-cache --junitxml=reports/tests-e2e.xml -m "e2e" $(ARGS)
