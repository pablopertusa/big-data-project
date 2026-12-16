# Historial de ingesta y guía de mantenimiento

Registro del 13 de diciembre de 2026. Las revisiones y mediciones de esta página son referencias históricas. Para ejecutar el proyecto sigue la [guía de DuckLake](ducklake.md); para interpretar columnas, unidades y nulos consulta el [linaje](linaje-datos.md).

## Qué se ejecuta y dónde

Los [DAGs manuales](../airflow/dags/descargar_datos_s3.py) de Astro local envían comandos a AWS Batch. Fargate ejecuta una [imagen Python](../scripts/ducklake/Dockerfile) común. El [publicador](../scripts/ducklake/download.py) reutiliza los [descargadores locales](../scripts/local/) y escribe en `s3://big-data-pablo/raw/<fuente>/`. Los notebooks de transformación se ejecutan por separado: un DAG de descarga correcto no actualiza por sí solo Bronze, Silver ni Gold.

| DAG | Comportamiento |
|---|---|
| `descargar_mitma_copernicus` | `first_day` y `last_day` inclusivos. MITMA en paralelo en lotes de hasta siete días; solo el primero pide auxiliares. Tras terminar todos, Copernicus usa los centroides publicados y procesa un mes o fracción por job. |
| `descargar_ine` | Tablas de población, estudios, actividad y renta, y catálogos territoriales. |
| `descargar_dgt` | Tres Excel municipales, 2022–2024. Se comprueba el tamaño si la respuesta incluye `Content-Length`. |
| `descargar_boe` | El código admite `year` 2022, 2023 o 2024, por defecto 2023. Cada ejecución genera un CSV desde el XML oficial. Bronze reúne los años disponibles; Silver aplica el ámbito autonómico. |

Tras migrar a la rejilla se retiró `copernicus_districts` del DAG: el filtro no reducía el área descargada y generaba ZIP distintos por selección. Airflow pasa solo las fechas e incluye todos los centroides MITMA. El descargador conserva `--district` para pruebas por CLI. Los ZIP filtrados anteriores siguen siendo legibles en Bronze.

## Evolución del despliegue

Referencia de las pruebas: `eu-north-1`, cola `fargate-ducklake-queue`, definición `movilidad-descargas`, 1 vCPU y 4 GiB por contenedor. La definición de transformación SQL es independiente.

| Revisión de Batch | Etiqueta ECR registrada | Cambio y motivo |
|---|---|---|
| `:2` | — | Inyección de `CDSAPI_KEY` desde Secrets Manager para acceder al CDS sin incluir la clave en la imagen. |
| `:3` | `444fddb172af` | Fechas compartidas, filtro de distritos y hasta 32 lotes puntuales. Los dos Bronze pasaron a aceptar `.cds` parciales, anuales e históricos solapados. |
| `:4` | `67dfca4443da` | Esperas por saturación del CDS. En Airflow se añadió el pool de una plaza, incluyendo tareas diferidas. |
| `:5` | `88de71394808` | Cambio de verificación HTTPS de las cinco fuentes tras el fallo del INE. |
| `:6` | `c94789644c3f` | ERA5-Land por área, ecCodes, ZIP por periodo y selección, validación y reutilización desde S3. |
| `:7` | `a958938912f4` | Descargas con BOE multianual. |
| `:8` | `parquet-59f51caf3b6c` | Conversión de Copernicus a Parquet al publicar en S3. Bronze lee las series directamente mediante SQL. Se retiraron las revisiones anteriores y sus imágenes. |

La tabla documenta las pruebas realizadas, no garantiza que una imagen antigua incluya cambios posteriores del repositorio, como `boe --year`. El DAG pasa el nombre de la definición por defecto y Batch resuelve la última revisión activa al enviar el job. Comprueba el ARN efectivo en el log de Airflow.

## Incidencias y recuperación

