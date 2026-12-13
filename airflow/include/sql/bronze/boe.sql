SET preserve_insertion_order = true;
BEGIN TRANSACTION;
CREATE OR REPLACE TABLE bronze.boe_calendario_festivos AS
SELECT regexp_extract(filename, '([0-9]{4})\.csv', 1)::INTEGER AS anio,
       row_number() OVER (PARTITION BY filename ORDER BY orden) AS orden_origen,
       * EXCLUDE(filename, orden), replace(filename, '$base/', '') AS _archivo, $stamp AS _timestamp
FROM (
    SELECT row_number() OVER () AS orden, * FROM read_csv($archivos, filename=true,
        delim=';', header=true, auto_detect=false, parallel=false, strict_mode=true, nullstr='',
        columns={'Fecha de las fiestas':'VARCHAR','Andalucía':'VARCHAR','Aragón':'VARCHAR',
        'Asturias':'VARCHAR','Illes Balears':'VARCHAR','Canarias':'VARCHAR','Cantabria':'VARCHAR',
        'Castilla-La Mancha':'VARCHAR','Castilla y León':'VARCHAR','Cataluña':'VARCHAR',
        'Extremadura':'VARCHAR','Galicia':'VARCHAR','Com. Madrid':'VARCHAR','Región Murcia':'VARCHAR',
        'C. Foral Navarra':'VARCHAR','País Vasco':'VARCHAR','La Rioja':'VARCHAR',
        'Comunitat Valenciana':'VARCHAR','Ciudad de Ceuta':'VARCHAR','Ciudad de Melilla':'VARCHAR'})
);
SELECT CASE WHEN count(DISTINCT anio) <> $anios THEN error('BOE: calendario vacío') END
FROM bronze.boe_calendario_festivos;
COMMIT;
