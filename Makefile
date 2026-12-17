# Makefile for textFlow

.PHONY: help run run-orchestrator run-resource run-workers run-all build test lint format clean docker-build docker-push docker-logs setup-models models-list doctor models-sync models-verify docker-build-offline docker-build-models package package-skip-build deploy install-remote smoke-test bootstrap

# Variables
GO_VERSION?=1.22
PYTHON_VERSION?=3.11
COMPOSE_FILE := deploy/docker/docker-compose.yml
# único .env canónico (raíz del repo) — compose lo interpola vía --env-file
COMPOSE := docker compose --env-file .env

# Colors
RED=\033[0;31m
GREEN=\033[0;32m
YELLOW=\033[1;33m
NC=\033[0m

help: ## Show this help message
	@echo -e "\n${GREEN}textFlow - Available commands:${NC}\n"
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ { printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)
	@echo ""

# ==================================================================
# Development
# ==================================================================

run-orchestrator: ## Run orchestrator locally
	@echo -e "${YELLOW}Running orchestrator on port 8080...${NC}"
	cd cmd/orchestrator && go run main.go

run-resource: ## Run resource manager locally
	@echo -e "${YELLOW}Running resource manager on port 9090...${NC}"
	cd cmd/resource-manager && go run main.go

run-embeddings-worker: ## Run embeddings worker locally
	@echo -e "${YELLOW}Running embeddings worker...${NC}"
	cd cmd/embeddings-worker && python embeddings_worker.py

run-entities-worker: ## Run entities worker locally
	@echo -e "${YELLOW}Running entities worker...${NC}"
	cd cmd/entities-worker && python entities_worker.py

run-audio-worker: ## Run audio worker locally
	@echo -e "${YELLOW}Running audio worker...${NC}"
	cd cmd/audio-worker && python worker.py

run-image-worker: ## Run image worker locally
	@echo -e "${YELLOW}Running image worker...${NC}"
	cd cmd/image-worker && python worker.py

run-workers: ## Run all workers locally
	@echo -e "${YELLOW}Running all workers...${NC}"
	@$(MAKE) run-embeddings-worker &
	@$(MAKE) run-entities-worker &
	@$(MAKE) run-audio-worker &
	@$(MAKE) run-image-worker &

run-all: ## Run all services locally (requires docker-compose infrastructure)
	@echo -e "${YELLOW}Running all services...${NC}"
	@$(MAKE) run-orchestrator &
	@$(MAKE) run-resource &
	@$(MAKE) run-workers

# ==================================================================
# Docker
# ==================================================================

docker-build: ## Build all Docker images
	@echo -e "${YELLOW}Building all Docker images...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) build

docker-push: ## Push all Docker images to registry
	@echo -e "${YELLOW}Pushing all Docker images...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) push

docker-logs: ## Show logs from all services
	@echo -e "${YELLOW}Showing logs from all services...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) logs -f

docker-up: ## Start all services with docker-compose
	@echo -e "${YELLOW}Starting all services...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) up -d

docker-down: ## Stop all services
	@echo -e "${YELLOW}Stopping all services...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) down

# ==================================================================
# Testing
# ==================================================================

test: ## Run all Go tests
	@echo -e "${YELLOW}Running Go tests...${NC}"
	go test -v ./...

test-coverage: ## Run tests with coverage
	@echo -e "${YELLOW}Running tests with coverage...${NC}"
	go test -v -coverprofile=coverage.out ./...
	go tool cover -html=coverage.out -o coverage.html

test-python: ## Run all Python tests (per-dir pytest loop, see comment)
	@echo -e "${YELLOW}Running Python tests...${NC}"
	# Per-dir pytest loop. WHY NOT one invocation with many dirs: every tests dir
	# is named `tests` (some with __init__.py, some without), so a single pytest
	# run across them binds the first dir's `tests.conftest` and every later dir
	# fails at conftest load with pytest ImportPathMismatchError
	# ('tests.conftest', audio-worker/conftest bound for completion-worker/...).
	# One pytest process per dir = each dir gets its own conftest environment.
	# Deliberately NOT --import-mode=importlib (verified, harmful on pytest
	# 9.1): importlib mode collects parents as namespace packages, shadowing the
	# stdlib `cmd` module with this repo's cmd/ directory, so pytest's own
	# `import pdb` (class Pdb(bdb.Bdb, cmd.Cmd)) dies with INTERNALERROR on every
	# dir under cmd/, and the plain `from fixtures import build_pdf` sys.path
	# imports in extraction tests no longer resolve. Legacy mode keeps both
	# working. Host dep gaps (pydantic_settings, aio_pika, torch) surface as
	# visible per-dir failures; the loop REPORTS ALL dirs (tally) and exits
	# nonzero at the end if any dir failed (loud, complete, no masking).
	@red=0; \
	for d in cmd/*/tests pkg/*/tests deploy/docker/vision-ocr/tests deploy/docker/image-analyzer/tests deploy/docker/whisper/tests deploy/docker/qwen-asr/tests deploy/docker/nemotron/tests deploy/docker/pyannote/tests; do \
		echo -e "${YELLOW}--- $$d ---${NC}"; \
		pytest -v $$d || { red=1; red_dirs="$$red_dirs $$d"; }; \
	done; \
	if [ $$red -ne 0 ]; then \
		echo -e "${RED}FAILED dirs:$$red_dirs${NC}"; \
		exit 1; \
	fi

# ==================================================================
# Quality
# ==================================================================

lint: ## Run Go linter (requires golangci-lint)
	@echo -e "${YELLOW}Running Go linter...${NC}"
	golangci-lint run ./...

lint-fix: ## Fix linter issues
	@echo -e "${YELLOW}Fixing linter issues...${NC}"
	golangci-lint run ./... --fix

format: ## Format Go and Python code
	@echo -e "${YELLOW}Formatting Go code...${NC}"
	go fmt ./...
	@echo -e "${YELLOW}Formatting Python code...${NC}"
	black cmd/*/ --line-length 120
	isort cmd/*/ --profile black

# ==================================================================
# Build
# ==================================================================

build: ## Build all binaries
	@echo -e "${YELLOW}Building all binaries...${NC}"
	@mkdir -p bin
	go build -o bin/orchestrator ./cmd/orchestrator
	go build -o bin/resource-manager ./cmd/resource-manager
	cd tools/client && go build -o ../../bin/client .

build-orchestrator: ## Build orchestrator binary
	@echo -e "${YELLOW}Building orchestrator...${NC}"
	@mkdir -p bin
	go build -o bin/orchestrator ./cmd/orchestrator

build-resource-manager: ## Build resource-manager binary
	@echo -e "${YELLOW}Building resource-manager...${NC}"
	@mkdir -p bin
	go build -o bin/resource-manager ./cmd/resource-manager

build-client: ## Build tools/client binary
	@echo -e "${YELLOW}Building client...${NC}"
	@mkdir -p bin
	cd tools/client && go build -o ../../bin/client .

# ==================================================================
# Dependencies
# ==================================================================

deps: ## Install Go dependencies
	@echo -e "${YELLOW}Installing Go dependencies...${NC}"
	go mod download
	go mod tidy

deps-python: ## Install Python dependencies
	@echo -e "${YELLOW}Installing Python dependencies...${NC}"
	pip install -r cmd/embeddings-worker/requirements.txt
	pip install -r cmd/entities-worker/requirements.txt

# ==================================================================
# Clean
# ==================================================================

clean: ## Clean build artifacts
	@echo -e "${YELLOW}Cleaning build artifacts...${NC}"
	rm -f bin/*
	rm -f coverage.out coverage.html
	go clean -cache

# ==================================================================
# Docker Infrastructure
# ==================================================================

infra-up: ## Start infrastructure (RabbitMQ, Redis, Docling)
	@echo -e "${YELLOW}Starting infrastructure...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) up -d rabbitmq redis docling

infra-down: ## Stop infrastructure
	@echo -e "${YELLOW}Stopping infrastructure...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) down rabbitmq redis docling

# ==================================================================
# Air-Gapped Deployment
# ==================================================================

setup-models: ## Download staging models — choose interactively or MODELS="gliner whisper"
	@echo -e "${YELLOW}Model staging (interactive picker; MODELS to select; MODELS=all)${NC}"
	python3 deploy/docker/download_models.py $(if $(MODELS),--models "$(MODELS)")
	@echo -e "${GREEN}✅ staging models ready${NC}"

models-list: ## Show the staging model catalog (local vs endpoint-resolved)
	@python3 deploy/docker/download_models.py --list

doctor: ## Preflight: valida env, staging de modelos y backends (fail fast)
	@python3 deploy/scripts/doctor.py

# MODELS: staging a instalar en bootstrap (default = lo mínimo para E2E;
# añade whisper para audio con MODELS="gliner docling whisper")
MODELS ?= gliner docling

bootstrap: ## Clone→verde: doctor → staging modelos → sync → build → up → doctor completo → smoke
	@echo -e "$(YELLOW)═══ textflow bootstrap ═══$(NC)"
	@echo -e "$(YELLOW)── 1/7 doctor pre ($(SKIP_MODELS:+skip modelo)$(SKIP_BUILD:+skip build))$(NC)"
	python3 deploy/scripts/doctor.py --skip-network --skip-volume --skip-staging
ifneq ($(SKIP_MODELS),1)
	@echo -e "$(YELLOW)── 2/7 setup-models ($(MODELS)) + 3/7 models-sync$(NC)"
	$(MAKE) setup-models MODELS="$(MODELS)"
	$(MAKE) models-sync
else
	@echo "$(YELLOW)── 2-3/7 modelos saltados (SKIP_MODELS=1)$(NC)"
endif
ifneq ($(SKIP_BUILD),1)
	@echo -e "$(YELLOW)── 4/7 docker build (cacheado si ya existe)$(NC)"
	$(MAKE) docker-build
else
	@echo "$(YELLOW)── 4/7 build saltado (SKIP_BUILD=1)$(NC)"
endif
	@echo -e "$(YELLOW)── 5/7 docker up$(NC)"
	$(MAKE) docker-up
	@echo -e "$(YELLOW)── 6/7 esperando healthy (≤240s)…$(NC)"
	@n=0; while [ $$n -lt 48 ]; do \
	  bad=$$(docker compose --env-file .env -f $(COMPOSE_FILE) ps --format '{{.Name}} {{.Health}}' \
	    | grep -cv 'healthy\|^$$' || true); \
	  n=$$((n+1)); \
	  [ "$$bad" -le 3 ] && break; \
	  sleep 5; \
	done; \
	docker compose --env-file .env -f $(COMPOSE_FILE) ps --format '{{.Name}}\t{{.Status}}' | sort
	@echo -e "$(YELLOW)── 7/7 doctor completo + smoke$(NC)"
	python3 deploy/scripts/doctor.py
	@$(MAKE) smoke-test

smoke-test: ## E2E de humo: PDF mínimo → upload → asserts (client)
	@python3 deploy/scripts/smoke_test.py

models-sync: ## Copy staged models (MODELS_PATH) into the shared models-data volume
	@echo -e "${YELLOW}Syncing models into the shared volume...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) --profile models run --rm models-sync
	@echo -e "${GREEN}✅ models-data ready${NC}"

models-verify: ## Show the contents and sizes of the shared models-data volume
	$(COMPOSE) -f $(COMPOSE_FILE) --profile models run --rm models-sync sh -c 'du -sh /dst/*; echo; head -20 /dst/MANIFEST.txt 2>/dev/null || true'

docker-build-models: ## Build images using local models (100% offline after setup)
	@echo -e "${YELLOW}Building Docker images with local models...${NC}"
	$(COMPOSE) -f $(COMPOSE_FILE) build
	@echo -e "${GREEN}✅ All images built successfully!${NC}"

docker-build-offline: setup-models docker-build-models
	@echo -e "${GREEN}🎉 Build complete! You can now deploy without internet.${NC}"

# ==================================================================
# Air-Gapped Packaging & Deployment
# ==================================================================

package: ## Build images and create air-gapped deployment bundle in dist/
	@echo -e "${YELLOW}Packaging deployment bundle...${NC}"
	@bash deploy/package/package.sh

package-skip-build: ## Create deployment bundle without rebuilding images
	@echo -e "${YELLOW}Packaging deployment bundle (skip image build)...${NC}"
	@bash deploy/package/package.sh --skip-build

deploy: ## Transfer bundle to target via rsync (requires HOST=<ip>)
	@test -n "$(HOST)" || (echo "ERROR: HOST is required. Usage: make deploy HOST=10.0.0.5"; exit 1)
	@bash deploy/package/deploy.sh $(HOST)

install-remote: ## Run install.sh on target machine (requires HOST=<ip>)
	@test -n "$(HOST)" || (echo "ERROR: HOST is required. Usage: make install-remote HOST=10.0.0.5"; exit 1)
	@ssh $(HOST) "bash ~/textflow-deployment/install.sh"

# ==================================================================
# Documentation
# ==================================================================

docs: ## Generate documentation
	@echo -e "${YELLOW}Generating documentation...${NC}"
	go doc -all ./... > DOCS.md