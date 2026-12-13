# Centro de control ferroviario: demo académica

## Preámbulo
Primero que todo, mis condolencias a las familias de las victimas mortales de las tragedias de trenes en España y recuperación y reparación a todos y todas los que siguen recuperándose tras estos traumáticos eventos. Este proyecto va de aportar ideas para conectar la potencia que tiene como herramienta la IA a la monitorización y prevención de ni una otra tragedia mas de trenes en España.

Soy consciente que existen muchas preguntas por responder sobre este tema y que la IA no debe ser la primera ni es la única respuesta. La pregunta que buscamos responder es: cómo podemos aportar propuestas para que la IA sirva a los técnicos para securizar los trenes de España y el flujo del transporte ferroviario?

Este proyecto está enfocado en aportar análisis de riesgos a los maquinistas de los trenes, a facilitar la monitorización activa de los operadores de los centro de control de trenes y a fortalecer las capacidades de los profesionales que operan día a día los medios de transporte de cientos de miles de españoles y españolas.

## Qué hace

Centro de control ferroviario académico para la red española de alta velocidad:

- **Mapa en vivo** de los trenes Renfe de alta velocidad (posición y retraso reales) y de Ouigo/Iryo (posición estimada por horario sobre la vía), con estaciones, líneas e incidencias.
- **Detección de alertas** con criterios documentados (`CR-RET-*` retrasos, `CR-INC-01` incidencias, `CR-PRX-01` proximidad, `CR-DAT-01` calidad del dato).
- **Asistente** en lenguaje natural con herramientas de solo lectura, RAG sobre manuales y normativa (con citas) y guardrails de entrada y salida. Cada respuesta incluye «Proceso y revisión»: pasos, guardrails, herramientas llamadas, tokens y latencia.
- **Decisión humana sobre cada alerta**: enviar al centro de mando, al operador o marcar revisada, con una acción recomendada. El envío es **simulado** (queda registrado, no sale del sistema) y se consulta en la pestaña «Revisadas».
- **Monitorización** de los servicios (peticiones, latencias, errores, uso del modelo) y de los datos (frescura, éxito de las fuentes, puntualidad).

## Arranque rápido (Docker)

Requisitos: Docker con Docker Compose, `make` y `curl`.

```sh
make
```

Un solo comando: crea `.env` a partir de `.env.example` con una contraseña aleatoria para PostgreSQL (`.env` no se sube a git), construye la imagen desde el `Dockerfile`, arranca todo con Docker Compose y espera a que el gateway responda. Después abre http://localhost:8000.

**Primer arranque.** Se descargan los dos modelos de Ollama (`qwen2.5:3b` y `qwen3-embedding:0.6b`, unos 2,5 GB). La pantalla de carga muestra el progreso real de la descarga y el estado de cada servicio. La pantalla cubre todo el centro de control hasta que todo está listo (datos, mapa y asistente) y se cierra sola; si después deja de estarlo (por ejemplo, se cae el agente), vuelve a aparecer. Si algo falla (por ejemplo, se corta la descarga), lo dice y pide `make re`. Los manuales no se recalculan: su índice se carga desde la caché de embeddings incluida en `seed/embeddings` (sin ella, indexarlos en CPU tardaría cerca de una hora).

**Siguientes arranques.** Los modelos, la base de datos y el índice se reutilizan desde los volúmenes: todo está listo en unos segundos.

| Comando | Qué hace |
|---|---|
| `make` | Construye y arranca todo |
| `make re` | Reintenta tras un fallo: reutiliza las capas de la imagen ya construidas, los datos y lo ya descargado (la descarga sigue donde se quedó) |
| `make logs` | Sigue los logs de los servicios |
| `make status` | Contenedores y estado de arranque |
| `make down` | Para el sistema (conserva datos y modelos) |
| `make clean` | Para y borra datos, índice, modelos e imagen |

- Con GPU NVIDIA: descomenta el bloque `deploy` del servicio `ollama` en `docker-compose.yml`.
- El puerto se cambia con `make PORT=8080`. Los modelos se configuran en `.env`.

## Desarrollo local

Requisitos: Python 3.11+ y Docker (para PostgreSQL y Ollama).

```sh
make dev     # crea .venv, arranca PostgreSQL y Ollama en Docker y los servicios como procesos locales
make test    # pruebas
make lint    # ruff
```

