# Pelaksanaan penjualan WhatsApp Control

Acuan [PRD penjualan](2026-12-19-whatsapp-control-sales-prd.md) §7. Titik awal `f74130f`, pemasangan `5a80cef`. Gunakan worktree Control. Pertahankan API lama, akun, akses, jadwal, profil, data dan jalur Baileys. Jangan ubah Hermes atau plugin lain. Pakai data, penyedia dan transaksi simulasi. Perintah jelas langsung berlaku. Setiap tahap memakai tes pembanding, tes gagal sebelum perbaikan, pemeriksaan regresi, peninjauan dan commit.

### Task 1. Akun dan tujuan

- [ ] Uji A, B, K pada fixture di checks. Tiga penautan bersamaan menyimpan QR yang tepat. Satu akun offline tidak memblokir pengiriman serentak ke akun lain. Pastikan penautan bersamaan dengan identitas sama, unlink dan cleanup tidak merusak sesi. Pertahankan urutan pekerjaan di satu akun, tanda terima, pengiriman berjadwal dan deduplikasi.
- [ ] Di service.py dan cli.py, pisahkan nama tampilan bebas dari ID Baileys stabil. Tampilkan nama pada status, dukung pemilihan dengan nama, penamaan saat pairing dan ganti nama melalui tool tanpa scan ulang. Pertahankan label lama, default tunggal dan identitas saat restart. Gunakan QR per permintaan dengan label yang sesuai. Rapikan contoh di README dan after-install.
- [ ] Di service.py, settings.py dan __init__.py dukung pasangan akun ke daftar chat dalam satu instruksi persona atau kebijakan percakapan. Jika daftar kontak berbeda jangan gabungkan target. Jaga pemakaian lama untuk memilih satu daftar bersama secara eksplisit. Pertahankan akses pemilik, alias LID, kebijakan DM dan grup. Jalankan suite penuh Python dan uji Node bila mengubah bridge.

### Task 2. Katalog, harga, kecocokan

- [ ] Uji C, D, E, H, J dan L. Perluas products.py dan customers.py dengan katalog privat dan bersama, tautan per akun, SKU dan varian, biaya dan harga per akun, garansi dan atribut publik. Pertahankan ID serta minat dan perjanjian yang ada. Cegah kebocoran modal dan data privat.
- [ ] Hubungkan aksi pemilik di __init__.py, settings.py dan service.py. Batalkan atau perbarui jawaban yang menjadi usang di chatbot.py tanpa mengulang efek. Uji perubahan stok 5 ke 0, harga baru, interupsi, kutipan dan produk tak dikenal.

### Task 3. Sumber dinamis

- [ ] Hubungkan permintaan produk sesuai sumber yang dipilih ke kemampuan Hermes. Uji sumber Telegram dengan simulasi antrean, kegagalan, pemeriksaan waktu dan hasil per varian. Sambungkan berkas lokal dan cloud dengan pemetaan atribut, penyegaran langsung dan berkala. Buktikan lewat event DM dan uji tidak ada pembelian.

### Task 4. Pesanan dan pembayaran

- [ ] Uji F dan I. Simpan pesanan dan kebijakan toko, tujuan pembayaran, QRIS dan bukti terpisah. Uji kecocokan transaksi penerima untuk satu pesanan termasuk duplikat, transaksi serupa dan notifikasi terlambat. Jalur gambar pelanggan tidak memberi hak transaksi.

### Task 5. Pembelian dan penyerahan

- [ ] Uji G, persaingan unit terakhir, saldo kurang, jeda, pemulihan debit ambigu dan pengiriman gagal. Hubungkan pemeriksaan ulang dan pembelian pemasok dengan hasil dan tanda terima Control. Buktikan pembayaran, debit, pengiriman dan statistik terpisah per pesanan.

### Task 6. Rilis

- [ ] Bandingkan arsip bersih dan paket terpasang, uji lifecycle Hermes dalam profil terisolasi dengan data simulasi. Catat commit, lingkungan, uji gagal dan berhasil serta batas uji nyata. Perbarui petunjuk penggunaan. Jaga profil aktif tetap utuh.
