-- Load satu tanggal, aman dijalankan ulang (DELETE lalu INSERT).
-- Ganti '2026-12-30' di keempat statement, lalu jalankan berurutan satu per satu.

-- 1. chart_harian
delete from music_chart_silver.chart_harian
where dt = date '2026-12-30';

insert into music_chart_silver.chart_harian
select
    cast(a.dt as date) as dt,
    a.scope as negara,
    cast(t.posisi as int) as posisi,
    t.lagu.id as lagu_id,
    t.lagu.name as judul,
    t.lagu.artistId as artis_id,
    t.lagu.artistName as artis,
    cast(t.lagu.releaseDate as date) as tgl_rilis,
    case when t.lagu.contentAdvisoryRating is not null then true else false end as is_explicit,
    date_parse(a.feed.updated, '%a, %d %b %Y %H:%i:%s +0000') as updated_at
from music_chart_bronze.chart_raw a
cross join unnest(a.feed.results) with ordinality as t(lagu, posisi)
where a.dt = '2026-12-30';

-- 2. chart_genre_harian (genre 34 = "Music" ada di semua lagu, jadi dibuang)
delete from music_chart_silver.chart_genre_harian
where dt = date '2026-12-30';

insert into music_chart_silver.chart_genre_harian
select
    cast(a.dt as date) as dt,
    a.scope as negara,
    lagu.id as lagu_id,
    genre.genreId as genre_id,
    genre.name as genre_name
from music_chart_bronze.chart_raw a
cross join unnest(a.feed.results) as t(lagu)
cross join unnest(lagu.genres) as g(genre)
where a.dt = '2026-12-30'
and genre.genreId != '34';