| Síntoma | Diagnóstico y actuación |
|---|---|
| Airflow muestra `Waiter ... FAILED` | Copia el `jobId`, consulta `statusReason`, `exitCode` y `logStreamName` en Batch y abre el flujo correspondiente en CloudWatch, grupo `/aws/batch/ducklake`. El mensaje de Airflow por sí solo no identifica la causa. |
| `Unable to find AWS Connection ID 'aws_default'` | En Astro, el [override](../airflow/docker-compose.override.yml) monta `~/.aws/credentials` en `/run/aws/credentials` en solo lectura para scheduler y triggerer, perfil `default`. Si el log confirma que encontró las credenciales y envió el job, busca el fallo en el contenedor. |
| HTTP 400 con `Maximum number queued requests` o HTTP 429 | Los 32 lotes concurrentes saturaron el CDS. Verifica `copernicus_cds`: una plaza e **Include deferred tasks** activado. El descargador espera 60, 120, 240, 480 y 900 segundos; respeta un `Retry-After` numérico mayor. Otros errores 400 no se reintentan por defecto. |
| `Your Spot Task was interrupted` | En el incidente observado, Batch terminó con código 137. Reejecuta el lote afectado. Un ZIP ya publicado y válido se reutiliza; el trabajo temporal de un mes interrumpido antes de publicarse se repite. El código 137 por sí solo no confirma una interrupción Spot. |
| Falta ecCodes o no se puede abrir el GRIB | Ejecuta `uv sync --locked` desde la raíz y reinicia el kernel. Comprueba que se usan `pyproject.toml` y `uv.lock` de la misma versión que el lector. |
| No aparecen nuevos ficheros en DuckLake | Vuelve a ejecutar la celda inicial de Bronze para renovar el inventario de `raw/`, luego la carga correspondiente y las capas dependientes. |