`scripts/dev.py` (lo que ejecuta `make dev`) lanza el mismo trabajo de descarga de modelos que Docker Compose y luego los cuatro servicios, con logs por servicio. Opciones: `--reload` para la recarga automática y `--no-docker` para usar un PostgreSQL y un Ollama propios (los de `.env`). Sin Ollama la aplicación funciona igual: el asistente responde con reglas sobre los mismos datos y lo indica.

## Arquitectura

```
navegador ──► gateway :8000 ──► agent :8003 ──► Ollama (modelo de chat)
              (UI + API)   │                └──► rag :8002 ──► Chroma + Ollama (embeddings)
                           │
                           └──► PostgreSQL ◄── collector :8001 ◄── trenes.pro y Trenalia
                                    ▲
                     models (una vez) ──► Ollama: descarga los modelos e informa del progreso
```

| Servicio | Responsabilidad |
|---|---|
| `collector` | Lee las fuentes cada 30 s, limpia y normaliza los datos, sitúa Ouigo/Iryo sobre la vía y ejecuta los detectores de alertas. Sin conexión usa una simulación. |
| `rag` | Trocea los manuales (`seed/manuals`), los indexa en Chroma y sirve la búsqueda semántica y por criterio. |
| `agent` | Flujo del asistente (ver abajo). Transmite cada paso en vivo (NDJSON). |
| `gateway` | Única puerta del navegador: sirve la UI, las APIs de lectura, las decisiones sobre alertas, el estado de arranque y la monitorización agregada. |
| `models` | Trabajo de un solo uso: descarga los modelos de Ollama y escribe el progreso para la pantalla de carga. `rag` y `agent` esperan a que termine (así `make` no se bloquea durante la descarga). Si Ollama se detuvo a mitad, repara su estado de descarga para que `make re` continúe en vez de empezar de cero. |

Todos los servicios usan la misma imagen, construida desde el `Dockerfile`. Docker Compose elige el servicio con `command`.

### El agente y el uso del LLM

`services/agent/` se lee en este orden; cada fichero tiene una sola responsabilidad:

| Fichero | Qué hace |
|---|---|
| `pipeline.py` | El flujo completo en cinco pasos: guardrail de entrada → planificador → herramientas y RAG → modelo (hasta 3 rondas; puede pedir herramientas) → guardrails de salida. |
| `planner.py` | Decide qué herramientas llamar según la pregunta, con reglas (sin modelo). |
| `tools.py` | Las herramientas de **solo lectura** que puede usar el agente y su esquema para el modelo (`GET /api/tools` las lista). |
| `prompts.py` | El prompt de sistema, el contexto que recibe el modelo y la respuesta por reglas cuando no hay modelo. |
| `llm.py` | El único sitio que llama al modelo de chat (Ollama): streaming, tokens y métricas de uso. |
| `guardrails.py` | Reglas fijas antes y después del modelo. Entrada: pregunta vacía o demasiado larga, inyección de instrucciones, peticiones de actuar, temas ajenos. Salida: quita citas no recuperadas y trenes que no están en los datos, fija las cifras y los hechos de la alerta, y bloquea respuestas que dicen haber actuado o dan órdenes. |
| `citations.py` | Etiquetas de las fuentes citadas por el RAG. |
| `main.py` | API HTTP del servicio. |

Los embeddings se calculan en `services/rag/store.py`. El asistente no puede actuar: solo una persona, con los botones de cada alerta, registra una decisión (`services/common/actions.py`).

## Estructura

```
Makefile            make: construye y arranca todo
Dockerfile          una imagen para todos los servicios
docker-compose.yml  PostgreSQL, Ollama, el trabajo de modelos y los cuatro servicios
services/
  common/     configuración, base de datos, esquema SQL, métricas, decisiones sobre alertas
  collector/  fuentes de datos, detectores, grafo de vías para Ouigo/Iryo
  rag/        troceado e índice Chroma
  agent/      el asistente (ver «El agente y el uso del LLM»)
  models/     descarga de modelos con progreso
  analysis/   análisis de riesgo determinista (compartido con el notebook)
  gateway/    API pública, estado de arranque y UI
frontend/
  index.html
  js/         app.js (entrada), startup, map, alerts, chat + answer, monitor, api, dom
  css/        app, assistant, startup
  vendor/     Leaflet y quikchat (sin build)
  data/       límites de España (Natural Earth)
seed/         vías y estaciones (IGN), manuales, caché de embeddings, red offline
notebooks/    analisis_riesgos_ave.ipynb
scripts/      dev.py (make dev) y build_seed.py (regenera seed/ desde las fuentes oficiales)
tests/        pruebas unitarias y de integración
```

