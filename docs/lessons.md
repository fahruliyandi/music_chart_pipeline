# Lessons — Music Chart Pipeline

Catatan keputusan desain dan kesalahan yang pernah terjadi, supaya alasannya tidak hilang.

## Keputusan desain

### Error handling: retryable vs fatal vs fail fast
- Error dari Apple diklasifikasikan: 5xx, 429, timeout, koneksi, `results` kosong → **retry**; 4xx lain, body bukan JSON, struktur `feed` salah → **fatal**.
- Di `main()`, hanya `AppleMusicFatalError` yang ditangkap. Satu region gagal **tidak menghentikan** region lain, karena sumber ini tidak bisa di-backfill: kalau `id` gagal lalu `us` ikut dilewati, chart `us` hari itu hilang selamanya.
- Error lain (bug di kode sendiri) **sengaja tidak ditangkap** → fail fast. Traceback lengkap lebih berguna daripada lanjut dengan kondisi yang tidak jelas. Jangan diganti jadi `except Exception`.
- **Error S3 (boto3) juga tidak ditangkap** → fail fast. Alasan: boto3 sudah punya retry bawaan; kalau S3 bermasalah (izin, bucket, jaringan) kemungkinan besar region lain juga gagal. Traceback masuk CloudWatch Logs dan invocation Lambda ditandai gagal.
  - Syarat: **wajib ada CloudWatch alarm pada metrik `Errors` Lambda → SNS**. Log tanpa notifikasi tidak dibaca siapa pun.

### Validasi input sebelum request
- Apple membalas input salah sebagai error server (limit > 100 → 504 setelah ~30 detik; region tidak valid → 500). Kalau tidak divalidasi, request yang pasti gagal ikut di-retry.
- Limit dan region dicek **sebelum** throttle dan request.

### Urutan commit marker (`_SUCCESS`)
Urutan di `extract_region`:
1. fetch + rekonsiliasi (jumlah lagu = limit)
2. hapus `_SUCCESS` lama
3. tulis `chart.json`
4. tulis `_SUCCESS` baru

Alasannya (analogi: kotak + stiker):
- Hapus marker **setelah** fetch berhasil → rerun yang gagal tidak merusak snapshot yang sudah valid.
- Hapus marker **sebelum** data ditimpa → tidak pernah ada kondisi di mana `_SUCCESS` lama menunjuk ke `chart.json` baru (marker "bohong"). Paling buruk marker tidak ada, dan run tetap tercatat gagal.
- Marker artinya "isi folder ini lengkap dan konsisten", **bukan** alat deteksi error. Deteksi error lewat exit code / status Lambda / SNS.

### Rerun di tanggal yang sama
- Snapshot ditimpa, hanya kalau fetch baru berhasil. `fetched_at` di `_SUCCESS` menunjukkan jam pengambilan sebenarnya. Versi lama tetap ada lewat S3 versioning.

### Tidak pakai `yield` di extract Apple
- Last.fm pakai generator karena pagination (banyak halaman per chart).
- Apple: 1 request per region, 100 lagu sekaligus, dan data harus utuh untuk rekonsiliasi dan penulisan file.
- Generator yang kena exception langsung mati → kalau dipakai per region, kegagalan `id` membuat `us` ikut hilang.

### Logging
- Modul hanya `logger = logging.getLogger(__name__)`.
- `logging.basicConfig` ditaruh di entry point (`if __name__ == "__main__":`), bukan di level modul atau di `main()`. Di Lambda, konfigurasi logging diatur oleh handler/runtime.

