"""Descarga las fuentes de movilidad en raw/<fuente>/ mediante AWS Batch."""

import os
from calendar import monthrange
from datetime import date, timedelta

from airflow.providers.amazon.aws.operators.batch import BatchOperator
from airflow.sdk import DAG, Param, dag, task


BATCH = {
    "region_name": os.environ.get("AWS_REGION", "eu-north-1"),
    "job_queue": os.environ.get("BATCH_DOWNLOAD_QUEUE", "fargate-ducklake-queue"),
    "job_definition": os.environ.get("BATCH_DOWNLOAD_JOB_DEFINITION", "movilidad-descargas"),
    "deferrable": True,
}
TAGS = ["movilidad", "raw", "s3", "aws_batch"]


@dag(
    schedule=None,
    catchup=False,
    max_active_runs=1,
    tags=TAGS,
    doc_md=(
        "Se descargan MITMA y después Copernicus para el mismo intervalo inclusivo. "
        "Copernicus incluye todos los centroides MITMA. Para un solo día, usa la misma fecha en ambos campos."
    ),
    params={
        "first_day": Param("2023-01-01", type="string", format="date", title="Primer día MITMA y Copernicus"),
        "last_day": Param("2023-01-31", type="string", format="date", title="Último día incluido"),
    },
)
def descargar_mitma_copernicus():
    @task
    def preparar_mitma(params: dict) -> list[dict]:
        inicio = date.fromisoformat(params["first_day"])
        fin = date.fromisoformat(params["last_day"])
        if inicio > fin:
            raise ValueError("first_day no puede ser posterior a last_day")

        # Acotar el espacio temporal del contenedor incluso para cargas históricas.
        lotes = []
        for dias in range(0, (fin - inicio).days + 1, 7):
            primero = inicio + timedelta(days=dias)
            ultimo = primero + timedelta(days=min(6, (fin - primero).days))
            comando = ["mitma", "--start", primero.isoformat(), "--end", ultimo.isoformat()]
            if dias == 0:
                comando.append("--auxiliares")
            lotes.append({"command": comando})
        return lotes

    @task
    def preparar_copernicus(params: dict) -> list[dict]:
        inicio = date.fromisoformat(params["first_day"])
        fin = date.fromisoformat(params["last_day"])
        lotes = []
        while inicio <= fin:
            ultimo = min(fin, inicio.replace(day=monthrange(inicio.year, inicio.month)[1]))
            comando = ["copernicus", "--start", inicio.isoformat(), "--end", ultimo.isoformat()]
            lotes.append({"command": comando})
            inicio = ultimo + timedelta(days=1)
        return lotes

    lotes = preparar_mitma()
    mitma = BatchOperator.partial(
        task_id="descargar_mitma", job_name="movilidad-descargar-mitma", **BATCH,
    ).expand(container_overrides=lotes)

    lotes_copernicus = preparar_copernicus()
    mitma >> lotes_copernicus
    BatchOperator.partial(
        task_id="descargar_copernicus", job_name="movilidad-descargar-copernicus",
        # El pool incluye las tareas DEFERRED mientras su job sigue en Batch.
        pool="copernicus_cds", **BATCH,
    ).expand(container_overrides=lotes_copernicus)


descargar_mitma_copernicus()

with DAG(
    dag_id="descargar_boe", schedule=None, catchup=False, max_active_runs=1, tags=TAGS,
    params={"year": Param(2023, type="integer", enum=[2022, 2023, 2024], title="Año de los festivos")},
):
    BatchOperator(
        task_id="descargar_boe", job_name="movilidad-descargar-boe",
        container_overrides={"command": ["boe", "--year", "{{ params.year }}"]}, **BATCH,
    )

for fuente in ("ine", "dgt"):
    with DAG(dag_id=f"descargar_{fuente}", schedule=None, catchup=False, max_active_runs=1, tags=TAGS):
        BatchOperator(
            task_id=f"descargar_{fuente}", job_name=f"movilidad-descargar-{fuente}",
            container_overrides={"command": [fuente]}, **BATCH,
        )