## Pruebas y CI

```sh
make test
make lint
```

Las pruebas unitarias no necesitan red, modelo ni base de datos: sustituyen la base de datos por una red en memoria y el modelo por uno de prueba. Las marcadas `integration` usan el PostgreSQL de `DATABASE_URL` (el de `make`, publicado en el puerto 5433) y se omiten si no está disponible. GitHub Actions (`.github/workflows/ci.yml`) se ejecuta en cada push y pull request con tres trabajos: lint, todas las pruebas (con un PostgreSQL de servicio) y la construcción de la imagen Docker.

## Operación

- `curl -X POST localhost:8001/run` (collector): fuerza un ciclo de lectura de las fuentes.
- `curl -X POST localhost:8002/reindex` (rag): reindexa tras editar `seed/manuals`; solo se calculan los fragmentos nuevos.
- Cada servicio expone `GET /health` y `GET /metrics`; el gateway los agrega en `GET /api/metrics` (panel Monitorización).

Con Docker estos puertos no se publican; ejecútalo dentro del contenedor, por ejemplo:

```sh
docker compose exec collector python -c "import httpx; print(httpx.post('http://localhost:8001/run', timeout=60).json())"
```

## Configuración

Todo se configura con variables de entorno; `.env.example` documenta las de desarrollo local (`make` lo copia a `.env`) y `docker-compose.yml` fija las de los contenedores. Ninguna credencial está en el código.

| Variable | Por defecto | Uso |
|---|---|---|
| `DATABASE_URL` | — (obligatoria) | Conexión a PostgreSQL |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama (`.env.example` apunta al de Docker, puerto 11435); vacío = sin modelo |
| `OLLAMA_CHAT_MODEL` / `OLLAMA_EMBED_MODEL` | `qwen2.5:3b` / `qwen3-embedding:0.6b` | Modelos |
| `OLLAMA_THREADS` | núcleos − 1 | Hilos de Ollama. Con un hilo por núcleo, cualquier otro programa que ocupe un núcleo (el navegador, una videollamada) frena la generación entre 10 y 30 veces: medido en 4 núcleos, 8,1 tokens/s libre; con un núcleo ocupado, 0,24 con 4 hilos y 8,2 con 3 |
| `DATA_MODE` | `auto` | `live`, `offline` o `auto` (en vivo, simulación si falla) |
| `POLL_SECONDS` | `30` | Frecuencia de lectura de las fuentes |
| `LOCAL_TZ` | `Europe/Madrid` | Zona horaria de los horarios |

## Notebook de análisis de riesgos

`notebooks/analisis_riesgos_ave.ipynb` ejecuta el mismo análisis que la herramienta `risk_analysis` del agente (`services/analysis/risk.py`) sobre los datos guardados: velocidades estimadas por GPS, parejas de trenes cercanas, incidencias cerca de trenes y retrasos. Necesita la base de datos en marcha (`DATABASE_URL`):

```sh
jupyter nbconvert --to notebook --execute notebooks/analisis_riesgos_ave.ipynb --output analisis_ejecutado.ipynb
```

## Datos, fuentes y atribución

- **Renfe** (posiciones, retrasos y recorridos de alta velocidad): datos públicos de Renfe servidos por [trenes.pro](https://trenes.pro/).
- **Ouigo e Iryo** (horarios) e **incidencias de Adif**: [Trenalia](https://trenalia.org/api). Estos operadores no publican posición ni retraso: su posición se estima por horario y no generan alertas.
- **Vías y estaciones**: IGR-RT del CNIG/IGN, CC BY 4.0 (`scripts/build_seed.py`). Límites: Natural Earth.
- **Manuales**: Reglamento de Circulación Ferroviaria (RD 664/2015), Ley 38/2015 del Sector Ferroviario, RD 929/2020 de seguridad operacional (BOE) y Recomendación 4/2019 de la AESF, además de las guías de criterios propias del proyecto (`seed/manuals/0*.md`).

## Límites

Prototipo académico. Los datos pueden llegar con retraso, estar incompletos o ser aproximados; las posiciones de Ouigo/Iryo son estimaciones. La proximidad, los retrasos y las velocidades estimadas son señales exploratorias, no evaluaciones certificadas de riesgo operacional. La aplicación no está conectada a sistemas de control ferroviario, no envía avisos reales y no debe usarse para gestionar circulación, conducción, frenado ni decisiones de seguridad.
