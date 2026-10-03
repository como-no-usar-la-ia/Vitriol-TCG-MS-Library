# Build for Library Service
FROM python:3.11-slim

# Defaults: docker-compose (context: project root). CI: --build-arg SVC=. --build-arg PKGS=vendor
ARG SVC=microservices/library
ARG PKGS=packages

WORKDIR /app

# Install build tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Paquetes compartidos: pyproject + README + src para que pip resuelva
# SUS dependencias declaradas (ej. sqlalchemy[asyncio] en mtcg-common)
COPY ${PKGS}/mtcg-common/pyproject.toml ${PKGS}/mtcg-common/README.md /build/mtcg-common/
COPY ${PKGS}/mtcg-common/src/ /build/mtcg-common/src/
COPY ${PKGS}/events/pyproject.toml ${PKGS}/events/README.md /build/events/
COPY ${PKGS}/events/src/ /build/events/src/
COPY ${PKGS}/mtcg-nats-common/pyproject.toml ${PKGS}/mtcg-nats-common/README.md /build/mtcg-nats-common/
COPY ${PKGS}/mtcg-nats-common/src/ /build/mtcg-nats-common/src/

# Servicio: se instala con pip desde su propia metadata (sin lista manual;
# leccion VIT-63: la lista a mano diverge del pyproject y rompe prod)
COPY ${SVC}/pyproject.toml ${SVC}/README.md /build/library-service/
COPY ${SVC}/src/ /build/library-service/src/

# Primero los paquetes compartidos (satisfacen las deps locales del
# servicio), despues el servicio: TODAS las deps externas salen de los
# pyproject (uvicorn[standard], no uvicorn pelado)
RUN pip install --no-cache-dir \
        /build/mtcg-common /build/events /build/mtcg-nats-common && \
    pip install --no-cache-dir /build/library-service && \
    rm -rf /build

# PYTHONPATH=/app para que los mounts de hot-reload de docker-compose
# pisen los paquetes instalados
ENV PYTHONPATH=/app

# Create non-root user
RUN useradd -m -u 1000 library && \
    chown -R library:library /app

USER library

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8002/health')"

# Default command
CMD ["python", "-m", "library_service.main", "serve"]
