# Journey — Music Chart Pipeline

Cerita urut proyek ini dari awal: apa yang dikerjakan di tiap langkah, dan **kenapa**.
Detail teknis tidak diulang di sini. Ikuti tautan ke dokumen lain:

- [`requirements.md`](requirements.md): pertanyaan bisnis (Q1–Q6) dan keputusan teknis
- [`source-notes.md`](source-notes.md): hasil pemeriksaan sumber data Apple Music RSS
- [`lessons.md`](lessons.md): keputusan desain dan kesalahan yang pernah terjadi

Status per 14 Des 2026: **Fase 3 selesai** (extract jalan otomatis setiap hari). **Fase 4** (layer Silver) baru mulai.

---

## Gambaran besar

```
Apple Music RSS ──► Lambda (Python) ──► S3 raw/ (JSON)  ──► Athena (SQL) ──► Silver ──► Gold ──► Dashboard
                     ▲     │              = Bronze            Fase 4          Iceberg    Fase 5
   EventBridge ──────┘     └─ gagal ──► CloudWatch alarm ──► SNS email
   Scheduler 07:00 WIB
   ◄────────────── Fase 2–3 (selesai) ──────────────►
```

Pembagian layer mengikuti **medallion architecture**:

| Layer | Isi | Format | Fase |
| --- | --- | --- | --- |
| Bronze (raw) | Salinan respons sumber apa adanya | JSON di S3 | 2–3 ✅ |
| Silver | Tabel rata: 1 baris per lagu × negara × tanggal | Iceberg (Parquet) | 4 |
| Gold | Fact, dimensi, view untuk dashboard | Iceberg (Parquet) | 5 |

---

## Fase 0 — Memilih sumber data (Okt–Des 2026)

Proyek ini awalnya membangun ulang pipeline Spotify (Lambda → Snowpipe → Snowflake → Power BI). Sumbernya berganti dua kali:

1. **Spotify** ditinggalkan. API untuk app Development Mode tidak lagi memberi akses ke chart dan playlist milik Spotify, dan histori dengar akun sendiri kosong.
2. **Last.fm** ditinggalkan pada 1 Des 2026. API-nya mulai mewajibkan langganan Pro.
3. **Apple Music RSS** dipilih karena gratis, tanpa API key, ada chart Indonesia, dan ID lagu/artis sama di semua negara.

**Pelajaran:** sumber data bisa berubah aturan kapan saja. Karena itu nama repo dan bucket dibuat netral (`music_chart_pipeline`, `fahrul-music-chart-raw`), tidak menyebut nama sumber.

---

## Fase 1 — Setup proyek dan Git

- Repo GitHub, virtual environment (`.venv`), `requirements.txt` dengan versi library dikunci.
- `.gitignore` untuk hal yang tidak boleh masuk Git: `.env` (rahasia), `.venv/`, `data/`, `build/`, `*.zip`.
- Alur kerja Git yang dipakai sampai sekarang:
  1. `main` selalu berisi versi yang jalan.
  2. Setiap pekerjaan dibuat di branch sendiri (`git switch -c feat/...`).
  3. Push pertama memakai `git push -u origin <branch>`.
  4. Branch masuk ke `main` lewat **pull request** di GitHub, lalu di-merge.
  5. Di laptop: `git switch main`, `git pull`, `git branch -d <branch>`, `git fetch --prune`.
- Pesan commit mengikuti **Conventional Commits**: `feat:`, `fix:`, `docs:`, `chore:`.

**Kenapa repot pakai branch dan PR padahal kerja sendiri?** Supaya `main` tidak pernah setengah jadi, dan setiap fitur punya jejak "masuk kapan, isinya apa". Ini juga alur kerja yang dipakai di tim.

---

## Fase 2 — Extract: Python menarik API

### 2.1 Pelajari sumbernya dulu, sebelum menulis kode (**data profiling**)

