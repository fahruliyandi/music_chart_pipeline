-- Setiap query hanya menampilkan data yang salah: hasil kosong = lolos.

-- 1. Kelengkapan: harus 100 lagu per tanggal per negara
select dt, negara, count(*) as total
from music_chart_silver.chart_harian
group by dt, negara
having count(*) <> 100;

-- 2. Duplikat lagu
select dt, negara, lagu_id, count(*) as total
from music_chart_silver.chart_harian
group by dt, negara, lagu_id
having count(*) > 1;

-- 3. Kolom penting kosong
select *
from music_chart_silver.chart_harian
where posisi is null
   or lagu_id is null
   or judul is null
   or artis_id is null
   or artis is null
   or updated_at is null;

-- 4. Duplikat genre
select dt, negara, lagu_id, genre_id, count(*) as total
from music_chart_silver.chart_genre_harian
group by dt, negara, lagu_id, genre_id
having count(*) > 1;