**Verificación HTTPS.** Durante la incidencia, `www.ine.es` no entregaba el certificado intermedio de la FNMT. Se comprobó que añadir el [intermedio oficial](https://www.cert.fnmt.es/certs/ACCOMP.crt) al contexto SSL permitía validar la conexión. La decisión implementada fue desactivar la comprobación en MITMA, INE, DGT y BOE mediante `ssl._create_unverified_context()` y en Copernicus mediante `verify=False`. HTTPS cifra el tráfico, pero no autentica al servidor: existe riesgo de sustitución de datos y de exposición de la clave del CDS. Este cambio no se aplicó al cliente de publicación de AWS. Para revertirlo, elimina esos ajustes y comprueba la cadena del INE desde la imagen antes de publicarla.

## Comparación de Copernicus

Se sustituyeron las peticiones individuales de `reanalysis-era5-land-timeseries` por `reanalysis-era5-land`. La espera para procesar cada petición dominaba el tiempo, incluso para series de pocos kilobytes. La nueva estrategia obtiene el área completa y asigna los centroides a nodos de 0,1° sin interpolación.

**Prueba del 1 al 4 de enero de 2023, ambos incluidos.** El flujo puntual llevaba 56 distritos en unos 25 minutos: unas 29 horas para 3.909 distritos **por extrapolación**. La descarga local del GRIB principal tardó 80 segundos. El job de Batch `6a341339-ca84-4c99-858c-ef9b4545411f` terminó en `SUCCEEDED` en 64,4 segundos desde el envío, incluidos 36,7 segundos de ejecución. El CDS pudo reutilizar resultados en caché; estos tiempos no predicen el coste de un mes ni del histórico.

- Resultado: `raw/copernicus/grid/c67c925efa8d5db5/2023-01-01_2023-01-04.zip`, 36.084.103 bytes. La huella identifica los IDs y sus coordenadas, no el contenido meteorológico.
- Se validó la reutilización del ZIP desde S3 sin volver a llamar al CDS. El nombre exige la misma selección y fechas exactas; un intervalo más amplio no se recorta automáticamente para atender otro.
- Se probaron las celdas de ambos Bronze en DuckDB en memoria, con doble carga y un `.cds` solapado: 375.264 claves únicas (3.909 × 96). Silver conservó todas; 352.704 tenían temperatura. No fue una publicación del histórico en DuckLake.
- 235 distritos carecían de temperatura en las 96 horas. En el caso costero `0301401` ambos productos devolvieron nulos. No se comprobó individualmente la equivalencia de los 235.

Máximos absolutos observados en 14 distritos, incluidas muestras de costa, nieve y Canarias. No son tolerancias garantizadas para otros periodos.

| Variable | Diferencia máxima aproximada |
|---|---:|
| Temperatura | 0,000257 °C |
| Precipitación | 0,000003 mm |
| Nieve | 0,000000007 mm de agua equivalente |
| Viento U / V | 0,000000233 / 0,000000237 m/s |

El [lector compartido](../scripts/local/download_copernicus.py) convierte los acumulados de lluvia y nieve a valores horarios antes de Silver. Usa las 23 UTC anteriores para la medianoche y reinicia el cálculo a la 01 UTC. El ZIP conserva los dos GRIB y `centroids.json`. El [contrato de Bronze](linaje-datos.md#bronzecopernicus_horario) mantiene las cinco variables y una fila por distrito y hora UTC. Silver y Gold no requirieron cambios de esquema por esta migración.

## Cómo repetir la comprobación

Desde la raíz, con los centroides MITMA locales y `uv sync --locked`. El primer comando solo muestra el plan. Los dos siguientes requieren credenciales del CDS (`~/.cdsapirc` o `CDSAPI_URL` y `CDSAPI_KEY`) y escriben en un directorio temporal para no mezclar la comparación con los originales.

```bash
uv run --locked python scripts/local/download_copernicus.py --start 2023-01-01 --end 2023-01-04 --dry-run
export PRUEBA_CDS="$(mktemp -d)"
for modo in grid points; do
    opciones=()
    if [ "$modo" = points ]; then opciones=(--points); fi
    uv run --locked python scripts/local/download_copernicus.py \
        --start 2023-01-01 --end 2023-01-04 --district 17094 --district 0301401 \
        --district 35001 --output "$PRUEBA_CDS/$modo" "${opciones[@]}"
done
```

En la misma terminal, compara las tres muestras antes de cargarlas en Bronze. A igualdad de fechas, Bronze da preferencia al `.cds`, por lo que comparar solo la tabla final ocultaría diferencias.

```bash
uv run --locked python - <<'PY'
import os
from pathlib import Path
from scripts.local.download_copernicus import read_grid, read_hourly_asset

base = Path(os.environ["PRUEBA_CDS"])
periodo = ("2023-01-01", "2023-01-04")
rejilla = read_grid(next((base / "grid").rglob("*.zip")), periodo)
assert len(rejilla) == 3 * 96
for distrito in ("17094", "0301401", "35001"):
    serie, ausentes = read_hourly_asset(base / "points" / distrito / "2023-01-01_2023-01-04.cds", periodo)
    muestra = rejilla.loc[rejilla.id_distrito == distrito]
    assert muestra.hora_utc.tolist() == serie.index.strftime("%Y-%m-%dT%H:%M:%SZ").tolist()
    valores = muestra[serie.columns].set_axis(serie.index)
    print(distrito, "horas ausentes:", ausentes, "nulos distintos:", (valores.isna() != serie.isna()).sum())
    print("Máximos absolutos en unidades originales (K, m, m/s):", (valores - serie).abs().max())
PY
```

Para comprobar la carga completa, ejecuta esta consulta tras Bronze y repítela tras recargar los mismos activos. Con la selección completa de la prueba, `filas` y `claves` deben coincidir en 375.264. Si hay otros orígenes solapados, revisa `_archivo` antes de comparar nulos.

```sql
SELECT count(*) AS filas, count(DISTINCT (id_distrito, hora_utc)) AS claves,
       count(DISTINCT id_distrito) AS distritos,
       count(*) FILTER (WHERE "2m_temperature" IS NULL) AS sin_temperatura
FROM bronze.copernicus_horario
WHERE hora_utc >= '2023-01-01' AND hora_utc < '2023-01-05';
```

## Cómo registrar el siguiente cambio

1. Anota fecha, motivo, archivos y cambios en esquema, unidades, nulos, fechas o reglas de precedencia. Actualiza el linaje si cambia el significado de un dato.
2. Si cambia un descargador o dependencia, reconstruye la imagen desde la raíz, publícala con una etiqueta nueva y registra otra revisión de Batch con el digest correspondiente. Para cambios exclusivos de DAG, comprueba la importación en Astro. Para cambios de notebook, comprueba ambos flujos.
3. Registra la revisión, el job de prueba, el periodo, la selección, los tiempos y el resultado. Distingue simulaciones, descargas reales y escrituras en el lago.
4. Si necesitas volver atrás, fija `BATCH_DOWNLOAD_JOB_DEFINITION` a una revisión compatible con los argumentos del DAG y reinicia Astro. Recupera también el DAG correspondiente si cambió la interfaz. Volver a una imagen anterior no revierte datos ya publicados.