Sebelum ada kode pipeline, sumbernya diperiksa dulu lewat browser dan script kecil. Empat hal yang dicek:

| Cek | Pertanyaan | Hasil |
| --- | --- | --- |
| 1 | ID lagu sama antar negara? | Ya. Dimensi lagu/artis bisa dipakai bersama (**conformed dimension**) |
| 2 | Limit maksimal berapa? | 100. Kalau lebih, dibalas 504 setelah ~30 detik |
| 3 | Chart berubah seberapa sering? | **Beberapa kali sehari**, bukan harian |
| 4 | Region salah dibalas apa? | 500, bukan 404 |

Temuan penting lain: **tidak ada field rank** (peringkat = urutan di daftar), **tidak ada jumlah pendengar**, dan Apple **hanya menyediakan chart saat ini**. Akibatnya, hari yang terlewat **tidak bisa di-backfill**. Detail lengkap ada di [`source-notes.md`](source-notes.md).

**Kenapa profiling dulu?** Semua keputusan berikutnya bergantung pada temuan ini: jadwal, retry, validasi, sampai pertanyaan bisnis mana yang bisa dijawab.

### 2.2 Tulis requirements

Dari hasil profiling, pertanyaan bisnis disesuaikan. Contohnya, Q5 diganti karena Apple tidak punya data pendengar. Lalu keputusan teknis ditetapkan:

- Run **1x sehari jam 07:00 WIB**, ambil `id` dan `us` di run yang sama.
- **Tanggal snapshot** = tanggal WIB saat run berjalan.
- **Grain:** 1 lagu × 1 negara × 1 tanggal.
- **Rerun di hari yang sama menimpa** snapshot hari itu, tapi hanya kalau fetch berhasil.
- Kegagalan **harus ketahuan di hari yang sama**, karena tidak bisa backfill.

Detail lengkap ada di [`requirements.md`](requirements.md).

### 2.3 Kode extract (`src/extract.py`)

Dibangun berlapis, dari dalam ke luar:

| Fungsi | Tugas | Kenapa begitu |
| --- | --- | --- |
| `fetch(region, limit)` | Satu request ke Apple | **Validasi input sebelum request**, karena input salah dibalas 5xx dan bisa memicu retry yang sia-sia. Ada **throttle** maksimal 1 request per detik. Error dibagi dua: **retryable** (5xx, 429, timeout, hasil kosong) dan **fatal** (4xx, bukan JSON, struktur salah) |
| `fetch_with_retry` | Mengulang `fetch` maksimal 3x | **Exponential backoff + jitter**: jeda makin lama dan sedikit diacak, supaya tidak membombardir server yang sedang bermasalah |
| `fetch_clean` | Membuang field yang tidak dipakai (`artworkUrl100`) | Aturan Promo Content Apple soal artwork |
| `extract_region` | Fetch → **rekonsiliasi** (jumlah lagu = limit) → tulis file → tulis `_SUCCESS` | Lihat 2.4 |
| `main()` | Loop semua region, kumpulkan yang gagal | Satu region gagal **tidak menghentikan** region lain, karena data region yang dilewati hilang selamanya |

**Validasi di extract memeriksa bungkus, bukan isi.** Yang dicek: status 200, JSON valid, ada 100 lagu. Isi datanya, termasuk typo `"Explict"` dari Apple, dibiarkan apa adanya. Kiriman rusak ditolak supaya tidak menimpa data bagus, dan supaya retry atau alarm jalan selagi Apple masih menyajikan chart hari itu.

### 2.4 Commit marker `_SUCCESS`

Setiap folder tanggal berisi `chart.json` dan `_SUCCESS`. Urutan penulisannya dirancang supaya **run yang gagal tidak pernah merusak data yang sudah valid**:

1. fetch + rekonsiliasi
2. hapus `_SUCCESS` lama
3. tulis `chart.json`
4. tulis `_SUCCESS` baru (berisi `fetched_at`, jumlah lagu, dan lain-lain)

