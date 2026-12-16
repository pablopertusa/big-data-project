$excel
COPY (SELECT content FROM read_blob('$base/raw/ine/diccionario26.xlsx'))
TO '/tmp/diccionario26.xlsx' (FORMAT BLOB);
BEGIN TRANSACTION;
CREATE OR REPLACE TABLE bronze.ine_poblacion AS
SELECT *, 'raw/ine/poblacion.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/raw/ine/poblacion.csv', delim='\t', header=true, all_varchar=true,
              nullstr='', null_padding=true, strict_mode=true);
CREATE OR REPLACE TABLE bronze.ine_nivel_estudios AS
SELECT *, 'raw/ine/nivel_estudios.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/raw/ine/nivel_estudios.csv', delim='\t', header=true, all_varchar=true,
              nullstr='', null_padding=true, strict_mode=true);
CREATE OR REPLACE TABLE bronze.ine_relacion_actividad AS
SELECT *, 'raw/ine/relacion_actividad.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/raw/ine/relacion_actividad.csv', delim='\t', header=true, all_varchar=true,
              nullstr='', null_padding=true, strict_mode=true);
CREATE OR REPLACE TABLE bronze.ine_renta AS
SELECT *, 'raw/ine/renta.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/raw/ine/renta.csv', delim='\t', header=true, auto_detect=false,
    columns={'Municipios':'VARCHAR','Distritos':'VARCHAR','Secciones':'VARCHAR',
             'Indicadores de renta media':'VARCHAR','Periodo':'VARCHAR','Total':'VARCHAR'},
    nullstr='', strict_mode=true);
CREATE OR REPLACE TABLE bronze.ine_rama_actividad AS
SELECT *, 'raw/ine/rama_actividad.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/raw/ine/rama_actividad.csv', delim='\t', header=true, auto_detect=false,
    columns={'Total Nacional':'VARCHAR','Provincias':'VARCHAR','Municipios':'VARCHAR',
             'Secciones':'VARCHAR','Sexo':'VARCHAR','Actividad económica':'VARCHAR',
             'Periodo':'VARCHAR','Total':'VARCHAR'}, nullstr='', strict_mode=true);
CREATE OR REPLACE TABLE bronze.ine_municipios AS
SELECT *, 'raw/ine/diccionario26.xlsx' AS _archivo, $stamp AS _timestamp
FROM read_xlsx('/tmp/diccionario26.xlsx', range='A2:E1048576', header=true,
               all_varchar=true, stop_at_empty=true);
CREATE OR REPLACE TABLE bronze.ine_provincias_ccaa AS
SELECT *, 'raw/ine/provincias_ccaa.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/raw/ine/provincias_ccaa.csv', delim=';', header=true,
              all_varchar=true, nullstr='', strict_mode=true);
$checks
COMMIT;
