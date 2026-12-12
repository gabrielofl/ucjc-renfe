FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir 'psycopg[binary]>=3.2,<4' 'chromadb>=1,<2' 'pypdf>=5,<7'
COPY services/ai/ /app/
COPY services/common/ /app/common/
COPY backend/rag.py /app/backend/rag.py
COPY backend/__init__.py /app/backend/__init__.py
COPY backend/knowledge/ /app/backend/knowledge/
EXPOSE 8080
CMD ["python","server.py"]
