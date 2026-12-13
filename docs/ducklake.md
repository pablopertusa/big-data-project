# Movilidad en DuckLake

Para entender las revisiones de Batch, diagnosticar fallos o reproducir la comparación de Copernicus, consulta el [historial de ingesta](historial-ingesta.md).

| Flujo | Descarga | Transformación | App |
|---|---|---|---|
| Local | `scripts/local/download_*.py` → `data/` | `notebooks/local/` → `data/processed/database.duckdb` | `app.py` → Local |
| DuckLake | `scripts/ducklake/download.py` → `s3://big-data-pablo/raw/` | `notebooks/ducklake/` → catálogo Neon `movilidad` y Parquet en `s3://big-data-pablo/ducklake/movilidad/` | `app.py` → DuckLake |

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

# Descarga y publica los tres calendarios laborales
for year in 2022 2023 2024; do
    uv run --locked python scripts/ducklake/download.py boe --year "$year"
done

# Publica un original que ya existe en data/
uv run --locked python scripts/ducklake/download.py boe --from-local data/boe/calendario_festivos_2023.csv
```

Las fuentes con descargador disponible son `mitma`, `ine`, `boe`, `dgt` y `copernicus`. Aunque el publicador enumera `aemet`, falta `scripts/local/download_aemet.py`. Copernicus obtiene el shapefile de centroides de `raw/mitma/zonificación/`. Para construir las zonas deben estar en `raw/` los shapefiles de distrito, el cruce INE–MITMA, los nombres de distrito, municipio y GAU, y los catálogos de municipios y provincias del INE.

### Descargar todas las fuentes con Airflow y AWS Batch

Los cuatro DAGs manuales usan el mismo publicador y las mismas claves `raw/<fuente>/`. La imagen del ejemplo del profesor ejecuta SQL; para las descargas, construye la imagen Python desde la raíz con `docker build -f scripts/ducklake/Dockerfile -t movilidad-descargas .`, publícala en ECR y úsala en una definición de job Batch sobre Fargate. Todos los DAGs comparten esa definición y pasan el nombre de la fuente y sus opciones como `command` al `ENTRYPOINT` de la imagen.

- **En Batch:** configura `DUCKLAKE_S3_BUCKET`, `AWS_REGION` y `CDSAPI_URL=https://cds.climate.copernicus.eu/api` para el contenedor. Inyecta `CDSAPI_KEY` desde Secrets Manager. El rol del job necesita escribir en `raw/` y leer los centroides de `raw/mitma/zonificación/`. Los jobs necesitan salida a las APIs públicas y espacio temporal para los originales de su lote.
- **En Astro:** configura `AWS_REGION`, `BATCH_DOWNLOAD_QUEUE` y `BATCH_DOWNLOAD_JOB_DEFINITION` en `airflow/.env` si difieren de `eu-north-1`, `fargate-ducklake-queue` y `movilidad-descargas`. La conexión AWS de Airflow debe poder enviar y consultar los jobs. Confirma la región seleccionada en AWS Settings → View all projects → Overview → Additional Info → Region antes del despliegue.
- **Pool de Copernicus:** en cada instalación de Astro, desde `airflow/`, ejecuta una vez `astro dev run pools set copernicus_cds 1 "Copernicus CDS" --include-deferred`. También puedes crearlo en **Admin → Pools** con una plaza e **Include deferred tasks** activado. Así se ejecuta un solo lote a la vez, incluso mientras Airflow espera a Batch. Si el CDS rechaza una petición por saturación, se reintenta la misma petición hasta cinco veces tras 1, 2, 4, 8 y 15 minutos, o más si lo indica `Retry-After`. Si se agotan los intentos, el lote acaba con error.
- **MITMA y Copernicus:** abre `descargar_mitma_copernicus` → **Trigger**. Ambas fuentes usan `first_day` y `last_day`, incluidos los dos extremos. MITMA descarga viajes, pernoctaciones y calidad en lotes de hasta siete días, con todos los niveles y los auxiliares una sola vez. Después, Copernicus descarga la rejilla para el intervalo elegido e incluye todos los centroides MITMA publicados.
- **INE o DGT:** abre `descargar_ine` o `descargar_dgt` → **Trigger**.
- **BOE:** abre `descargar_boe` → **Trigger** y elige el año de los festivos (2022, 2023 o 2024). Ejecuta una vez por año. Después actualiza el inventario de Bronze y ejecuta la carga del BOE y Silver. Bronze combina los CSV disponibles en `raw/boe/`; los PDF no sustituyen a los CSV.

Para probar un solo día, introduce la misma fecha en ambos campos. En JSON:

```json
{"first_day": "2023-01-08", "last_day": "2023-01-08"}
```

Copernicus lanza un job por mes o fracción, con dos peticiones por área: las horas solicitadas y los acumulados de las 23 UTC anteriores. El ejemplo genera `raw/copernicus/grid/<huella>/2023-01-08_2023-01-08.zip`. El rol también necesita leer `raw/copernicus/grid/` y listar el prefijo del bucket para identificar claves ausentes. Al reanudar, el descargador valida los ZIP existentes para los mismos centroides y fechas y omite esas peticiones al CDS. Usa `--overwrite` en la CLI para renovarlos.

Ejecuta `uv sync --locked` y reinicia el kernel antes de abrir Bronze para disponer de ecCodes. Actualiza el inventario de S3 ejecutando la celda inicial. Bronze admite tanto los ZIP nuevos como los `.cds` anteriores; consulta el [linaje](linaje-datos.md#bronzecopernicus_horario) para la conversión y las reglas de solapamiento.

### Transformación

Ejecuta [Bronze](../notebooks/ducklake/bronze.ipynb), [Silver](../notebooks/ducklake/silver.ipynb) y [Gold](../notebooks/ducklake/gold.ipynb) en orden. Los dos notebooks Bronze crean las mismas tablas y aplican la misma lógica. Cambian la conexión y la lectura de los originales: `data/` en local y `raw/` en S3. Bronze reemplaza las filas de cada diario MITMA seleccionado; si solo quieres cargar determinados días, ajusta las fechas en la celda MITMA. Los CSV remotos se leen desde S3 y los shapefiles, Excel y archivos Copernicus se preparan en un directorio temporal.

Silver construye las mismas 13 tablas en ambos flujos. Si falta una de sus fuentes en Bronze, la publicación falla sin reemplazar Silver. Las categorías se validan antes de guardarse como texto. Solo el notebook local exporta además a `data/silver/`.

Gold calcula en ambos flujos el día típico de enero de 2023 y el modelo de gravedad, con las mismas tablas y la misma vista de cartografía. La gravedad requiere las tablas Silver de población, ocupación y renta. Para añadir cobertura, sube los originales y ejecuta los mismos notebooks. Publica con un solo proceso a la vez. AEMET queda fuera de los DAGs y de Bronze.

Para consultar lo publicado sin modificar el lago, abre [Inspección de Silver y Gold](../notebooks/ducklake/inspeccion.ipynb) y elige una tabla para ver sus columnas y una muestra.

```bash
uv run --locked streamlit run app.py -- --base ducklake
```

La app consulta DuckLake en modo de solo lectura y muestra los días disponibles. Para el equipo, limita los permisos al catálogo y a los prefijos necesarios. `raw/` contiene los originales; no borres ni archives objetos de `ducklake/movilidad/` por separado de los snapshots. Revisa almacenamiento, solicitudes y transferencia en [precios de S3](https://aws.amazon.com/s3/pricing/) antes de cargar el histórico.
