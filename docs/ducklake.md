# Movilidad en DuckLake

| Flujo | Descarga | Transformación | App |
|---|---|---|---|
| Local | `scripts/local/download_*.py` → `data/` | `notebooks/local/` → `data/processed/database.duckdb` | `scripts/local/app.py` |
| DuckLake | `scripts/ducklake/download.py` → `s3://big-data-pablo/raw/` | `notebooks/ducklake/` → catálogo Neon `movilidad` y Parquet en `s3://big-data-pablo/ducklake/movilidad/` | `scripts/ducklake/app.py` |

## Conexión

Desde la raíz, ejecuta `uv sync --locked` y selecciona `.venv` como kernel. La primera celda de cada notebook carga el `.env` con `load_dotenv()`, como en la sesión 5. La app y el descargador leen el mismo archivo. Las variables ya exportadas en el entorno tienen prioridad; si cambias el `.env` después de abrir un notebook, reinicia el kernel.

El `.env` de la raíz está ignorado por Git. En otro equipo, crea ese archivo con estas variables y rellena `PGUSER` y `PGPASSWORD` con tus credenciales:

```dotenv
DUCKLAKE_S3_BUCKET=big-data-pablo
AWS_REGION=eu-north-1
PGHOST=ep-solitary-queen-bhq4basr.c-10.eu-central-1.aws.neon.tech
PGDATABASE=movilidad
PGUSER=
PGPASSWORD=
```

`PGHOST` es el endpoint directo de Neon, sin `-pooler`. Para S3, usa tus credenciales habituales de AWS; si tienes un perfil con nombre, puedes indicar `AWS_PROFILE` en el `.env`. No hace falta copiar las claves de AWS al proyecto.

## Ingestión y publicación

```bash
# Descarga un día de MITMA y lo publica en raw/mitma/
uv run --locked python scripts/ducklake/download.py mitma --start 2023-01-08 --end 2023-01-08 --levels distritos

# Publica un original que ya existe en data/
uv run --locked python scripts/ducklake/download.py boe --from-local data/boe/calendario_festivos_2023.csv
```

El descargador remoto acepta `mitma`, `ine`, `boe`, `dgt`, `aemet` o `copernicus` y las opciones de la fuente. Copernicus obtiene el shapefile de centroides de `raw/mitma/zonificación/`. Para construir las zonas deben estar en `raw/` los shapefiles de distrito, el cruce INE–MITMA, los nombres de distrito, municipio y GAU, y los catálogos de municipios y provincias del INE.

Ejecuta [Bronze](../notebooks/ducklake/bronze.ipynb), [Silver](../notebooks/ducklake/silver.ipynb) y [Gold](../notebooks/ducklake/gold.ipynb) en orden. Los dos notebooks Bronze crean las mismas tablas y aplican la misma lógica. Cambian la conexión y la lectura de los originales: `data/` en local y `raw/` en S3. Bronze reemplaza las filas de cada diario MITMA seleccionado; si solo quieres cargar determinados días, ajusta las fechas en la celda MITMA. Los CSV remotos se leen desde S3 y los shapefiles, Excel y archivos Copernicus se preparan en un directorio temporal.

Silver construye las mismas 13 tablas en ambos flujos. Si falta una de sus fuentes en Bronze, la publicación falla sin reemplazar Silver. Las categorías se validan antes de guardarse como texto. Solo el notebook local exporta además a `data/silver/`.

Gold calcula en ambos flujos el día típico de enero de 2023 y el modelo de gravedad, con las mismas tablas y la misma vista de cartografía. La gravedad requiere las tablas Silver de población, ocupación y renta. Para añadir cobertura, sube los originales y ejecuta los mismos notebooks. Publica con un solo proceso a la vez. AEMET tiene descargador propio, pero no se transforma en Bronze.

Para consultar lo publicado sin modificar el lago, abre [Inspección de Silver y Gold](../notebooks/ducklake/inspeccion.ipynb) y elige una tabla para ver sus columnas y una muestra.

```bash
uv run --locked streamlit run scripts/ducklake/app.py
```

La app consulta DuckLake en modo de solo lectura y muestra los días disponibles. Para el equipo, limita los permisos al catálogo y a los prefijos necesarios. `raw/` contiene los originales; no borres ni archives objetos de `ducklake/movilidad/` por separado de los snapshots. Revisa almacenamiento, solicitudes y transferencia en [precios de S3](https://aws.amazon.com/s3/pricing/) antes de cargar el histórico.
