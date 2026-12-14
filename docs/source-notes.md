# Catatan Analisis Sumber — Apple Music RSS

Hasil profiling 1–3 Des 2026. Sampel mentah ada di `data/samples/` (tidak masuk Git).

## Endpoint

```
https://rss.marketingtools.apple.com/api/v2/{negara}/music/most-played/{limit}/songs.json
```

- `{negara}`: kode negara 2 huruf (ISO 3166-1 alpha-2). Dipakai: `id`, `us`.
- `{limit}`: jumlah lagu, maksimal 100.
- Tanpa API key, tanpa auth, tanpa pagination. Satu request per negara.

## Bisa menjawab Q1–Q6?

| Pertanyaan | Status | Catatan |
| --- | --- | --- |
| Q1 lagu bertahan berapa hari | Bisa | Dari snapshot harian (lihat cek 3) |
| Q2 naik/turun peringkat | Bisa | Peringkat = urutan di `results` |
| Q3 churn mingguan | Bisa | Turunan dari snapshot harian |
| Q4 irisan Indonesia vs AS | Bisa | `id` lagu sama di kedua chart (cek 1) |
| Q5 artis dengan lagu terbanyak di chart Indonesia + tren | Bisa | Hitung lagu per `artistId` per snapshot |
| Q6 genre | Bisa, dengan catatan | `genres` berupa array; genre `"Music"` (id 34) muncul di semua lagu dan perlu dikecualikan (lihat bawah) |

## Struktur response

```
feed
├── title            "Top Songs"
├── id               URL feed
├── author           object: name, url
├── links[]          object: self
├── copyright        string
├── country          kode negara, mis. "id"
├── icon             URL favicon
├── updated          string, format RFC 2822, UTC (mis. "Thu, 3 Dec 2026 04:22:03 +0000")
└── results[]        list, 1 item per lagu, urutan = peringkat
    ├── id                    string berisi angka (ID lagu)
    ├── name                  string, judul lagu
    ├── artistName            string, bisa gabungan beberapa artis ("Drake & Don Toliver")
    ├── artistId              string berisi angka, hanya artis UTAMA
    ├── artistUrl             string
    ├── releaseDate           string "YYYY-MM-DD"
    ├── kind                  selalu "songs"
    ├── contentAdvisoryRating OPSIONAL, hanya ada kalau explicit, nilainya "Explict" (typo dari Apple)
    ├── artworkUrl100         dibuang di extract (aturan Promo Content)
    ├── genres[]              object: genreId, name, url
    └── url                   string, link lagu di Apple Music
```

Catatan field:

- **Tidak ada field rank.** Peringkat = posisi di `results`, mulai 1.
- **Tidak ada listeners/playcount.** Ukuran satu-satunya adalah posisi.
- **ID berupa string berisi angka** → cast eksplisit di transform.
- **`artistName` vs `artistId`:** `artistName` bisa berisi beberapa artis, tapi `artistId` cuma satu (artis utama). Contoh: `"Ella Langley & Morgan Wallen"` → `artistId` milik Ella Langley. Kolaborator tidak punya ID di feed ini.
- **`genres`:** satu lagu punya 2–5 genre. Genre `"Music"` (genreId 34) muncul di **100% lagu** di keenam sampel (1 & 3 Des, `id` & `us`). Itu kategori induk, bukan genre sungguhan, jadi tidak berguna untuk Q6 dan sebaiknya dikecualikan di analisis. Nama genre sama antar negara, URL-nya beda per negara.
- **`releaseDate`** kadang tidak akurat untuk lagu lama (rilis ulang). Contoh: lagu tahun 1950-an tercatat 2019.
- **`updated`** dalam UTC, harus dikonversi kalau dibandingkan dengan WIB.

## Hasil cek

### Cek 1 — ID konsisten antar negara (1 Des) — lolos
`id` lagu dan `artistId` yang sama muncul identik di chart `id` dan `us`. Dimensi lagu dan artis bisa dipakai bersama (conformed dimension).

