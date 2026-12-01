# Contexto de build: la raíz del repo (D4).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# [async] trae aio-pika, que el chat no usa (no tiene colas): es la variante con el
# AsyncMongoClient, y separarla sería una variante más del helper para un solo servicio.
COPY libs/common /libs/common
RUN pip install "/libs/common[async]"

COPY services/chat/requirements.txt .
RUN pip install -r requirements.txt

COPY services/chat/app ./app

USER nobody
CMD ["python", "-m", "app.main"]
