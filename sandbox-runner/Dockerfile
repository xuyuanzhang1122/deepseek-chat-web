FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl docker.io docker-cli \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir fastapi==0.115.12 "uvicorn[standard]==0.34.2" pydantic==2.11.3
WORKDIR /app
COPY app.py ./
EXPOSE 8090
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8090"]
