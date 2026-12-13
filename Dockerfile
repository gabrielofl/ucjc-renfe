# One image for every Python service and the model download job; docker-compose.yml picks one with `command`.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/app/var
WORKDIR /app

# Dependencies first, so editing the code does not reinstall them. The cache mount keeps pip's
# downloads between builds without putting them in the image.
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt

COPY services ./services
COPY frontend ./frontend
COPY seed ./seed
COPY notebooks/limpieza_datos.ipynb ./notebooks/

RUN useradd --create-home --uid 1000 rail && mkdir -p /app/var && chown rail /app/var
USER rail

EXPOSE 8000
CMD ["uvicorn", "services.gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