`_SUCCESS` artinya "isi folder ini lengkap". Proses di hilir hanya boleh membaca folder yang punya `_SUCCESS`. Alasan lengkap urutannya ada di [`lessons.md`](lessons.md).

### 2.5 Logging

Kode memakai `logging`, bukan `print`. Setiap modul memakai `getLogger(__name__)`, dan konfigurasi logging hanya dipasang di entry point. Di Lambda, semua log otomatis masuk ke CloudWatch.

---

## Fase 3 — Pindah ke AWS (Bronze otomatis)

### 3.1 Pagar biaya dulu

- **Zero-Spend Budget**: email kalau ada tagihan sepeser pun.
- Akun memakai Free plan + kredit. Upgrade ke Paid plan harus dilakukan sebelum 19 Feb 2027.

**Kenapa paling awal?** Supaya salah konfigurasi tidak berubah jadi tagihan yang baru ketahuan di akhir bulan.

### 3.2 S3 sebagai tempat raw

- Bucket `fahrul-music-chart-raw` di Jakarta (`ap-southeast-3`), **versioning aktif**, jadi data yang tertimpa saat rerun masih bisa diambil.
- Struktur folder memakai **Hive-style partitioning**:
  ```
  raw/scope=id/dt=2026-12-12/chart.json
  raw/scope=id/dt=2026-12-12/_SUCCESS
  ```
  Format `kolom=nilai` nanti dikenali otomatis sebagai partisi oleh Athena.

### 3.3 IAM: siapa boleh apa

| Komponen | Isi | Analogi |
| --- | --- | --- |
| Policy `music-chart-raw-rw` | Boleh list, baca, tulis, dan hapus **hanya** di bucket raw | Kartu akses |
| User `music-chart-dev` | Dipakai dari laptop lewat access key, tanpa login console | Kurir |
| Profile `music-chart` | Nama penyimpanan access key di laptop, dipilih lewat `.env` (`AWS_PROFILE`) | Label laci kartu |
| Role `music-chart-extract-lambda-role` | Dipakai Lambda, tanpa access key | Seragam pinjaman |

Prinsipnya **least privilege**: setiap pihak hanya diberi izin yang benar-benar dibutuhkan. Buktinya, perintah `aws s3 ls` untuk bucket lain ditolak (AccessDenied). Access key tidak pernah ditulis di kode atau di-commit.

### 3.4 Jalankan dari laptop ke S3

Sebelum pindah ke Lambda, kode dijalankan dulu dari laptop dan menulis langsung ke S3, untuk memastikan logika dan izinnya benar. Pelajaran di tahap ini: urutan kode di level modul (`load_dotenv()` harus jalan sebelum `boto3.client`), dan key S3 berupa string dengan `/`.

### 3.5 Lambda

