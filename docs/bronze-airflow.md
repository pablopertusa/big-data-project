# Bronze desde Airflow

En Astro, activa `crear_bronze` y elige **Trigger**. Es manual y admite una
ejecución simultánea. Solo lee originales de `s3://big-data-pablo/raw/`.
Para cargar un día de movilidad y un distrito meteorológico:

```json
{
  "first_day": "2023-01-01",
  "last_day": "2023-01-01",
  "sources": ["mitma", "copernicus"],
  "copernicus_districts": ["01010"]
}
```

Los dos extremos están incluidos. `copernicus_districts: []` selecciona
todos los distritos disponibles en los originales de cada periodo.
Por defecto se seleccionan las seis fuentes (16 tablas):

| Fuente | Tablas | Alcance de cada recarga |
|---|---:|---|
| `mitma` | 2 | Viajes y pernoctaciones por `_archivo`, hasta tres días por lote |
| `zonificacion` | 4 | Sustitución completa, independiente de `mitma` |
| `ine` | 7 | Sustitución completa |
| `dgt` | 1 | Sustitución de los tres Excel de 2022–2024 por `_archivo` |
| `boe` | 1 | Sustitución completa con todos los calendarios anuales presentes en S3 |
| `copernicus` | 1 | Distritos y horas del intervalo, por mes o fracción |

El descargador decodifica los GRIB una vez y publica las series en
`raw/copernicus/grid/<selección>/<inicio>_<fin>.parquet`. Las series
puntuales se guardan en `raw/copernicus/<distrito>/`. El Parquet contiene
valores horarios por distrito, no la rejilla GRIB original. Para regenerarlo
se puede usar `--overwrite` o convertir un ZIP o `.cds` con `--from-local`.
El inventario detecta periodos ausentes antes de lanzar Batch. Bronze lee
los Parquet directamente con SQL, prioriza intervalos más cortos y, a
igualdad de fechas, series puntuales. Comprueba la cobertura horaria antes
de publicar en `movilidad.bronze`.

Cada lote tiene su propia transacción. Si uno falla, los anteriores pueden
estar confirmados. Corrige el problema y reintenta el lote o vuelve a lanzar
el intervalo. La tarea final comprueba que las tablas seleccionadas tienen filas.

## Configuración

En una instalación nueva crea el pool desde el entorno de Airflow:

```sh
airflow pools set ducklake_writer 1 'Escritura exclusiva en movilidad' --include-deferred
```

El scheduler necesita listar los prefijos de S3 y enviar trabajos; el
triggerer consulta su estado. Los valores predeterminados son `eu-north-1`,
cola `fargate-ducklake-queue` y SQL `fargate-ducklake-query:1`.
Se configuran con `AWS_REGION`, `BATCH_SQL_QUEUE` y
`BATCH_SQL_JOB_DEFINITION`. `DUCKLAKE_S3_BUCKET` debe coincidir
con la ruta del catálogo `s3://<bucket>/ducklake/movilidad/`.

El runner SQL necesita acceso a `https://extensions.duckdb.org` para
`excel` y `spatial`. Las consultas están en `airflow/include/sql/bronze/`.
