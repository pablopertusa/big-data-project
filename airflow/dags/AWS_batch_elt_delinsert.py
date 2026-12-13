"""MITMA district trips -> DuckLake, run on AWS Batch (Fargate) with the runner image.

What the runner image expects from each Batch job:
  * NEON_CREDENTIALS    injected by the Batch *job definition* from Secrets Manager.
                        Never pass it from this DAG: container overrides are visible
                        in the Batch console and stored in Airflow XCom.
  * SQL_QUERY           passed by this DAG (one or more statements; unqualified
                        table names resolve to lake.main).
  * AWS_DEFAULT_REGION  Fargate sets it; this DAG also passes it explicitly.

The runner sizes DuckDB threads, memory_limit (75% of task memory) and spill space
itself from the ECS task metadata, so the DAG only picks Fargate vCPU/memory.
"""
from __future__ import annotations

import re
import urllib.request
from datetime import datetime, timedelta

from airflow.decorators import dag, task
from airflow.models.param import Param
from airflow.providers.amazon.aws.operators.batch import BatchOperator

# ---------------------------------------------------------------------------
# Set these to your Fargate Batch resources
# ---------------------------------------------------------------------------
AWS_REGION = "eu-north-1"
BATCH_QUEUE = "fargate-ducklake-queue"
BATCH_JOB_DEFINITION = "fargate-ducklake-query"

BRONZE_TABLE = "stg_trips_distritos"
SILVER_TABLE = "silver_trips_distritos"

RSS_URL = "https://movilidad-opendata.mitma.es/RSS.xml"
# Single quotes are excluded from the URL so it can never break out of a SQL literal.
URL_PATTERN = re.compile(
    r"(https?://[^\s\"'<>]*/estudios_basicos/por-distritos/viajes/ficheros-diarios/"
    r"\d{4}-\d{2}/(\d{8})_Viajes_distritos\.csv\.gz)",
    re.IGNORECASE,
)

# Valid Fargate CPU/memory pairs (memory in MiB). Batch rejects anything else.
_FARGATE_MEMORY_MIB = {
    0.25: (512, 1024, 2048),
    0.5: tuple(range(1024, 4097, 1024)),
    1: tuple(range(2048, 8193, 1024)),
    2: tuple(range(4096, 16385, 1024)),
    4: tuple(range(8192, 30721, 1024)),
    8: tuple(range(16384, 61441, 4096)),
    16: tuple(range(32768, 122881, 8192)),
    32: (61440, 122880, 249856),  # 60, 120, 244 GiB only
}