### Cek 2 — batas limit (1 Des)
- Limit maksimal **100**.
- Limit di atas 100 dibalas **504 Gateway Time-out setelah ~30 detik**, bukan 4xx. Body error berupa HTML, bukan JSON.
- Artinya 5xx di sumber ini tidak selalu sementara. Kalau limit salah, retry cuma buang waktu → limit divalidasi sebelum request.
- 502 Bad Gateway juga pernah muncul pada limit 100 (1 Des 20:47 WIB) → retry 5xx tetap perlu.
- Konsekuensi untuk timeout: harus lebih dari 30 detik, kalau tidak 504 tidak akan pernah terlihat sebagai status code.
- **Update 11 Des (run pertama di Lambda):** chart `us` dengan limit **100** dibalas **504 dua kali** (masing-masing setelah ~30 detik), lalu sukses di percobaan ketiga. Jadi 504 **bukan hanya** tanda limit salah; bisa juga gangguan sementara di sisi Apple. Memasukkan 5xx ke retryable sudah benar.
- **Update 12 Des (run otomatis pertama, 07:00 WIB):** `id` kena 504 lalu 502, sukses di percobaan **ketiga (terakhir)**; `us` kena 504 sekali lalu sukses. Total 85,5 detik.
- Rekap sejauh ini: **3 dari 4** fetch (11 Des malam + 12 Des pagi, 2 region) kena 5xx di percobaan pertama. 5xx dari Apple hampir rutin, bukan kejadian langka.
- Keputusan (12 Des): `MAX_ATTEMPT` tetap **3**. Kalau habis, Lambda async retry mengulang seluruh run sampai 2x (~1 dan ~2 menit kemudian) → efektif sampai 9 percobaan per region; aman karena rerun idempotent (timpa). Konsekuensi: email alarm bisa datang walaupun ulangan Lambda akhirnya sukses → cek `_SUCCESS` tanggal itu di S3 dulu.
- **Update 13 Des — skenario itu terjadi.** Run 07:00: `id` 504→502→502, `us` 504→504→504 → dua region gagal, Lambda raise → alarm email 07:03. Ulangan Lambda (~56 detik kemudian, **RequestId sama**, warm start tanpa `INIT_START`) sukses dua region dalam 5 detik; `_SUCCESS` 07:03:34/36. Data tanggal 13 selamat. Run gagal tidak menyentuh S3 (S3 baru ditulis setelah fetch sukses).
- 14 Des: bersih, dua region selesai ~10 detik tanpa retry.
- Pola sementara: 5xx menumpuk di sekitar 07:00 (2 dari 3 pagi), beberapa menit kemudian lancar. Belum cukup data. Opsi kalau berlanjut: geser jadwal ke 07:05 atau perpanjang backoff.

### Cek 3 — frekuensi update (1–3 Des)

| Pembanding | `id` sama | `us` sama | Posisi persis sama (`id` / `us`) |
| --- | --- | --- | --- |
| 1 Des malam vs 3 Des 11:22 WIB | 97/100 | 95/100 | 19 / 13 |
| 3 Des 11:22 vs 14:38 WIB | 98/100 | 97/100 | 25 / 7 |

- Chart **berubah beberapa kali sehari**, bukan harian. Contoh: "Janice STFU" di `us` #6 jam 11:22, #5 jam 14:38.
- `updated` ikut berubah setiap kali isi berubah.
- Tidak ada `id` duplikat di dalam satu chart.
- Sumber hanya memberi chart **saat ini** → tidak bisa backfill hari yang terlewat.

### Cek 4 — region tidak valid (2 Des)
- Region `xx` dibalas **500 Internal Server Error**, bukan 4xx.
- Sama seperti limit: input salah menyamar jadi error server → region divalidasi sebelum request.
- Karena region salah tidak menghasilkan 200 dengan `results` kosong, `results` kosong pada status 200 bukan akibat salah ketik region → dianggap retryable.

## Klasifikasi error untuk extract

| Kondisi | Perlakuan |
| --- | --- |
| Limit ≤ 0 atau > 100 | Fatal, ditolak sebelum request |
| Region di luar cakupan | Fatal, ditolak sebelum request |
| Timeout / connection error | Retry |
| 5xx, 429 | Retry dengan backoff |
| 4xx lain | Fatal |
| Body bukan JSON | Fatal |
| Tidak ada `feed` atau `feed.results` | Fatal |
| `results` kosong (status 200) | Retry |

## Aturan pemakaian (terms)

- RSS Generator tidak punya terms of use sendiri. Halamannya hanya memuat copyright. Tool ini bagian dari Apple Services Performance Partner Program (program affiliate).
- Tool lain di program yang sama (Search API, Enterprise Partner Feed, T&C partner) punya klausul "Promo Content": artwork dan preview hanya untuk mempromosikan konten itu, ditempatkan dekat badge Apple, dan preview tidak boleh disimpan atau di-cache.
- Metadata chart (urutan, judul, ID) tidak diatur eksplisit.

| Aturan / kondisi | Dampak ke desain |
| --- | --- |
| Artwork dibatasi untuk promosi | `artworkUrl100` dibuang di extract |
| Rate limit tidak dipublikasikan | Batas sendiri: maksimal 1 request per detik |
| Tidak ada lisensi eksplisit untuk menyimpan data chart | Aman untuk proyek belajar/portfolio, bukan untuk produk komersial |
| Atribusi | Dashboard mencantumkan "Data: Apple Music RSS"; tidak memakai logo/badge Apple Music |

## Sumber yang dipertimbangkan dan ditolak

- **Spotify:** API Development Mode tidak memberi akses chart/popularity/playlist Spotify; histori dengar akun sendiri kosong.
- **Last.fm:** sejak 1 Des 2026 API mewajibkan langganan Pro (error 33).
- **Deezer:** `rank` adalah skor popularitas (peringkat ada di `position`), tidak ada tanggal, tidak ada chart Indonesia, dan format ID/judul berbeda dengan Apple sehingga Q4 tidak bisa digabung dengan andal.
