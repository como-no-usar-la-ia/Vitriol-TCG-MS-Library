# Observabilidad - Library Service

## Fecha: 2026-01-28

---

## Resumen

Se implementó el sistema de observabilidad completo para el Library Service que incluye:

1. **Health Checks** - Endpoint `/health` con estado del servicio
2. **Métricas** - Endpoint `/metrics` con métricas de consumo y performance
3. **Rate Limiting** - Rate limiting por tenant con headers informativos

---

## Archivos Nuevos

### 1. `src/library_service/api/metrics.py`

Sistema de métricas con registro automático de requests.

**Clases:**

```python
class MetricsRegistry:
    """Registro centralizado de métricas."""

    def record_request(
        self,
        method: str,
        path: str,
        status_code: int,
        latency_ms: float,
        tenant_id: str | None = None
    )

    def get_all_metrics() -> dict[str, Any]

    def reset_metrics()

    def update_consumer_metrics(
        consumer_name: str,
        metrics: ConsumerMetrics
    )

class MetricsMiddleware(BaseHTTPMiddleware):
    """Middleware que registra automáticamente todos los requests."""

    async def dispatch(request: Request, call_next) -> Response
```

**Datos registrados:**
- `uptime_seconds`: Tiempo desde el inicio del servicio
- `total_requests`: Total de requests procesados
- `endpoints`: Métricas por endpoint (count, avg_latency_ms, status_codes)
- `consumers`: Métricas de consumers NATS

### 2. `src/library_service/api/rate_limit.py`

Sistema de rate limiting con algoritmo de sliding window.

**Clases:**

```python
@dataclass
class RateLimitConfig:
    requests_per_minute: int = 60
    requests_per_hour: int = 1000
    burst_allowance: int = 10

class RateLimiter:
    """Rate limiter con sliding window."""

    def check_rate_limit(
        tenant_id: str,
        config: RateLimitConfig | None = None
    ) -> tuple[bool, dict[str, Any]]

    def set_tenant_config(tenant_id: str, config: RateLimitConfig)

    def reset_tenant(tenant_id: str)

class RateLimitMiddleware(BaseHTTPMiddleware):
    """Middleware de FastAPI para rate limiting."""
```

**Algoritmo:**
- Sliding window de 1 minuto
- Burst allowance para picos temporales
- Estado por tenant (in-memory)

---

## Endpoints de Observabilidad

### GET /health

Health check endpoint con información detallada.

**Response:**
```json
{
  "status": "healthy",
  "service": "library-service",
  "version": "0.1.0",
  "timestamp": "2026-01-28T12:00:00Z"
}
```

### GET /metrics

Endpoint de métricas para monitoreo.

**Response:**
```json
{
  "uptime_seconds": 3600.5,
  "total_requests": 1250,
  "endpoints": {
    "GET /library": {
      "count": 450,
      "avg_latency_ms": 45.2,
      "status_codes": {
        "200": 420,
        "400": 25,
        "404": 5
      }
    }
  },
  "consumers": {
    "catalog-resolved-consumer": {
      "stream_name": "S_EVT",
      "consumer_name": "library-catalog-resolved",
      "subject": "evt.catalog.resolved.v1",
      "messages_processed": 1250,
      "messages_failed": 12,
      "last_processed_at": "2026-01-28T11:58:30Z",
      "oldest_message_age_seconds": 0.5,
      "is_running": true
    }
  }
}
```

---

## Rate Limiting

### Configuración

Variables de entorno (en `config.py`):

```python
rate_limit_per_tenant: int = 60       # Requests por minuto
rate_limit_burst_allowance: int = 10  # Burst allowance
```

### Headers de Rate Limit

Cada response incluye:

```http
X-RateLimit-Limit: 60
X-RateLimit-Remaining: 55
X-RateLimit-Reset: 2026-01-28T12:01:00Z
```

### Respuesta 429

Cuando se excede el límite:

**Response:** `429 Too Many Requests`
```json
{
  "detail": "Rate limit exceeded"
}
```

**Headers adicionales:**
```http
Retry-After: 30
```

### Endpoints Excluidos

Los siguientes endpoints NO están sujetos a rate limiting:
- `/health`
- `/metrics`
- `/docs`
- `/redoc`
- `/openapi.json`

