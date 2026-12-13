$excel
BEGIN TRANSACTION;
CREATE TABLE IF NOT EXISTS bronze.dgt_datos_municipales AS
SELECT *, '' AS _archivo, '' AS _timestamp
FROM read_xlsx('$base/raw/dgt/DatosMunicipalesGeneral_2022.xlsx', header=true, all_varchar=true) LIMIT 0;
$cargas
SELECT CASE WHEN count(DISTINCT _archivo) <> 3 THEN error('DGT: falta algún año') END
FROM bronze.dgt_datos_municipales WHERE _archivo IN $archivos;
COMMIT;
