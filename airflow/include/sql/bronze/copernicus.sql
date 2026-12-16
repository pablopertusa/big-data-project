CREATE OR REPLACE TEMP TABLE serie AS
SELECT id_distrito, hora_utc, "2m_temperature"::VARCHAR AS "2m_temperature",
       total_precipitation::VARCHAR AS total_precipitation, snowfall::VARCHAR AS snowfall,
       "10m_u_component_of_wind"::VARCHAR AS "10m_u_component_of_wind",
       "10m_v_component_of_wind"::VARCHAR AS "10m_v_component_of_wind",
       replace(filename, '$base/', '') AS _archivo, $stamp AS _timestamp
FROM read_parquet($archivos, filename=true)
WHERE hora_utc BETWEEN '${inicio}T00:00:00Z' AND '${fin}T23:00:00Z' AND $filtro
QUALIFY row_number() OVER (PARTITION BY id_distrito, hora_utc
                           ORDER BY list_position($archivos, filename) DESC) = 1;
SELECT CASE WHEN count(*) = 0 OR min(n) <> $horas OR max(n) <> $horas
                 OR ($distritos > 0 AND count(*) <> $distritos)
            THEN error('Copernicus: cobertura incompleta por distrito') END
FROM (SELECT id_distrito, count(*) AS n FROM serie GROUP BY id_distrito);
BEGIN TRANSACTION;
CREATE TABLE IF NOT EXISTS bronze.copernicus_horario AS SELECT * FROM serie LIMIT 0;
DELETE FROM bronze.copernicus_horario
WHERE id_distrito IN (SELECT DISTINCT id_distrito FROM serie)
  AND hora_utc BETWEEN (SELECT min(hora_utc) FROM serie) AND (SELECT max(hora_utc) FROM serie);
INSERT INTO bronze.copernicus_horario BY NAME SELECT * FROM serie;
COMMIT;
