$spatial
BEGIN TRANSACTION;
CREATE OR REPLACE TABLE bronze.mitma_zonificacion_distritos AS
SELECT ID, ST_AsText(geom) AS geom_wkt, ST_CRS(geom) AS crs,
       '$zonas/zonificacion_distritos/zonificacion_distritos.shp' AS _archivo, $stamp AS _timestamp
FROM ST_Read('$base/$zonas/zonificacion_distritos/zonificacion_distritos.shp');
CREATE OR REPLACE TABLE bronze.mitma_centroides_distritos AS
SELECT ID, ST_AsText(geom) AS geom_wkt, ST_CRS(geom) AS crs,
       '$zonas/zonificacion_distritos/zonificacion_distritos_centroides.shp' AS _archivo, $stamp AS _timestamp
FROM ST_Read('$base/$zonas/zonificacion_distritos/zonificacion_distritos_centroides.shp');
CREATE OR REPLACE TABLE bronze.mitma_relacion_ine AS
SELECT *, '$zonas/relacion_ine_zonificacionMitma.csv' AS _archivo, $stamp AS _timestamp
FROM read_csv('$base/$zonas/relacion_ine_zonificacionMitma.csv', delim='|', header=true,
              all_varchar=true, nullstr='', strict_mode=true);
CREATE OR REPLACE TABLE bronze.mitma_nombres_zonas AS
SELECT ID, name, CASE
    WHEN filename LIKE '%/nombres_distritos.csv' THEN 'distrito'
    WHEN filename LIKE '%/nombres_municipios.csv' THEN 'municipio'
    ELSE 'gau' END AS tipo_zona,
    replace(filename, '$base/', '') AS _archivo, $stamp AS _timestamp
FROM read_csv(['$base/$zonas/zonificacion_distritos/nombres_distritos.csv',
               '$base/$zonas/zonificacion_municipios/nombres_municipios.csv',
               '$base/$zonas/zonificacion_GAU/nombres_gaus.csv'],
              filename=true, delim='|', header=true, all_varchar=true, nullstr='', strict_mode=true);
SELECT CASE WHEN count(DISTINCT tipo_zona) <> 3 THEN error('Faltan nombres de zonas') END
FROM bronze.mitma_nombres_zonas;
$checks
COMMIT;
