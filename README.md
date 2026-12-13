# Centro de control ferroviario con IA agéntica

[![CI](https://github.com/gabrielofl/ucjc-renfe/actions/workflows/ci.yml/badge.svg)](https://github.com/gabrielofl/ucjc-renfe/actions/workflows/ci.yml)

Centro de control para la red española de alta velocidad. Reúne en una sola pantalla la posición y el retraso de los trenes, las incidencias de Adif, alertas automáticas con criterios documentados y un asistente con IA agéntica que responde en lenguaje natural, cita la normativa y nunca actúa por su cuenta.

Todo se ejecuta en local con un solo comando (`make`), sin GPU y sin claves de API.

## Preámbulo

Primero que todo, mis condolencias a las familias de las víctimas mortales de las tragedias de trenes en España y recuperación y reparación a todos y todas los que siguen recuperándose tras estos traumáticos eventos. Este proyecto va de aportar ideas para conectar la potencia que tiene como herramienta la IA a la monitorización y prevención de ni una otra tragedia más de trenes en España.

Soy consciente de que existen muchas preguntas por responder sobre este tema y que la IA no debe ser la primera ni es la única respuesta. La pregunta que buscamos responder es: ¿cómo podemos aportar propuestas para que la IA sirva a los técnicos para securizar los trenes de España y el flujo del transporte ferroviario?

Este proyecto está enfocado en aportar análisis de riesgos a los maquinistas de los trenes, a facilitar la monitorización activa de los operadores de los centros de control de trenes y a fortalecer las capacidades de los profesionales que operan día a día los medios de transporte de cientos de miles de españoles y españolas.

## Índice

- [Funcionalidades](#funcionalidades)
- [Arranque rápido](#arranque-rápido)
- [Uso](#uso)
- [Arquitectura](#arquitectura)
- [Datos](#datos)
- [Detección de alertas](#detección-de-alertas)
- [El agente](#el-agente)
- [RAG sobre la normativa](#rag-sobre-la-normativa)
- [Monitorización](#monitorización)
- [Configuración](#configuración)
- [Desarrollo local](#desarrollo-local)
- [Pruebas y CI](#pruebas-y-ci)
- [Operación y resolución de problemas](#operación-y-resolución-de-problemas)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Notebooks](#notebooks)
- [Fuentes, atribución y licencias](#fuentes-atribución-y-licencias)
- [Trabajo futuro: despliegue en AWS](#trabajo-futuro-despliegue-en-aws)
- [Límites y uso responsable](#límites-y-uso-responsable)

## Funcionalidades

| Área | Qué ofrece |
|---|---|
| **Mapa en vivo** | Trenes Renfe de alta velocidad con posición y retraso reales; Ouigo e Iryo con posición estimada por horario sobre la vía. Vías y estaciones oficiales del IGN, incidencias de Adif y recorrido de cada tren. |
| **Alertas** | Seis criterios documentados (`CR-RET-01/02/03` retrasos, `CR-INC-01` incidencias que afectan a varios trenes, `CR-PRX-01` proximidad, `CR-DAT-01` calidad del dato), evaluados cada 30 s. |
| **Decisión humana** | Cada alerta trae una acción recomendada y tres botones: enviar al centro de mando, enviar al operador o marcar revisada. El envío es **simulado**: queda registrado en la pestaña «Revisadas» y no sale del sistema. |
| **Asistente** | Preguntas en lenguaje natural sobre el estado de la red y sobre la normativa. Usa herramientas de solo lectura, RAG con citas («RCF 2.1.5.2, p. 62») y guardrails de entrada y salida. |
| **Transparencia** | Cada respuesta incluye «Proceso y revisión»: pasos, guardrails, herramientas llamadas con sus argumentos, tokens y latencia. |
| **Monitorización** | Peticiones, errores y latencias p50/p95 por servicio; uso del modelo; estado del índice RAG; frescura, éxito de las fuentes y puntualidad de la red. |
| **Arranque guiado** | Pantalla de carga con el estado de cada servicio y el progreso real de la descarga de modelos; mensajes de error en lenguaje claro. |

## Arranque rápido

**Requisitos:** Docker con Docker Compose, `make` y `curl`.

```sh
git clone https://github.com/gabrielofl/ucjc-renfe.git
cd ucjc-renfe
make
```

Después, abre http://localhost:8000.

`make` hace cuatro cosas:

1. Crea `.env` a partir de `.env.example` con una contraseña aleatoria para PostgreSQL (`.env` no se sube a git).
2. Construye la imagen `rail-control:latest` desde el `Dockerfile`.
3. Arranca todos los servicios con Docker Compose.
4. Espera a que el gateway responda y muestra la URL.

**Primer arranque.** Se descargan los modelos `qwen2.5:3b` y `qwen3-embedding:0.6b` (unos 2,5 GB). `make` termina en cuanto el gateway responde y la pantalla de carga muestra el progreso de la descarga. El centro de control se abre solo cuando todo está listo. El índice de los manuales se carga desde la caché incluida en `seed/embeddings`, así que no hay que recalcularlo (en CPU tardaría cerca de una hora).

**Siguientes arranques.** Modelos, base de datos e índice se reutilizan desde los volúmenes de Docker: listo en unos segundos.

| Comando | Qué hace |
|---|---|
| `make` | Construye y arranca todo |
| `make re` | Reintenta tras un fallo; conserva capas de la imagen, datos y descargas (la descarga sigue donde se quedó) |
| `make status` | Contenedores y estado de arranque |
| `make logs` | Sigue los logs de los servicios |
| `make down` | Para el sistema y conserva datos y modelos |
| `make clean` | Para y borra datos, índice, modelos e imagen |

Opciones:

- Otro puerto: `make PORT=8080`.
- GPU NVIDIA: descomenta el bloque `deploy` del servicio `ollama` en `docker-compose.yml`.
- Otros modelos: cambia `OLLAMA_CHAT_MODEL` y `OLLAMA_EMBED_MODEL` en `.env`.

## Uso

1. **Mapa.** Las flechas son trenes Renfe orientados según su rumbo y coloreados por retraso: azul verdoso en hora, naranja desde 15 min, rojo desde 30 min, gris sin dato. Los círculos discontinuos son trenes Ouigo e Iryo con posición estimada. Al pulsar un tren se ven su ruta, su próxima parada y su retraso.
2. **Alertas.** El panel lista las alertas abiertas por gravedad. «Explicar» pide al asistente qué pasa, por qué es una alerta y qué se recomienda. «Ver en mapa» centra el mapa en los trenes afectados. Los botones de decisión registran la acción.
3. **Asistente.** Escribe una pregunta o usa una de las sugeridas:
   - «¿Cómo está la red ahora?»
   - «¿Qué alertas debo priorizar?»
   - «¿Qué dice el RCF sobre la limitación temporal de velocidad?»
4. **Proceso y revisión.** Despliega el bloque bajo cada respuesta para ver cómo se obtuvo.
5. **Monitorización.** El botón de la cabecera abre las métricas del sistema.

El asistente rechaza las peticiones de actuar («detén el tren 03063») y las preguntas ajenas a la red ferroviaria, y explica por qué.

## Arquitectura

```
navegador ──► gateway :8000 ──► agent :8003 ──► Ollama (modelo de chat)
              (UI + API)   │         │      └──► rag :8002 ──► Chroma + Ollama (embeddings)
                           │         └─► PostgreSQL (herramientas de solo lectura)
                           │
                           └──► PostgreSQL ◄── collector :8001 ◄── Renfe y Trenalia
                                    ▲
                     models (una vez) ──► Ollama: descarga los modelos e informa del progreso
```

| Servicio | Responsabilidad |
|---|---|
| `collector` | Lee las fuentes cada 30 s, limpia y normaliza los datos con el código del notebook de limpieza, sitúa Ouigo e Iryo sobre la vía, ejecuta los detectores y sincroniza las alertas. Sin conexión usa una simulación. |
| `rag` | Trocea los manuales de `seed/manuals`, los indexa en Chroma de forma incremental y sirve la búsqueda semántica y por criterio. |
| `agent` | Flujo del asistente: guardrail de entrada, planificador, herramientas y RAG, modelo y guardrails de salida. Transmite cada paso en vivo (NDJSON). |
| `gateway` | Única puerta del navegador: sirve la interfaz, las APIs de lectura, las decisiones sobre alertas, el estado de arranque y la monitorización agregada. |
| `models` | Trabajo de un solo uso: descarga los modelos de Ollama, informa del progreso y repara descargas interrumpidas. `rag` y `agent` esperan a que termine. |
| `postgres` | Estado de la red, histórico de posiciones, alertas, decisiones, métricas de fuentes y del chat. |
| `ollama` | Servidor local de modelos (CPU por defecto). |

Todos los servicios Python usan la misma imagen; Docker Compose elige cuál ejecutar con `command`. Solo el gateway (8000) es necesario desde fuera. PostgreSQL (5433) y Ollama (11435) se publican para el desarrollo local, las pruebas y el notebook.

**Por qué esta separación.** Cada servicio tiene un ritmo distinto: el collector trabaja en bucle, el RAG carga un índice pesado y el agente atiende peticiones largas en streaming. Un fallo en uno no tumba a los demás: sin modelo, el mapa y las alertas siguen funcionando y el asistente responde con reglas.

## Datos

| Fuente | Qué aporta | Uso |
|---|---|---|
| [Renfe Data](https://data.renfe.com/), tiempo real (GTFS Realtime) | Posición, retraso y próxima parada de los trenes Renfe de alta velocidad | Mapa, alertas, agente |
| [Renfe Data](https://data.renfe.com/), horarios (GTFS) | Producto, paradas y horas de cada tren; se descarga una vez al día | Limpieza, recorrido, hora prevista |
| [Trenalia](https://trenalia.org/api) | Horarios de Ouigo e Iryo; incidencias de Adif y Renfe | Mapa (posición estimada), CR-INC-01, agente |
| IGR-RT del CNIG/IGN | 866 tramos de vía y 59 estaciones de alta velocidad | Mapa, colocación de trenes estimados, ubicación de incidencias |
| Natural Earth | Límites de España | Fondo del mapa |

**Limpieza** ([`notebooks/limpieza_datos.ipynb`](notebooks/limpieza_datos.ipynb)). Antes de guardar nada, en cada ciclo:

1. Números y fechas con formatos distintos se convierten a un solo tipo; las fechas, a UTC.
2. Se descartan las posiciones fuera de la España peninsular.
3. Los adelantos de más de 15 min se tratan como error del origen y el retraso queda sin dato.
4. Solo se guardan los productos de alta velocidad (`HS_PRODUCTS`: AVE, Avant, AVE TGV y AVLO), según el horario de Renfe.
5. Los nombres de estación se acortan y se unifican.
6. Cada tren se cruza con su viaje completo en el horario: origen, destino, recorrido y hora prevista de la próxima parada (hora del horario más el retraso). Renfe repite algunos trenes, uno por tramo: queda uno por número.
7. Las incidencias sin servicio asociado o de accesibilidad (ascensores) se descartan; las que no traen coordenadas se ubican por el nombre de la estación que citan; solo quedan las que nombran la alta velocidad o, si no son de Cercanías, están a menos de `INCIDENT_STATION_KM` de una de sus estaciones.

El notebook explica cada paso y contiene su código; el collector ejecuta ese mismo código (`services/collector/cleaning.py`). La agrupación de avisos repetidos se hace después, en los detectores.

**Ouigo e Iryo.** No publican posición ni retraso. Su posición se estima con el horario sobre el grafo de vías del IGN, se marca como estimada con su radio de precisión y no genera alertas.

**Modo de datos.** `DATA_MODE=auto` (por defecto) usa los datos en vivo y cae a una simulación determinista si fallan; `live` solo en vivo; `offline` solo simulación.

## Detección de alertas

Las alertas las genera código determinista en `services/collector/detectors.py`, no el modelo. Cada criterio está documentado en `seed/manuals/0*.md`, así que el asistente puede citarlo.

| Criterio | Detecta | Regla | Nivel |
|---|---|---|---|
| `CR-RET-01` | Retraso por encima del umbral | ≥ 15 min | Aviso; crítico desde 30 min |
| `CR-RET-02` | Retraso que se propaga | ≥ 3 muestras en 30 min, nunca decrecientes, que suben ≥ 5 min | Aviso |
| `CR-RET-03` | Retraso anómalo frente a la flota | ≥ 10 min y z ≥ 2,5 sobre la media actual (≥ 8 trenes) | Informativo |
| `CR-INC-01` | Incidencia que afecta a varios trenes | Gravedad ≥ 2 y ≥ 2 trenes a ≤ 10 km | Aviso; crítico con ≥ 4 trenes |
| `CR-PRX-01` | Posiciones anormalmente próximas | Dos trenes a ≤ 2 km fuera de una estación | Informativo (calidad del dato, no riesgo) |
| `CR-DAT-01` | Datos ausentes o degradados | Sin trenes en vivo, o una fuente con error | Aviso o informativo |

Las alertas se abren, actualizan y cierran solas en cada ciclo. Las decisiones humanas se guardan aparte (`alert_log`) y se conservan aunque la alerta se cierre.

## El agente

`services/agent/` se lee en este orden; cada fichero tiene una sola responsabilidad:

| Fichero | Qué hace |
|---|---|
| `pipeline.py` | El flujo en cinco pasos: guardrail de entrada → planificador → herramientas y RAG → modelo (hasta 3 rondas; puede pedir herramientas) → guardrails de salida. |
| `planner.py` | Elige las herramientas con reglas según la pregunta: transparente, probable y fiable con un modelo pequeño. |
| `tools.py` | Siete herramientas de **solo lectura** y su esquema para el modelo (`GET /api/tools`). |
| `prompts.py` | Prompt de sistema, contexto del modelo y respuesta por reglas cuando no hay modelo. |
| `llm.py` | Único punto de llamada al modelo de chat: streaming, tokens y métricas de uso. |
| `guardrails.py` | Reglas fijas antes y después del modelo. |
| `citations.py` | Etiquetas de las fuentes citadas. |
| `main.py` | API HTTP del servicio. |

**Herramientas:** `network_summary`, `delayed_trains`, `train_details`, `active_incidents`, `open_alerts`, `risk_analysis` y `search_manuals`.

**Guardrails de entrada:** pregunta vacía o de más de 500 caracteres, inyección de instrucciones, peticiones de actuar sobre la circulación o los datos, temas ajenos.

**Guardrails de salida:** quita citas no recuperadas y trenes que no están en los datos, fija las cifras y los hechos de la alerta, y bloquea respuestas que dicen haber actuado o dan órdenes.

**Modelo:** `qwen2.5:3b` con temperatura 0,1, contexto de 6144 tokens, máximo 450 tokens de respuesta e hilos = núcleos − 1.

El asistente no puede actuar: solo una persona, con los botones de cada alerta, registra una decisión (`services/common/actions.py`).

## RAG sobre la normativa

- **Corpus:** Reglamento de Circulación Ferroviaria (RD 664/2015), Ley 38/2015 del Sector Ferroviario, RD 929/2020 de seguridad operacional, Recomendación 4/2019 de la AESF y seis guías propias de criterios. En total 10 documentos y 2065 fragmentos.
- **Troceado por estructura:** un fragmento por sección en markdown, por artículo numerado en el RCF y por «Artículo», «Anexo» o «Disposición» en las leyes del BOE. Cada fragmento guarda fuente, sección, página y criterio.
- **Embeddings:** `qwen3-embedding:0.6b` con instrucción de consulta, en Chroma con distancia coseno.
- **Indexado incremental:** los identificadores son hashes del contenido; solo se calculan los fragmentos nuevos. Los vectores se guardan en `seed/embeddings`.
- **Recuperación:** primero la sección exacta del criterio, si lo hay; después búsqueda semántica reordenada por coincidencia con el título, como mucho un fragmento por sección.
- **Citas:** «RCF 2.1.5.2, p. 62», «Ley 38/2015 art. 22» con su página o «CR-RET-01». El guardrail de salida elimina cualquier cita no recuperada.

Tras editar `seed/manuals`, reindexa con `POST /reindex` en el servicio `rag` (ver [Operación](#operación-y-resolución-de-problemas)).

## Monitorización

Cada servicio expone `GET /health` y `GET /metrics`. El gateway lo agrega todo en `GET /api/metrics`, que alimenta el diálogo «Monitorización».

| Ámbito | Métricas |
|---|---|
| Servicios | Tiempo en marcha, peticiones, errores, latencia p50 y p95 global y por ruta |
| Asistente | Preguntas, rechazadas, respondidas por el modelo, latencia media |
| Modelo | Modelos en uso, tokens de entrada y salida |
| RAG | Estado del índice, documentos y fragmentos |
| Datos | Trenes, estimados, retraso medio y máximo, trenes con ≥ 15 min, puntualidad (< 5 min), incidencias, alertas, última actualización |
| Fuentes | Últimas 40 lecturas con éxito, registros y latencia; porcentaje de éxito |

## Configuración

Todo se configura con variables de entorno. `.env.example` documenta las de desarrollo local (`make` lo copia a `.env`) y `docker-compose.yml` fija las de los contenedores. Ninguna credencial está en el código ni en el historial de git.

| Variable | Por defecto | Uso |
|---|---|---|
| `DATABASE_URL` | — (obligatoria) | Conexión a PostgreSQL |
| `POSTGRES_PASSWORD` | aleatoria (la genera `make`) | Contraseña de PostgreSQL |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama (`.env.example` apunta al de Docker, puerto 11435); vacío = sin modelo |
| `OLLAMA_CHAT_MODEL` | `qwen2.5:3b` | Modelo de chat |
| `OLLAMA_EMBED_MODEL` | `qwen3-embedding:0.6b` | Modelo de embeddings |
| `OLLAMA_THREADS` | núcleos − 1 | Hilos de Ollama. Con un hilo por núcleo, cualquier programa que ocupe un núcleo frena la generación entre 10 y 30 veces: medido en 4 núcleos, 8,1 tokens/s libre; con un núcleo ocupado, 0,24 con 4 hilos y 8,2 con 3 |
| `LLM_TIMEOUT` | `180` | Tiempo máximo de una llamada al modelo (s) |
| `DATA_MODE` | `auto` | `live`, `offline` o `auto` |
| `POLL_SECONDS` | `30` | Frecuencia de lectura de las fuentes (s) |
| `LOCAL_TZ` | `Europe/Madrid` | Zona horaria de los horarios |
| `RENFE_GTFS_RT_URL` | `https://gtfsrt.renfe.com` | Tiempo real de Renfe (posiciones y retrasos) |
| `RENFE_GTFS_URL` | horarios de Renfe AV/LD | Horarios de Renfe (GTFS), descargados una vez al día |
| `HS_PRODUCTS` | `AVE,AVANT,AVLO,AVE TGV` | Productos Renfe que se muestran, tal como los nombra el horario (`ALVIA` para añadir Alvia) |
| `ESTIMATED_GROUPS` | `ouigo,iryo` | Operadores con posición estimada |
| `INCIDENT_STATION_KM` | `5` | Distancia máxima de una incidencia a una estación de alta velocidad (km) |

## Desarrollo local

**Requisitos:** Python 3.11 o superior y Docker (para PostgreSQL y Ollama).

```sh
make dev     # crea .venv, arranca PostgreSQL y Ollama en Docker y los servicios como procesos locales
make test    # pruebas
make lint    # ruff
```

`scripts/dev.py` (lo que ejecuta `make dev`) lanza el mismo trabajo de descarga de modelos que Docker Compose y luego los cuatro servicios, con logs por servicio. Opciones:

- `--reload`: recarga automática al editar el código.
- `--no-docker`: usa un PostgreSQL y un Ollama propios (los de `.env`).

Sin Ollama la aplicación funciona igual: el asistente responde con reglas sobre los mismos datos y lo indica.

## Pruebas y CI

```sh
make test
make lint
```

- **127 pruebas** en `tests/`: detectores, limpieza de datos (incluida la carga del notebook y los horarios de Renfe), grafo de vías, planificador, guardrails, flujo completo del agente, troceado del RAG, análisis de riesgo, descarga de modelos, decisiones y API del gateway.
- Las pruebas unitarias no necesitan red, modelo ni base de datos: usan una red en memoria y un modelo de prueba.
- Las marcadas `integration` usan el PostgreSQL de `DATABASE_URL` (el de `make`, en el puerto 5433) y se omiten si no está disponible.
- **GitHub Actions** (`.github/workflows/ci.yml`) se ejecuta en cada push y pull request con tres trabajos: `lint` (ruff), `test` (todas las pruebas con un PostgreSQL de servicio) e `image` (construcción de la imagen y validación de `docker-compose.yml`).

## Operación y resolución de problemas

Los puertos internos no se publican; los comandos se ejecutan dentro del contenedor:

```sh
docker compose exec collector python -c "import httpx; print(httpx.post('http://localhost:8001/run', timeout=60).json())"
```

```sh
docker compose exec rag python -c "import httpx; print(httpx.post('http://localhost:8002/reindex', timeout=600).json())"
```

| Síntoma | Qué hacer |
|---|---|
| La pantalla de carga dice que se cortó la descarga | `make re`: la descarga continúa donde se quedó |
| «Atención: hay un paso con error» al terminar `make` | Mira el paso en la pantalla de carga o con `make status`, y ejecuta `make re` |
| El puerto 8000 está ocupado | `make PORT=8080` |
| Ya tienes Ollama instalado en el puerto 11434 | No hay conflicto: el de Docker usa 11435 |
| El asistente responde «reglas (sin modelo)» | Ollama no está disponible o el modelo aún se descarga; revisa `make logs` |
| Las respuestas son muy lentas | Cierra programas que ocupen CPU o baja `OLLAMA_THREADS`; con GPU, activa el bloque `deploy` |
| El mapa dice «Simulación offline» | Las fuentes en vivo no responden; con `DATA_MODE=auto` se usa la simulación |
| Empezar de cero | `make clean` y después `make` |

## Estructura del repositorio

```
Makefile            make: construye y arranca todo
Dockerfile          una imagen para todos los servicios
docker-compose.yml  PostgreSQL, Ollama, el trabajo de modelos y los cuatro servicios
.github/workflows/  CI: lint, pruebas e imagen
services/
  common/     configuración, base de datos, esquema SQL, métricas, decisiones sobre alertas, geometría
  collector/  fuentes de datos, carga de la limpieza desde el notebook, detectores, grafo de vías para dibujar los recorridos y situar Ouigo e Iryo
  rag/        troceado, embeddings e índice Chroma
  agent/      el asistente (ver «El agente»)
  models/     descarga de modelos con progreso y reparación
  analysis/   análisis de riesgo determinista (compartido con el notebook)
  gateway/    API pública, estado de arranque y UI
frontend/
  index.html
  js/         app.js (entrada), startup, map, alerts, chat, answer, monitor, api, dom
  css/        app, assistant, startup
  vendor/     Leaflet y quikchat (sin paso de compilación)
  data/       límites de España (Natural Earth)
seed/         vías y estaciones (IGN), manuales, caché de embeddings, red offline
docs/         diagrama de la propuesta de despliegue en AWS (iconos oficiales de AWS)
notebooks/    limpieza_datos.ipynb (limpieza que ejecuta el collector), datos_ejemplo/ y analisis_riesgos_ave.ipynb
scripts/      dev.py (make dev) y build_seed.py (regenera seed/ desde las fuentes oficiales)
tests/        pruebas unitarias y de integración
```

## Notebooks

### Limpieza de datos

`notebooks/limpieza_datos.ipynb` contiene la limpieza de las fuentes en vivo, paso a paso: conversión de tipos y fechas, posiciones fuera de España, retrasos imposibles, nombres de estación, horarios de Renfe y selección de la alta velocidad, trenes y, por último, incidencias. Cada paso tiene una explicación y a continuación su código.

El collector no tiene una copia de este código: `services/collector/cleaning.py` lee el notebook al arrancar y ejecuta sus celdas de código. Las celdas marcadas con la etiqueta `demo` no se ejecutan en el programa; solo muestran cada paso sobre una muestra real guardada en `notebooks/datos_ejemplo/` (13/12/2026). No necesita base de datos ni red:

```sh
jupyter nbconvert --to notebook --execute --inplace notebooks/limpieza_datos.ipynb
```

### Análisis de riesgos

`notebooks/analisis_riesgos_ave.ipynb` ejecuta el mismo análisis que la herramienta `risk_analysis` del agente (`services/analysis/risk.py`) sobre los datos guardados. Incluye velocidades estimadas por GPS, parejas de trenes cercanas, incidencias cerca de trenes y retrasos. Necesita la base de datos en marcha (`DATABASE_URL`) y las dependencias de `requirements-dev.txt`:

```sh
jupyter nbconvert --to notebook --execute notebooks/analisis_riesgos_ave.ipynb --output analisis_ejecutado.ipynb
```

## Fuentes, atribución y licencias

- **Renfe** (posiciones, retrasos y horarios de alta velocidad): [Renfe Data](https://data.renfe.com/), datos abiertos de Renfe, CC BY 4.0.
- **Ouigo e Iryo** (horarios) e **incidencias de Adif**: [Trenalia](https://trenalia.org/api), CC BY 4.0. Estos operadores no publican posición ni retraso: su posición se estima por horario y no generan alertas.
- **Vías y estaciones:** IGR-RT del CNIG/IGN, CC BY 4.0 (`scripts/build_seed.py`).
- **Límites:** [Natural Earth](https://www.naturalearthdata.com/), dominio público.
- **Normativa:** Reglamento de Circulación Ferroviaria (RD 664/2015), Ley 38/2015 del Sector Ferroviario y RD 929/2020 de seguridad operacional ([BOE](https://www.boe.es/)), y Recomendación 4/2019 de la AESF.
- **Guías de criterios** (`seed/manuals/0*.md`): redactadas para este proyecto; no son normativa oficial.
- **Modelos:** Qwen, servidos con [Ollama](https://ollama.com/).
- **Interfaz:** [Leaflet](https://leafletjs.com/) y quikchat.
- **Diagrama de AWS:** [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/), sin modificar.

## Trabajo futuro: despliegue en AWS

Hoy todo se ejecuta en local. Un posible caso futuro es llevarlo a AWS con servicios gestionados y sin servidores propios, con Irlanda (`eu-west-1`) como región principal. No está implementado.

![Arquitectura propuesta en AWS](docs/arquitectura-aws.png)

| Hoy, en local | En AWS | Qué cambia |
|---|---|---|
| `agent` | **Amazon Bedrock AgentCore Runtime** | El mismo flujo (guardrails, planificador, herramientas, modelo) empaquetado como contenedor en Amazon ECR. AgentCore ejecuta cada sesión aislada y escala solo. |
| Herramientas del agente | **AgentCore Gateway** y AWS Lambda | Las siete herramientas de solo lectura se publican como herramientas MCP; cada una es una función Lambda con permisos de solo lectura. |
| `rag` y Chroma | **Amazon S3 Vectors** | Índice vectorial de los manuales sin clúster que mantener. Los manuales se guardan en Amazon S3. |
| Ollama (`qwen2.5:3b` y `qwen3-embedding:0.6b`) | **Amazon Bedrock** | Amazon Nova Pro (u otro modelo de Bedrock disponible en la región) para las respuestas y Titan Text Embeddings V2 para los embeddings. Desaparecen el servidor de modelos y el trabajo `models`. |
| Métricas propias (`/metrics`) | **Amazon CloudWatch**, observabilidad de IA generativa | Trazas de cada invocación del agente: llamadas al modelo, tokens, latencia, herramientas usadas y errores, junto con los logs de las Lambda. |
| `collector` | Amazon EventBridge Scheduler y AWS Lambda | Una ejecución por minuto en lugar del bucle de 30 s. Ejecuta la misma limpieza, la del notebook `notebooks/limpieza_datos.ipynb`. |
| PostgreSQL | Amazon Aurora PostgreSQL Serverless v2 | El mismo esquema SQL. Las Lambda acceden con la Data API, sin red privada propia. |
| `gateway` e interfaz | Amazon CloudFront, Amazon S3, Amazon API Gateway y AWS Lambda | La interfaz se sirve como estática desde S3; la API de lectura y las decisiones sobre alertas pasan a una Lambda. |

**Por qué Irlanda.** Es una región de la Unión Europea en la que están disponibles todos los servicios de la propuesta: AgentCore, S3 Vectors, Titan Text Embeddings V2 y los modelos de Bedrock. Los datos no salen de la UE.

**Qué habría que cambiar en el código:**

- `services/agent/llm.py`, único punto de llamada al modelo, pasaría de Ollama a la API Converse de Bedrock.
- `services/rag` consultaría S3 Vectors en lugar de Chroma. El índice se recalcularía con Titan Text Embeddings V2, porque los vectores de modelos distintos no son compatibles.
- El bucle del collector se convertiría en una función que hace un solo ciclo por invocación.
- El agente se empaquetaría con el punto de entrada de AgentCore Runtime y enviaría sus trazas con OpenTelemetry a CloudWatch.

La interfaz, los detectores, los guardrails y la limpieza de datos no cambian.

## Límites y uso responsable

Prototipo académico.

- Los datos pueden llegar con retraso, estar incompletos o ser aproximados. Las posiciones de Ouigo e Iryo son estimaciones.
- La proximidad, los retrasos y las velocidades estimadas son señales exploratorias, no evaluaciones certificadas de riesgo operacional.
- Las respuestas del asistente pueden contener errores; comprueba siempre las fuentes citadas.
- La aplicación no está conectada a sistemas de control ferroviario y no envía avisos reales.
- **No debe usarse** para gestionar la circulación, la conducción, el frenado ni decisiones de seguridad.
