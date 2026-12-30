-- Grain: 1 lagu x 1 negara x 1 tanggal
CREATE TABLE music_chart_silver.chart_harian (
  dt          date,
  negara      string,
  posisi      int,
  lagu_id     string,
  judul       string,
  artis_id    string,
  artis       string,
  tgl_rilis   date,
  is_explicit boolean,
  updated_at  timestamp
)
PARTITIONED BY (dt)
LOCATION 's3://fahrul-music-chart-lake/silver/chart_harian/'
TBLPROPERTIES ('table_type' = 'ICEBERG');

-- Grain: 1 lagu x 1 negara x 1 tanggal x 1 genre
CREATE TABLE music_chart_silver.chart_genre_harian (
  dt          date,
  negara      string,
  lagu_id     string,
  genre_id    string,
  genre_name  string
)
PARTITIONED BY (dt)
LOCATION 's3://fahrul-music-chart-lake/silver/chart_genre_harian/'
TBLPROPERTIES ('table_type' = 'ICEBERG');
