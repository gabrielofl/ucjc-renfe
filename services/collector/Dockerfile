FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir 'psycopg[binary]>=3.2,<4'
COPY services/collector/ /app/
COPY services/common/ /app/common/
CMD ["python","main.py"]
