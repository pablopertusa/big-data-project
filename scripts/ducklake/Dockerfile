FROM python:3.12-slim-bookworm
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.11.28 \
    && uv export --locked --no-dev --no-emit-project --no-hashes -o /tmp/constraints.txt >/dev/null \
    && uv pip install --system --no-cache -c /tmp/constraints.txt \
        boto3 python-dotenv cdsapi geopandas pandas requests eccodes eccodeslib numpy duckdb
COPY scripts/local/download_*.py scripts/local/
COPY scripts/ducklake/download.py scripts/ducklake/
ENTRYPOINT ["python", "-u", "/app/scripts/ducklake/download.py"]