---

## Integración con NATS Consumer

### ConsumerMetrics

El consumer de `evt.catalog.resolved.v1` actualiza sus métricas cada 5 segundos:

```python
@dataclass
class ConsumerMetrics:
    stream_name: str
    consumer_name: str
    subject: str
    messages_processed: int
    messages_failed: int
    last_processed_at: datetime | None
    oldest_message_age_seconds: float  # LAG
    is_running: bool
```

**Lag Calculation:**
```python
lag = now - oldest_message_timestamp
```

---

## Configuración

### main.py

```python
from library_service.api.metrics import MetricsMiddleware, get_metrics_registry
from library_service.api.rate_limit import RateLimitMiddleware

# Metrics middleware (debe ser primero)
app.add_middleware(MetricsMiddleware)

# Rate limiting middleware
app.add_middleware(
    RateLimitMiddleware,
    default_limit=settings.rate_limit_per_tenant,
)

# Endpoints
@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "library-service",
        "version": "0.1.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

@app.get("/metrics")
async def metrics():
    registry = get_metrics_registry()
    return registry.get_all_metrics()
```

---

## Tests

### Archivo: `tests/test_observability.py`

**9 tests implementados:**

| Test | Descripción |
|------|-------------|
| `test_health_check` | Verifica endpoint /health |
| `test_metrics_endpoint` | Verifica estructura de /metrics |
| `test_metrics_consumer_endpoint` | Verifica métricas de consumer |
| `test_rate_limit_headers_on_success` | Verifica headers X-RateLimit-* |
| `test_rate_limit_headers_present` | Verifica presencia de headers |
| `test_metrics_tracked_after_request` | Verifica tracking de métricas |
| `test_different_tenants_have_separate_limits` | Verifica aislamiento por tenant |
| `test_metrics_exclude_health_and_metrics_endpoints` | Verifica exclusión de endpoints |
| `test_rate_limit_headers_format` | Verifica formato de headers |

### Limpieza de Estado

Para evitar que los tests afecten el rate limiter, se agregó un fixture autouse:

```python
@pytest.fixture(autouse=True)
def cleanup_singletons():
    """Clean up singleton state between tests."""
    yield
    # Cleanup after each test
    try:
        from library_service.api.rate_limit import RateLimiter
        limiter = RateLimiter.get_instance()
        if limiter:
            limiter._states.clear()
    except Exception:
        pass

    try:
        from library_service.api.metrics import MetricsRegistry
        registry = MetricsRegistry.get_instance()
        if registry:
            registry.reset_metrics()
    except Exception:
        pass
```

---

## Ejemplos de Uso

### Verificar health del servicio

```bash
curl http://localhost:8002/health
```

### Ver métricas

```bash
curl http://localhost:8002/metrics | jq
```

### Ver rate limits

```bash
curl -I http://localhost:8002/library \
  -H "X-Tenant-ID: my-tenant" \
  -H "X-User-ID: my-user"
```

### Testear rate limit (hacer muchas requests)

```bash
for i in {1..100}; do
  curl -s -o /dev/null -w "%{http_code}\n" \
    http://localhost:8002/library \
    -H "X-Tenant-ID: test"
done
```

---

## Estado: ✅ Completado

**Fecha:** 2026-01-28
**Tests:** 79/79 pasando ✅

### Componentes Implementados

- [x] MetricsRegistry con tracking de requests
- [x] MetricsMiddleware para tracking automático
- [x] RateLimiter con sliding window
- [x] RateLimitMiddleware para FastAPI
- [x] Endpoint /health mejorado
- [x] Endpoint /metrics con métricas completas
- [x] Headers X-RateLimit-* en responses
- [x] Configuración en Settings
- [x] 9 tests de observabilidad
- [x] Cleanup de singletons en tests

---

## Próximos Pasos (Opcionales)

1. **Prometheus Exporter** - Exportar métricas en formato Prometheus
2. **Distributed Tracing** - Integrar con OpenTelemetry
3. **Custom Dashboards** - Crear dashboards en Grafana
4. **Alerts** - Configurar alertas basadas en métricas
5. **Persistent Storage** - Mover rate limiter a Redis para multi-instance
