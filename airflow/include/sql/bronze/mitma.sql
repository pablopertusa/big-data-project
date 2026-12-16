-- Un lote contiene pares de diarios (viajes y pernoctaciones) del mismo intervalo.
BEGIN TRANSACTION;
CREATE OR REPLACE TEMP TABLE viajes AS
SELECT * EXCLUDE(filename), replace(filename, '$base/', '') AS _archivo, $stamp AS _timestamp
FROM read_csv($viajes, filename=true, delim='|', header=true, auto_detect=false,
    columns={'fecha':'VARCHAR','periodo':'VARCHAR','origen':'VARCHAR','destino':'VARCHAR',
    'distancia':'VARCHAR','actividad_origen':'VARCHAR','actividad_destino':'VARCHAR',
    'estudio_origen_posible':'VARCHAR','estudio_destino_posible':'VARCHAR',
    'residencia':'VARCHAR','renta':'VARCHAR','edad':'VARCHAR','sexo':'VARCHAR',
    'viajes':'VARCHAR','viajes_km':'VARCHAR'}, nullstr='', strict_mode=true);

CREATE OR REPLACE TEMP TABLE noches AS
SELECT * EXCLUDE(filename), replace(filename, '$base/', '') AS _archivo, $stamp AS _timestamp
FROM read_csv($noches, filename=true, delim='|', header=true, auto_detect=false,
    columns={'fecha':'VARCHAR','zona_residencia':'VARCHAR','zona_pernoctacion':'VARCHAR',
    'personas':'VARCHAR'}, nullstr='', strict_mode=true);

SELECT CASE WHEN count(DISTINCT _archivo) <> 2 * $dias OR
    count(*) FILTER (WHERE fecha IS DISTINCT FROM regexp_extract(_archivo, '/([0-9]{8})_', 1)) > 0
    THEN error('MITMA: diario vacío o fecha distinta del archivo') END
FROM (SELECT fecha, _archivo FROM viajes UNION ALL SELECT fecha, _archivo FROM noches);

CREATE TABLE IF NOT EXISTS bronze.mitma_viajes AS SELECT * FROM viajes LIMIT 0;
CREATE TABLE IF NOT EXISTS bronze.mitma_pernoctaciones AS SELECT * FROM noches LIMIT 0;
DELETE FROM bronze.mitma_viajes WHERE _archivo IN (SELECT DISTINCT _archivo FROM viajes);
INSERT INTO bronze.mitma_viajes BY NAME SELECT * FROM viajes;
DELETE FROM bronze.mitma_pernoctaciones WHERE _archivo IN (SELECT DISTINCT _archivo FROM noches);
INSERT INTO bronze.mitma_pernoctaciones BY NAME SELECT * FROM noches;
COMMIT;
