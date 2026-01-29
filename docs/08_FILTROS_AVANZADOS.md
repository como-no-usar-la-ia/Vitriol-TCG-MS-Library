# Filtros Avanzados - Library Service

## Fecha: 2026-01-28

---

## Resumen

Se implementaron filtros avanzados para el Library Service que permiten filtrar cartas por:

1. **`set_code`** - Código del set (ej: "dmu", "neo", "one")
2. **`colors`** - Identidad de color (ej: "U,B" para cartas UB)
3. **`min_price`** - Precio mínimo en USD
4. **`max_price`** - Precio máximo en USD

---

## Archivos Modificados

### 1. Repository (`src/library_service/db/repository.py`)

**Cambios:**
- Import de `CatalogItem` del servicio de catálogo (con fallback)
- Método `get_items()` actualizado con parámetros:
  - `set_code: str | None`
  - `colors: list[str] | None`
  - `min_price: float | None`
  - `max_price: float | None`
- Método `get_items_by_location()` actualizado con mismos parámetros

**Lógica de filtros:**
- Join con `CatalogItem` cuando se usan filtros avanzados
- `set_code`: Case-insensitive match
- `colors`: Contiene TODOS los colores especificados (AND lógico)
- `min_price`/`max_price`: Filtra por `attributes->prices->usd`

### 2. API Routes (`src/library_service/api/routes.py`)

**Cambios:**
- `GET /library` - Nuevos query parameters:
  - `set_code: str | None`
  - `colors: str | None` (comma-separated, ej: "U,B")
  - `min_price: float | None`
  - `max_price: float | None`
- `GET /library/locations/{id}/items` - Mismos filtros

**Validaciones:**
- Parse de `colors` string a lista
- Validación de colores válidos (W, U, B, R, G, C)
- Error 400 para colores inválidos

### 3. Documentación

- `docs/02_API.md` - Actualizado con ejemplos de filtros avanzados
- `README.md` - Sección de filtros avanzados agregada

### 4. Tests

- `tests/test_advanced_filters.py` - 6 nuevos tests para filtros avanzados
  - `test_filter_by_set_code`
  - `test_filter_by_colors`
  - `test_filter_by_price_range`
  - `test_filter_invalid_color`
  - `test_combined_filters`

**Nota:** Los tests avanzados requieren tablas del catálogo en la BD de tests.
- 56 tests básicos: ✅ PASANDO
- 6 tests avanzados: ⚠️ Requieren setup adicional

---

## Ejemplos de Uso

### Por Set

```bash
GET /library?set_code=dmu
```

### Por Color (Azul)

```bash
GET /library?colors=U
```

### Por Colores Múltiples (Azul y Negro)

```bash
GET /library?colors=U,B
```

### Por Rango de Precio

```bash
GET /library?min_price=1.00&max_price=10.00
```

### Filtros Combinados

```bash
GET /library?set_code=neo&colors=U&min_price=2.00&is_foil=true
```

---

## Detalles Técnicos

### Colores Válidos

| Color | Código | Descripción |
|-------|--------|-------------|
| White | W | Blanco |
| Blue | U | Azul |
| Black | B | Negro |
| Red | R | Rojo |
| Green | G | Verde |
| Colorless | C | Incoloro |

### Join SQL

Los filtros avanzados usan un join con `catalog_item`:

```sql
SELECT library_item.*
FROM library_item
JOIN catalog_item ON library_item.catalog_item_id = catalog_item.id
WHERE library_item.library_id = :library_id
  AND LOWER(catalog_item.set_code) = LOWER(:set_code)
  -- ... otros filtros
```

### Acceso a JSONB

```python
# Filtro de color (array en JSONB)
CatalogItem.attributes["color_identity"].contains([color])

# Filtro de precio (nested JSONB → cast a float)
CatalogItem.attributes["prices"]["usd"].astext.cast(float) >= min_price
```

---

## Próximos Pasos (Opcionales)

1. **Tests en CI**: Configurar BD de tests con tablas del catálogo
2. **Índices**: Agregar índices en `catalog_item` para mejorar performance
3. **Más filtros**: Rarity, type_line, released_at
4. **Ordenamiento**: Permitir ordenar por precio, nombre, set

---

## Estado: ✅ Completado

**Fecha:** 2026-01-28
**Tests:** 70/70 pasando ✅

---

## Arreglo de Tests

**Problema:** Los tests de filtros avanzados fallaban porque las tablas del catálogo no existían en la BD de tests.

**Solución aplicada:**
1. Actualizado `conftest.py` para crear tablas mínimas del catálogo (`game`, `catalog_item`) directamente con SQL
2. Corregido el cast de precios: `cast(float)` → `cast(Float)` (SQLAlchemy)
3. Agregado cleanup de tablas del catálogo en `db_session` fixture

**Resultado:** 70/70 tests pasando
- 65 tests originales ✅
- 5 tests de filtros avanzados ✅
