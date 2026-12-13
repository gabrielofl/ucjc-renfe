# Centro de control ferroviario. Everything runs in Docker; only `make dev`, `test` and `lint` use Python locally.
#
#   make          build the image from the Dockerfile and start the whole stack -> http://localhost:8000
#   make re       retry after a failure: keeps what already worked (image layers, database, index, downloads)
#   make logs     follow the logs                make down    stop (keeps data and models)
#   make status   containers and startup state   make clean   stop and delete data, index, models and image
#   make test     tests (local .venv)            make lint    ruff
#   make dev      services as local processes (Postgres and Ollama in Docker)

COMPOSE ?= docker compose
IMAGE ?= rail-control:latest
BUILD_ARGS ?=
PORT ?= 8000
URL ?= http://localhost:$(PORT)
VENV ?= .venv
PY := $(VENV)/bin/python

.DEFAULT_GOAL := up
.PHONY: up re build start wait down logs status clean dev venv test lint

up: .env build start wait

# Same steps as `make`, and nothing is thrown away: Docker reuses the layers it already built, the
# volumes keep the database, the index and the models, and Ollama resumes an interrupted download.
re: up

# No credentials in git: .env (ignored by git) gets a random database password the first time.
.env:
	@pw=$$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n'); \
	sed "s/change-me/$$pw/g" .env.example > .env; \
	echo "Creado .env con una contraseña aleatoria para la base de datos."

build:
	docker build $(BUILD_ARGS) -t $(IMAGE) .

start:
	GATEWAY_PORT=$(PORT) $(COMPOSE) up -d

# The browser shows the rest: the loading screen follows the model download (first start only) and the
# indexing. A failure found here or later on that screen is fixed by running `make re`.
# Prints the URL once the gateway answers. An error left by the previous run (for example a cut download)
# clears as soon as that step starts again, so a failure is only reported if it is still there 10 s later.
wait:
	@printf "Esperando al gateway "; \
	for i in $$(seq 1 120); do \
	  if status=$$(curl -fs $(URL)/api/startup 2> /dev/null); then \
	    printf "\n\n  Listo: abre $(URL)\n"; \
	    printf "  La primera vez se descargan los modelos (~2.5 GB): la pantalla de carga muestra el progreso.\n"; \
	    for j in 1 2 3 4 5; do \
	      case "$$status" in *'"failed":[]'*) break;; esac; \
	      sleep 2; status=$$(curl -fs $(URL)/api/startup); \
	    done; \
	    case "$$status" in *'"failed":[]'*) ;; \
	      *) printf "\n  Atención: hay un paso con error (lo verás en la pantalla de carga).\n"; \
	         printf "  Ejecuta 'make re' para reintentar: lo que ya funcionó se conserva.\n";; esac; \
	    printf "\n"; exit 0; \
	  fi; \
	  printf "."; sleep 2; \
	done; \
	printf "\nEl gateway no responde. Revisa los logs (make logs) y reintenta con: make re\n"; exit 1

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail 50

status:
	@$(COMPOSE) ps -a
	@curl -fs $(URL)/api/startup | python3 -m json.tool 2>/dev/null || true

clean:
	$(COMPOSE) down -v --remove-orphans
	-docker image rm $(IMAGE)

$(PY):
	python3 -m venv $(VENV)
	$(PY) -m pip install -r requirements-dev.txt

venv: $(PY)

dev: .env $(PY)
	$(PY) scripts/dev.py

test: .env $(PY)
	$(PY) -m pytest

lint: $(PY)
	$(PY) -m ruff check .