- File yang sama punya **dua pintu masuk**: `lambda_handler` untuk Lambda, dan blok `if __name__ == "__main__":` untuk laptop.
- Agar Lambda tercatat **gagal**, handler harus **raise** error. Return value tidak cukup.
- **Deployment package**: library di-install untuk Linux (`--platform manylinux2014_x86_64`), lalu di-zip pakai Python (`shutil.make_archive`). Zip buatan `Compress-Archive` di Windows memakai path `\` dan bikin import gagal.
- Konfigurasi: Python 3.13, memory 256 MB, timeout **8 menit**, hasil hitungan skenario terburuk retry (~384 detik).
- Biaya dihitung dalam **GB-detik** (memory × durasi). Pipeline ini memakai ±600 dari kuota gratis 400.000 per bulan.

### 3.6 Jadwal: EventBridge Scheduler

- Cron `0 7 * * ? *`, time zone Asia/Jakarta.
- Scheduler memanggil Lambda secara **asinkron**: dia tidak menunggu dan tidak menerima kabar sukses atau gagal. Kalau Lambda gagal, Lambda sendiri yang mengulang sampai 2x (sekitar 1 dan 2 menit kemudian).
- Scheduler tidak punya riwayat run. Riwayatnya dilihat dari log Lambda di CloudWatch.

### 3.7 Monitoring: CloudWatch + SNS

- **CloudWatch alarm**: metrik `Errors` Lambda ≥ 1 dalam 5 menit memicu topic SNS `music-chart-alerts`, yang mengirim email.
- **Log retention** 1 bulan, supaya log tidak menumpuk selamanya.

**Kenapa wajib?** Data tidak bisa di-backfill. Kalau gagal dan tidak ada yang tahu, data hari itu hilang selamanya.

### 3.8 Hasil di dunia nyata (12–14 Des)

| Tanggal | Yang terjadi |
| --- | --- |
| 12 Des | Sukses. Region `id` kena 504 dan 502, lalu baru berhasil di percobaan ke-3 (terakhir) |
| 13 Des | **Alarm berbunyi**: dua region gagal 3x. Ulangan otomatis Lambda ±1 menit kemudian sukses dalam 5 detik. **Data selamat**, dan run yang gagal tidak menyentuh S3 |
| 14 Des | Bersih, ±10 detik |

Ini membuktikan desain berlapis bekerja: retry di kode, lalu ulangan otomatis Lambda, lalu alarm. Error 5xx dari Apple ternyata hampir rutin di sekitar jam 07:00. Untuk sekarang diputuskan **tidak diubah**, karena jaring pengamannya cukup. Detail ada di [`source-notes.md`](source-notes.md).

---

## Fase 4 — Silver (sedang berjalan)

Tujuan: membuka kotak JSON dan menyusun isinya jadi tabel yang bisa di-query pakai SQL.

**Keputusan:** transform di proyek ini ditulis **manual** dengan SQL di Athena, tanpa dbt. Tujuannya supaya paham dulu apa saja yang nanti diotomasi dbt. dbt akan dipakai di proyek berikutnya.

| Langkah | Isi | Status |
| --- | --- | --- |
| 1 | Persiapan Athena: bucket hasil query (dibersihkan otomatis tiap 7 hari), **workgroup** dengan batas 1 GB per query, izin Athena/Glue untuk `music-chart-dev` | Mulai |
| 2 | Daftarkan raw ke **Glue Data Catalog** sebagai **external table** (cuma definisi tabel, data tetap di JSON) | |
| 3 | Buat tabel Silver **Iceberg**: 1 baris per lagu × negara × tanggal, kolom `posisi` diambil dari urutan di JSON; genre di tabel terpisah | |
| 4 | Isi Silver per tanggal (**incremental**, **idempotent**) pakai `INSERT`/`MERGE` | |
| 5 | Cek kualitas data: duplikat, null, 100 lagu per negara per hari | |
| 6 | Otomasi transform harian setelah extract | |

Kenapa Silver memakai Parquet/Iceberg dan bukan JSON:
- **Parquet** itu **kolumnar**: Athena hanya membaca kolom yang dibutuhkan, sehingga lebih cepat dan lebih murah (Athena menagih per data yang dibaca).
- **Iceberg** menambahkan transaksi (`MERGE`, `UPDATE`, `DELETE`), riwayat versi (**time travel**), dan perubahan skema tanpa menulis ulang file.

---

## Fase 5 dan seterusnya (rencana)

- **Modeling Gold**: star schema, fact **periodic snapshot**, dimensi lagu dan artis (**conformed**), **bridge table** untuk genre, **SCD 2** di dimensi lagu yang ditulis manual pakai `MERGE`.
- **Dashboard** untuk menjawab Q1–Q6.
- **Pembanding warehouse**: Redshift Serverless (trial) dan Snowflake (bronze berupa tabel `VARIANT` + `COPY INTO`).
