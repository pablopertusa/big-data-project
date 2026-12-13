ARG BASE=movilidad-descargas:boe-year
FROM ${BASE}
WORKDIR /app
RUN uv pip install --system --no-cache duckdb==2.0.0
COPY scripts/local/download_copernicus.py scripts/local/
COPY scripts/ducklake/bronze_copernicus.py scripts/ducklake/
ENTRYPOINT ["python", "-u", "-m", "scripts.ducklake.bronze_copernicus"]
