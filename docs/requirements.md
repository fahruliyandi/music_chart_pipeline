# Requirements — Music Chart Pipeline

Versi: 3 Des 2026 (ganti sumber dari Last.fm ke Apple Music RSS)

## Latar belakang perubahan sumber

- **Spotify** ditinggalkan karena API untuk app Development Mode tidak lagi memberi akses ke chart, popularity, dan playlist milik Spotify. Selain itu histori dengar akun sendiri kosong.
- **Last.fm** ditinggalkan sejak 1 Des 2026 karena API-nya mewajibkan langganan Pro (error 33).
- **Apple Music RSS** dipilih karena gratis, tanpa API key, ada chart Indonesia, dan ID lagu/artis konsisten antar negara.
- **Deezer** ditolak: `rank` di sana skor popularitas (bukan peringkat), tidak ada tanggal, tidak ada chart Indonesia, dan format ID/judul berbeda dengan Apple.

---

## Bagian A — Kebutuhan bisnis

Pertanyaan besar: **lagu dan artis apa yang sedang naik di Indonesia, dan seberapa beda dengan Amerika Serikat?**

| # | Pertanyaan | Status setelah ganti sumber |
| --- | --- | --- |
| Q1 | Lagu apa yang paling lama bertahan di chart Indonesia, dan berapa hari? | Tetap |
| Q2 | Lagu mana yang naik atau turun paling tajam dibanding kemarin dan minggu lalu? | Tetap |
| Q3 | Berapa lagu baru masuk dan keluar chart tiap minggu (churn)? | Tetap |
| Q4 | Berapa persen chart Indonesia yang juga ada di chart AS hari ini? | **Berubah:** pembanding dari "global" jadi **AS**, karena Apple tidak punya chart global |
| Q5 | Artis mana yang paling banyak punya lagu di chart Indonesia, dan bagaimana trennya dari waktu ke waktu? | **Diganti.** Versi lama ("artis mana yang listener-nya tumbuh paling cepat") tidak bisa dijawab karena Apple tidak menyediakan listeners/playcount |
| Q6 | Genre apa yang mendominasi chart Indonesia, dan bergeser bagaimana dari waktu ke waktu? | Tetap, sumber genre sekarang `genres` dari Apple |

Kebutuhan lain dari sisi bisnis:

- **Frekuensi:** data harian sudah cukup.
- **Cakupan negara:** Indonesia (`id`) dan Amerika Serikat (`us`).
- **Perbandingan ID vs AS:** dibandingkan pada **momen yang sama** (diambil di run yang sama), bukan jam lokal yang sama.
- Semua angka di dashboard harus bisa ditelusuri balik ke file raw di S3.
- Dashboard mencantumkan atribusi "Data: Apple Music RSS".

---

## Bagian B — Batasan sumber dan keputusan teknis

### B1. Batasan sumber (hasil profiling 1–3 Des 2026)

| Batasan | Dampak |
| --- | --- |
| Maksimal 100 lagu per chart | Top 100 saja; limit dikunci 100 sebagai konstanta |
| Tidak ada field rank | Peringkat = urutan di `results` (mulai 1) |
| Tidak ada listeners/playcount | Satu-satunya ukuran adalah posisi. Q5 versi lama diganti |
| Chart berubah **beberapa kali sehari** (bukan harian) | Sumber tidak punya batas "chart tanggal X". Yang disimpan adalah snapshot pada jam pengambilan |
| Hanya menyediakan chart **saat ini** | **Hari yang terlewat tidak bisa di-backfill.** Kalau run gagal dan baru diulang besoknya, yang didapat chart besok. Akibatnya bisa ada tanggal kosong di dashboard |
| Input salah dibalas sebagai error server (limit > 100 → 504 setelah ~30 detik; region tidak valid → 500) | Input divalidasi sebelum request dikirim |
| Error 5xx asli juga bisa terjadi (502 teramati 1 Des) | Retry dengan backoff tetap diperlukan |
| Tidak ada rate limit yang dipublikasikan | Batas sendiri: maksimal 1 request per detik |
| `contentAdvisoryRating` hanya muncul kalau explicit, dan nilainya ditulis `"Explict"` (typo dari Apple) | Field opsional; tidak boleh difilter dengan ejaan "Explicit" |

### B2. Keputusan teknis

- **Jadwal:** 1x sehari, **07:00 WIB**, satu run mengambil `id` dan `us`.
  - Alasan: jauh dari tengah malam (tanggal tidak ambigu walau ada retry), dan kalau gagal masih bisa di-rerun di hari yang sama.
  - Keterbatasan yang disadari: pada jam itu AS sedang sore/malam hari sebelumnya (waktu lokal).
- **Tanggal snapshot:** tanggal WIB saat run berjalan. `feed.updated` dari Apple tetap disimpan di raw sebagai informasi sumber, bukan dasar tanggal.
- **Grain fact:** satu lagu, di satu chart negara, pada satu tanggal snapshot.
- **Kegagalan harus ketahuan di hari yang sama:** notifikasi SNS saat run gagal (karena tidak bisa backfill).
- **Raw immutable:** `artworkUrl100` dibuang sejak extract (aturan Promo Content Apple membatasi pemakaian artwork).
- **Rerun di tanggal yang sama:** snapshot tanggal itu **ditimpa** oleh run terakhir.
  - Konsekuensi: jam pengambilan snapshot hari itu bisa bukan 07:00. Karena itu waktu ambil (`fetched_at`) wajib disimpan di raw, supaya kelihatan snapshot mana yang diambil di luar jadwal.
  - Versi yang tertimpa tidak hilang selama bucket memakai S3 versioning.
- **Bucket S3:** bikin bucket baru dengan nama netral, misalnya `fahrul-music-chart-raw`, dengan versioning aktif. Nama bucket S3 tidak bisa di-rename, dan bucket lama (`fahrul-lastfm-music-chart-raw`) belum berisi data.