### S3
- `put_object` sudah atomic (pembaca melihat versi lama utuh atau versi baru utuh), jadi pola `.tmp` + `os.replace` tidak diperlukan.
- `delete_object` pada key yang belum ada tidak error (setara `unlink(missing_ok=True)`). Dengan versioning aktif, delete hanya menaruh delete marker.
- Key S3 selalu memakai `/`. Jangan dibentuk pakai `Path` di Windows (hasilnya `\`).
- Profile AWS tidak ditulis di kode. Di laptop pakai env var `AWS_PROFILE`; di Lambda pakai IAM role.
- Client `boto3` dibuat di level modul supaya dipakai ulang antar invocation Lambda.

### Lambda
- Handler `extract.lambda_handler`. File yang sama punya dua pintu masuk: `lambda_handler` (Lambda) dan blok `if __name__ == "__main__":` (laptop, memasang StreamHandler lalu memanggil `lambda_handler({}, None)`). Di Lambda blok `__main__` tidak jalan karena file di-import.
- Di handler hanya `logger.setLevel(INFO)`; runtime Lambda sudah memasang handler log. Jangan `addHandler` di handler (log ganda, bertambah tiap warm start).
- Return value handler tidak menentukan sukses/gagal. Supaya tercatat gagal, handler harus **raise** (`AppleMusicExtractFailedError` kalau `main()` mengembalikan 1). Error lain sudah naik sendiri.
- Deployment package: `pip install -r requirements.txt -t build --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.13`, salin `src/extract.py`, lalu zip **pakai Python**: `python -c "import shutil; shutil.make_archive('lambda', 'zip', 'build')"`. Jangan pakai `Compress-Archive` Windows PowerShell lama: path di zip jadi `\`, dan di Linux itu dianggap bagian nama file → import gagal.
- Runtime Python 3.13, x86_64 (harus cocok dengan `--platform` dan `--python-version`).
- Timeout **8 menit**, bukan 3: skenario terburuk satu region ≈ 3 × 60 detik + backoff ≈ 192 detik, dua region ≈ 384 detik. Run pertama (satu region kena 504 dua kali) sudah 80 detik. Memory 256 MB (run pertama pakai 98 dari 128 MB).
- Biaya: kuota gratis 400.000 GB-detik + 1 juta request per bulan; pipeline ini ~600 GB-detik/bulan.

### Jadwal dan notifikasi
- EventBridge **Scheduler** (bukan EventBridge rules), cron `0 7 * * ? *`, time zone Asia/Jakarta. Kalau time zone tidak tersedia: `0 0 * * ? *` UTC aman karena WIB tidak memakai DST.
- Scheduler memanggil Lambda secara **asinkron**: tidak menerima kabar sukses/gagal. Lambda sendiri mengulang run yang gagal sampai 2 kali (~1 dan ~2 menit kemudian). Jadi 2–3 eksekusi di pagi yang sama bukan bug.
- CloudWatch alarm `Errors >= 1` per 5 menit → SNS `music-chart-alerts` (email). Missing data = good, karena Lambda hanya jalan sekali sehari.
- Alarm berbunyi untuk **setiap** run gagal, termasuk yang kemudian berhasil di retry → kalau email masuk, cek dulu `_SUCCESS` hari itu di S3.

### IAM
- User `music-chart-dev` (untuk laptop) hanya punya policy `music-chart-raw-rw`: `ListBucket` di bucket, `Get/Put/DeleteObject` di `bucket/*` (least privilege).
- `ListBucket` berlaku untuk ARN bucket (tanpa `/*`), aksi objek berlaku untuk `bucket/*`. Kalau tertukar → AccessDenied.
- Lambda memakai IAM role `music-chart-extract-lambda-role` (trust: lambda.amazonaws.com; policy: `music-chart-raw-rw` + `AWSLambdaBasicExecutionRole`), bukan access key. IAM tidak punya region (console selalu "Global"); Lambda, S3, Scheduler, SNS, CloudWatch semuanya di ap-southeast-3.

## Kesalahan yang pernah terjadi

| Kesalahan | Akibat | Pelajaran |
| --- | --- | --- |
| Cek `limit > 100` setelah request | Request salah tetap terkirim dan menunggu 504 ~30 detik | Validasi input sebelum request |
| Satu konstanta `MAX_LIMIT` untuk "jumlah diminta" dan "batas maksimal" | Cek `150 > 150` tidak pernah gagal | Dua konsep berbeda → dua nilai berbeda |
| `return 1` di dalam loop region | Region berikutnya tidak diproses | Kumpulkan kegagalan, putuskan exit code setelah loop |
| `if not gagal: return 1` | Exit code terbalik (sukses dianggap gagal) | Telusuri skenario normal sebelum commit |
| `unlink(_SUCCESS)` di awal fungsi | Rerun gagal membuat snapshot valid dianggap tidak valid | Lihat urutan commit marker di atas |
| `logging.basicConfig` di level modul | Mengubah konfigurasi logging milik file yang meng-import | Konfigurasi hanya di entry point |
| `git add .` dari folder `src/` | File lain ikut ter-stage | Cek `git status` / `git diff --staged` sebelum commit |
| Key S3 dibentuk `"raw" / f"..."` | TypeError (str / str); kalau pakai Path di Windows jadi `\` | Key S3 = string dengan `/` |
| `load_dotenv()` di entry point, client boto3 di level modul | Client dibuat sebelum `.env` terbaca | Urutan eksekusi level modul: baca `.env` sebelum membuat client |
| Zip dibuat `Compress-Archive` | Path `\` di zip, Lambda tidak menemukan library | Zip dengan `shutil.make_archive` |
| Timeout Lambda 3 menit | Run dengan retry bisa terpotong, data hari itu hilang | Hitung skenario terburuk retry sebelum set timeout |
