"""Carga manual de los originales de S3 en el esquema Bronze de movilidad."""

import os
import re
from datetime import date

from airflow.providers.amazon.aws.operators.batch import BatchOperator
from airflow.sdk import Param, dag, task

from include.bronze_sql import TABLES, checks, queries, sql_job, validate_inputs


REGION = os.getenv("AWS_REGION", "eu-north-1")
BUCKET = os.getenv("DUCKLAKE_S3_BUCKET", "big-data-pablo")
SQL = {
    "region_name": REGION,
    "job_queue": os.getenv("BATCH_SQL_QUEUE", "fargate-ducklake-queue"),
    "deferrable": True,
    "aws_conn_id": None,
    "job_definition": os.getenv("BATCH_SQL_JOB_DEFINITION", "fargate-ducklake-query:1"),
    "pool": "ducklake_writer",
}


@dag(
    schedule=None, catchup=False, max_active_runs=1,
    tags=["movilidad", "bronze", "ducklake", "aws_batch"],
    doc_md=__doc__,
    params={
        "first_day": Param("2023-01-01", type="string", format="date", title="Primer día"),
        "last_day": Param("2023-01-01", type="string", format="date", title="Último día incluido"),
        "sources": Param(list(TABLES), type="array", minItems=1, uniqueItems=True,
                         items={"type": "string", "enum": list(TABLES)}, title="Fuentes de Bronze",
                         description="Las fechas solo se aplican a mitma y copernicus. Zonificación se elige aparte."),
        "copernicus_districts": Param([], type="array", uniqueItems=True, maxItems=100,
                                      items={"type": "string", "pattern": "^[A-Za-z0-9_][A-Za-z0-9_-]{0,31}$"},
                                      title="Distritos de Copernicus (vacío: todos)"),
    },
)
def crear_bronze():
    @task(multiple_outputs=False)
    def inventario(params):
        from airflow.providers.amazon.aws.hooks.s3 import S3Hook

        start, end = date.fromisoformat(params["first_day"]), date.fromisoformat(params["last_day"])
        if start > end:
            raise ValueError("first_day no puede ser posterior a last_day")
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", BUCKET):
            raise ValueError("DUCKLAKE_S3_BUCKET no válido")
        sources = params["sources"]
        s3 = S3Hook(aws_conn_id=None, region_name=REGION)
        prefixes = {"mitma" if s == "zonificacion" else s for s in sources}
        keys = {k for p in prefixes for k in s3.list_keys(bucket_name=BUCKET, prefix=f"raw/{p}/")}
        calendars, weather = validate_inputs(keys, sources, start, end)
        return {"bucket": BUCKET, "sources": sources, "start": start.isoformat(), "end": end.isoformat(),
                "calendars": calendars, "weather": weather, "districts": params["copernicus_districts"]}

    @task
    def preparar_sql(plan):
        return queries(plan)

    @task
    def controles(plan):
        return sql_job(plan["bucket"], checks(plan["sources"]), 1, 2048)

    plan = inventario()
    inicializar = BatchOperator(
        task_id="inicializar", job_name="bronze-inicializar", **SQL,
        container_overrides=sql_job(BUCKET, "CREATE SCHEMA IF NOT EXISTS bronze;", 1, 2048),
    )
    plan >> inicializar
    trabajos = preparar_sql(plan)
    publicar = BatchOperator.partial(
        task_id="publicar", map_index_template="{{ task.job_name }}", **SQL,
    ).expand_kwargs(trabajos)
    validar = BatchOperator(
        task_id="validar", job_name="bronze-validar", container_overrides=controles(plan), **SQL,
    )
    inicializar >> publicar >> validar


crear_bronze()
