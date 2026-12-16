$excel
$libros
BEGIN TRANSACTION;
CREATE TABLE IF NOT EXISTS bronze.dgt_datos_municipales AS
SELECT *, '' AS _archivo, '' AS _timestamp
FROM read_xlsx('/tmp/2022.xlsx', header=true, all_varchar=true) LIMIT 0;
DELETE FROM bronze.dgt_datos_municipales WHERE _archivo IN $archivos;
INSERT INTO bronze.dgt_datos_municipales BY NAME
SELECT *, '$archivo_2022' AS _archivo, $stamp AS _timestamp
FROM read_xlsx('/tmp/2022.xlsx', header=true, all_varchar=true)
UNION ALL BY NAME
SELECT *, '$archivo_2023' AS _archivo, $stamp AS _timestamp
FROM read_xlsx('/tmp/2023.xlsx', header=true, all_varchar=true)
UNION ALL BY NAME
SELECT *, '$archivo_2024' AS _archivo, $stamp AS _timestamp
FROM read_xlsx('/tmp/2024.xlsx', header=true, all_varchar=true);
SELECT CASE WHEN count(DISTINCT _archivo) <> 3 THEN error('DGT: falta algún año') END
FROM bronze.dgt_datos_municipales WHERE _archivo IN $archivos;
COMMIT;
