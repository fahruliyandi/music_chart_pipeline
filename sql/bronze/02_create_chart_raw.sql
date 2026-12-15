CREATE EXTERNAL TABLE music_chart_bronze.chart_raw (
  feed struct<
    id:string,
    title:string,
    country:string,
    updated:string,
    results:array<struct<
      id:string,
      name:string,
      artistName:string,
      artistId:string,
      artistUrl:string,
      releaseDate:string,
      kind:string,
      contentAdvisoryRating:string,
      url:string,
      genres:array<struct<
        genreId:string,
        name:string,
        url:string
      >>
    >>
  >
)
PARTITIONED BY (scope string, dt string)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://fahrul-music-chart-raw/raw/'
TBLPROPERTIES (
  'projection.enabled'          = 'true',
  'projection.scope.type'       = 'enum',
  'projection.scope.values'     = 'id,us',
  'projection.dt.type'          = 'date',
  'projection.dt.format'        = 'yyyy-MM-dd',
  'projection.dt.range'         = '2026-12-09,NOW',
  'projection.dt.interval'      = '1',
  'projection.dt.interval.unit' = 'DAYS'
);