# The account's Fargate vCPU quota in AWS_REGION (Service Quotas: "Fargate Spot vCPU
# resource count" and "Fargate On-Demand vCPU resource count"). A job asking for more
# can never start: Batch leaves it RUNNABLE forever. Raise this after a quota increase.
FARGATE_VCPU_QUOTA = 12


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def sql_string(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_config(vcpus: float, sql: str) -> dict:
    """Batch containerOverrides for one runner job on Fargate.

    Memory is always the largest amount Fargate allows for the given vCPU count.
    """
    allowed = _FARGATE_MEMORY_MIB.get(vcpus)
    if allowed is None:
        raise ValueError(
            f"{vcpus} vCPU is not a Fargate size; use one of {sorted(_FARGATE_MEMORY_MIB)}"
        )
    if vcpus > FARGATE_VCPU_QUOTA:
        raise ValueError(
            f"{vcpus} vCPU exceeds the account's Fargate quota of {FARGATE_VCPU_QUOTA} vCPU; "
            "the Batch job would stay RUNNABLE forever"
        )
    memory_mib = max(allowed)
    vcpu_value = str(int(vcpus)) if float(vcpus).is_integer() else str(vcpus)
    return {
        "environment": [
            {"name": "SQL_QUERY", "value": sql},
            {"name": "AWS_DEFAULT_REGION", "value": AWS_REGION},
        ],
        "resourceRequirements": [
            {"type": "VCPU", "value": vcpu_value},
            {"type": "MEMORY", "value": str(memory_mib)},
        ],
    }


def create_bronze_sql(sample_url: str) -> str:
    return f"""
        CREATE TABLE IF NOT EXISTS {BRONZE_TABLE} AS
            SELECT * FROM read_csv({sql_string(sample_url)}, all_varchar = true) LIMIT 0;
        ALTER TABLE {BRONZE_TABLE} SET PARTITIONED BY (fecha);
    """


def ingest_sql(url: str) -> str:
    """Replace the day(s) contained in one MITMA file: delete, then insert, atomically.

    1. Download and parse the file into a local temp table *before* the transaction,
       so the lake transaction is short and a bad download never touches the lake.
    2. Refuse empty files (otherwise the delete would wipe a day and insert nothing).
    3. In one transaction: delete every fecha present in the file, insert the file.
       Any error before COMMIT leaves the lake untouched (the runner closes the
       connection, which rolls the transaction back), so re-running a day is safe.
    """
    return f"""
        CREATE OR REPLACE TEMP TABLE source_rows AS
            SELECT * FROM read_csv({sql_string(url)}, all_varchar = true);

        SELECT CASE
            WHEN count(*) = 0 THEN error('Source file is empty: ' || {sql_string(url)})
            WHEN count(*) FILTER (WHERE fecha IS NULL) > 0
                THEN error('Source file has rows without fecha: ' || {sql_string(url)})
        END
        FROM temp.main.source_rows;

        BEGIN TRANSACTION;
        DELETE FROM {BRONZE_TABLE}
            WHERE fecha IN (SELECT DISTINCT fecha FROM temp.main.source_rows); 
            -- We only do it by fecha (date) because the files are partitioned by date.
        INSERT INTO {BRONZE_TABLE} BY NAME
            SELECT * FROM temp.main.source_rows;
        COMMIT;
    """

def transform_sql() -> str:
    return f"""
        CREATE OR REPLACE TABLE {SILVER_TABLE} AS
        SELECT
            strptime(fecha::VARCHAR || LPAD(periodo::VARCHAR, 2, '0'), '%Y%m%d%H') AS t,
            origen  AS origin,
            destino AS destination,
            SUM(viajes::DOUBLE) AS trips
        FROM {BRONZE_TABLE}
        GROUP BY fecha, periodo, origen, destino;
    """


# ---------------------------------------------------------------------------
# DAG
# ---------------------------------------------------------------------------
@dag(
    start_date=datetime(2026, 12, 9),
    catchup=False,
    schedule=None,
    max_active_tasks=365,
    tags=["duckdb", "ducklake", "mitma", "aws_batch", "fargate"],
    # The days to load, both included. Each day is one file (one Batch job).
    params={
        "first_day": Param("2023-01-01", type="string", format="date"),
        "last_day": Param("2023-01-31", type="string", format="date"),
    },
)
def mitma_viajes_batch_etl():

    @task
    def fetch_mitma_urls(**context) -> list[str]:
        first_day = context["params"]["first_day"].replace("-", "")  # "2023-01-01" -> "20230101"
        last_day = context["params"]["last_day"].replace("-", "")
        print(f"Fetching RSS from {RSS_URL}...")
        req = urllib.request.Request(RSS_URL, headers={"User-Agent": "MITMA-RSS-parser"})
        with urllib.request.urlopen(req, timeout=60) as response:
            txt = response.read().decode("utf-8", "ignore")

        matches = sorted(set(URL_PATTERN.findall(txt)), key=lambda m: m[1], reverse=True)
        # ymd is the file's day as YYYYMMDD, which sorts like a date, so <= compares dates.
        urls = [url for url, ymd in matches if first_day <= ymd <= last_day]
        if not urls:
            raise ValueError(f"No MITMA district trip files from {first_day} to {last_day}")
        print(f"Found {len(urls)} files")
        return urls

    @task
    def create_bronze_table_config(url_list: list[str]) -> dict:
        return build_config(vcpus=1, sql=create_bronze_sql(url_list[0]))

    @task
    def build_ingest_configs(url_list: list[str]) -> list[dict]:
        return [build_config(vcpus=4, sql=ingest_sql(url)) for url in url_list]

    @task
    def build_transform_config() -> dict:
        # 8 vCPU -> 60 GiB: the largest Fargate size within the 12 vCPU quota.
        # DuckDB spills to the task's local disk if the aggregation needs more memory.
        return build_config(vcpus=8, sql=transform_sql())

    urls = fetch_mitma_urls()
    create_bronze_conf = create_bronze_table_config(urls)
    ingest_confs = build_ingest_configs(urls)
    transform_conf = build_transform_config()

    create_bronze_job = BatchOperator(
        task_id="create_bronze",
        job_name="mitma-create-bronze",
        job_queue=BATCH_QUEUE,
        job_definition=BATCH_JOB_DEFINITION,
        region_name=AWS_REGION,
        container_overrides=create_bronze_conf,
        max_active_tis_per_dag=1,
        execution_timeout=timedelta(minutes=15),
    )

    ingest_job = BatchOperator.partial(
        task_id="ingest_to_ducklake",
        job_name="mitma-ingest",
        job_queue=BATCH_QUEUE,
        job_definition=BATCH_JOB_DEFINITION,
        region_name=AWS_REGION,
        max_active_tis_per_dag=1,
        # Submit the Batch job, then hand the waiting to the triggerer so this
        # task doesn't hold an Airflow worker slot while the job runs.
        deferrable=True,
    ).expand(container_overrides=ingest_confs)

    transform_job = BatchOperator(
        task_id="transform_silver",
        job_name="mitma-transform",
        job_queue=BATCH_QUEUE,
        job_definition=BATCH_JOB_DEFINITION,
        region_name=AWS_REGION,
        container_overrides=transform_conf,
        max_active_tis_per_dag=1,  # big job
    )

    create_bronze_job >> ingest_job >> transform_job


dag_instance = mitma_viajes_batch_etl()