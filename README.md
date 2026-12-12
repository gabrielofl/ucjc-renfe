# Centro de control ferroviario · demo académica

## Preámbulo
Primero que todo, mis condolencias a las familias de las victimas mortales de las tragedias de trenes en España y recuperación y reparación a todos y todas los que siguen recuperándose tras estos traumáticos eventos. Este proyecto va de aportar ideas para conectar la potencia que tiene como herramienta la IA a la monitorización y prevención de ni una otra tragedia mas de trenes en España.

Soy consciente que existen muchas preguntas por responder sobre este tema y que la IA no debe ser la primera ni es la única respuesta. La pregunta que buscamos responder es: cómo podemos aportar propuestas para que la IA sirva a los técnicos para securizar los trenes de España y el flujo del transporte ferroviario?

Este proyecto está enfocado en aportar análisis de riesgos a los maquinistas de los trenes, a facilitar la monitorización activa de los operadores de los centro de control de trenes y a fortalecer las capacidades de los profesionales que operan día a día los medios de transporte de cientos de miles de españoles y españolas.

## Objetivo

El proyecto reúne fuentes públicas de circulación, avisos e infraestructura ferroviaria. Una captura inicial del backend las normaliza y registra su calidad y disponibilidad; la web presenta el último estado guardado y mantiene una línea base académica local. Incluye escenarios sintéticos para explorar posibles alertas con revisión humana.

Manuales operacion -> embeddings
Condicionales simuladas -> codigo como tools
base de datos general
knowledge base
servicio de ia
servicio de mapas front y back
pipeline de datos


## Uso local

Requisitos: Python 3.11 o posterior y Docker Desktop. Desde la raíz del proyecto:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
make preview
```

Abre http://127.0.0.1:5173. El lanzador inicia PostgreSQL con Docker Compose y ejecuta la API y el frontend con recarga automática. PostgreSQL publica el puerto 5433 por defecto; puedes elegir otro con `POSTGRES_HOST_PORT`. Para detener la aplicación, pulsa Ctrl+C. `make preview-stop` detiene el contenedor de la base de datos y conserva su volumen.

El mapa funciona sin un modelo de lenguaje. Para activar el asistente local, instala e inicia [Ollama](https://ollama.com/download) y ejecuta:

```sh
python3 -m backend.setup_models
```

La URL de Ollama y los modelos se pueden cambiar mediante variables de entorno; consulta [`.env.example`](.env.example). Los PDF de referencia opcionales se descargan con `python3 -m backend.download_knowledge`.

## Datos y límites

El mapa AVE utiliza posiciones y recorridos públicos de Renfe servidos por [trenes.pro](https://trenes.pro/). Los datos pueden llegar con retraso, estar incompletos o ser aproximados. El proyecto también usa límites de Natural Earth y datos ferroviarios IGR-RT del CNIG/IGN, con licencia CC BY 4.0. El backend descarga la red ferroviaria al iniciar y guarda una copia local para los cálculos de proximidad; no hace falta incluir ese archivo completo en Git. La vista de Madrid-Sevilla usa un extracto más pequeño. Las atribuciones se conservan en las vistas correspondientes y en el catálogo de fuentes.

Este es un prototipo académico. La proximidad, los retrasos y las velocidades estimadas son señales exploratorias, no evaluaciones certificadas de riesgo operacional. La aplicación no está conectada a sistemas de control ferroviario y no debe usarse para gestionar circulación, conducción, frenado ni decisiones de seguridad.

## Estructura del proyecto

- `backend/`: API local, adaptador de datos Renfe, acceso a la base de datos y asistente opcional.
- `frontend/`: mapa Leaflet e interfaz web con dependencias servidas localmente.
- `services/`: normalización, captura, análisis y servicios para contenedores.
- `notebooks/`: preparación y análisis offline.
- `k8s/`: manifiestos y generador de configuración Kubernetes.
