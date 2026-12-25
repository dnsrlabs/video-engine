# video-engine

Render 2D + Blender 3D menjadi MP4 di GitHub Actions.

## Uji pertama (tanpa pengaturan apa pun)
Actions > **Render Video** > Run workflow > `source: demo`, `mode: preview` > unduh artifact **preview**.

## Proyek private
Settings > Secrets and variables > Actions:
- Secret `PROJECT_REPO_TOKEN`: fine-grained token, hanya repo `video-project`, izin Contents **Read-only**.
- Secret `ARTIFACT_PASSWORD`: kata sandi acak minimal 12 karakter.
- Variable `PROJECT_REPO` (opsional): `akun/repo` jika bukan `<akun>/video-project`.

Jalankan dengan `source: private`. Unduh **hasil-terkunci**, buka `result.7z` dengan ZArchiver.
Jika render gagal, `result.7z` berisi `log.txt`.

Gunakan nama folder netral: isian form terlihat di log publik.

## project.json
Lihat `examples/demo/project.json`. Tiap adegan bertipe `2d` atau `3d`.

- Umum: `duration` dan/atau `audio` (WAV/MP3). Di tingkat atas: `aspect` (`9:16`/`16:9`), `subtitles` (SRT), `audio` (satu file utama, menggantikan audio adegan), `overlay` (script proyek `draw(gambar, detik)`), semuanya opsional.
- `2d`: `background` atau `background_image`, `zoom`, `layers` (`text`, `circle`, `rect`, `image`) dengan `from`/`to` (`x`, `y`, `scale`, `opacity`) serta `start`/`end`.
- `3d`: `model` (GLB, opsional), `model_yaw`, `environment` (`ocean`/`studio`), `camera.from`/`to` = [azimut°, elevasi°, jarak], `lens`.

## Batasan
- Animasi 3D untuk model GLB: kamera dan gerak badan; baling-baling/sendi model tidak digerakkan.
- Final merender 3D pada 720p (1080p) atau 1080p (4K), 15 fps, lalu diskalakan.
- Tiap adegan punya job sendiri (batas 6 jam per job), lalu digabung oleh job `gabung`. Adegan 3D panjang pada 4K masih bisa melewatinya.
- Jika sebuah adegan gagal, unduh artifact `log-N`, atau pakai **Re-run failed jobs**.
- Voice cloning belum ada.
