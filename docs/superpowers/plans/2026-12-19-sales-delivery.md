# Pelaksanaan penjualan WhatsApp Control

Acuan [PRD penjualan](2026-12-19-whatsapp-control-sales-prd.md) §7. Titik awal `f74130f`, pemasangan `5a80cef`. Gunakan worktree Control. Pertahankan API lama, akun, akses, jadwal, profil, data dan jalur Baileys. Jangan ubah Hermes atau plugin lain. Pakai data, penyedia dan transaksi simulasi. Perintah jelas langsung berlaku. Setiap tahap memakai tes pembanding, tes gagal sebelum perbaikan, pemeriksaan regresi, peninjauan dan commit.

### Task 1. Akun dan tujuan

- [x] Uji A, B, K pada fixture di checks. Tiga penautan bersamaan menyimpan QR yang tepat. Satu akun offline tidak memblokir pengiriman serentak ke akun lain. Pastikan penautan bersamaan dengan identitas sama, unlink dan cleanup tidak merusak sesi. Pertahankan urutan pekerjaan di satu akun, tanda terima, pengiriman berjadwal dan deduplikasi.
- [x] Di service.py dan cli.py, pisahkan nama tampilan bebas dari ID Baileys stabil. Tampilkan nama pada status, dukung pemilihan dengan nama, penamaan saat pairing dan ganti nama melalui tool tanpa scan ulang. Pertahankan label lama, default tunggal dan identitas saat restart. Gunakan QR per permintaan dengan label yang sesuai. Rapikan contoh di README dan after-install.
- [x] Di service.py, settings.py dan __init__.py dukung pasangan akun ke daftar chat dalam satu instruksi persona atau kebijakan percakapan. Jika daftar kontak berbeda jangan gabungkan target. Jaga pemakaian lama untuk memilih satu daftar bersama secara eksplisit. Pertahankan akses pemilik, alias LID, kebijakan DM dan grup. Jalankan suite penuh Python dan uji Node bila mengubah bridge.

### Task 2. Katalog, harga, kecocokan

- [x] Uji C, D, E, H, J dan L. Perluas products.py dan customers.py dengan katalog privat dan bersama, tautan per akun, SKU dan varian, biaya dan harga per akun, garansi dan atribut publik. Pertahankan ID serta minat dan perjanjian yang ada. Cegah kebocoran modal dan data privat.
- [x] Hubungkan aksi pemilik di __init__.py, settings.py dan service.py. Batalkan atau perbarui jawaban yang menjadi usang di chatbot.py tanpa mengulang efek. Uji perubahan stok 5 ke 0, harga baru, interupsi, kutipan dan produk tak dikenal.

### Task 3. Sumber dinamis

- [x] Koreksi jalur Telegram setelah `8b05f57`. Versi lama menguji pemanggilan skrip pemasok oleh plugin. Uji pengganti harus melewati agen utama Hermes sebelum chatbot mendapat data publik dan mengirim satu balasan. Cakupan meliputi kegagalan agen, penjual dan varian yang berbeda, serta ketiadaan hasil pencarian. Pembacaan langsung melalui skrip Telegram di plugin tidak diperbolehkan.
- [x] Hubungkan permintaan produk sesuai sumber yang dipilih ke kemampuan Hermes. Uji sumber Telegram dengan simulasi antrean, kegagalan, pemeriksaan waktu dan hasil per varian. Sambungkan berkas lokal dan cloud dengan pemetaan atribut, penyegaran langsung dan berkala. Buktikan lewat event DM dan uji tidak ada pembelian.

### Task 4. Pesanan dan pembayaran

- [x] Uji F dan I. Simpan pesanan dan kebijakan toko, tujuan pembayaran, QRIS dan bukti terpisah. Uji kecocokan transaksi penerima untuk satu pesanan termasuk duplikat, transaksi serupa dan notifikasi terlambat. Jalur gambar pelanggan tidak memberi hak transaksi.

### Task 5. Pembelian dan penyerahan

- [x] Uji G, persaingan unit terakhir, saldo kurang, jeda, pemulihan debit ambigu dan pengiriman gagal. Hubungkan pemeriksaan ulang dan pembelian pemasok dengan hasil dan tanda terima Control. Buktikan pembayaran, debit, pengiriman dan statistik terpisah per pesanan.

### Task 6. Rilis

- [x] Bandingkan arsip bersih dan paket terpasang, uji lifecycle Hermes dalam profil terisolasi dengan data simulasi. Catat commit, lingkungan, uji gagal dan berhasil serta batas uji nyata. Perbarui petunjuk penggunaan. Jaga profil aktif tetap utuh.

## Kandidat akhir di work/whatsapp-control

**Revisi kode yang diuji** · `4247bea765754cbb070aa2bda3a7885e980fafd4` · 19 Desember 2026 WIB. Seluruh pemeriksaan di bawah lulus dari arsip Git bersih. Tidak ada pemasangan ke profil aktif atau publikasi GitHub dalam pengujian ini.

| Pemeriksaan | Hasil |
| --- | --- |
| Suite kandidat, CPython 3.12.15 dan 3.14.9 | 346/346 pada setiap versi |
| npm ci, npm run check, bridge Node 22.23.5 | 24/24 |
| Seluruh tes lama persis dari `5a80cef` di atas kode kandidat | 228/228 Python per versi dan 22/22 Node |
| Impor API publik Hermes, contoh di panduan dan dua pengujian registri Hermes | Lulus |
| Pemasangan, pembaruan, disable, enable, pin dan pemulihan | 9/9 dengan dua akun simulasi |
| Membuka data dengan versi bergantian | Empat kali buka ulang, tanda terima lama dan pairing tetap dapat dipakai |

### Tinjauan dan uji pemulihan tambahan

- Pada `9aff2f5`, tes yang ditambahkan dalam `53477d2` menunjukkan delapan kegagalan pembelian, empat asersi pencatatan transaksi dan dua kegagalan bridge. Pada `53477d2`, hasil yang ditandai parsial, usang, gagal atau ambigu tidak melunasi pesanan dan tidak menyerahkan produk. Reservasi stok berpindah bersama produk privat yang dijadikan produk bersama. Pengurangan lokal dibedakan dari pembacaan stok absolut. Identitas DM untuk tanda terima perangkat dicocokkan dengan tujuan asli atau alias yang terverifikasi. Pemeriksaan status berhenti jika tool pemasok dicabut. Arsip `708ba9e` dengan pengujian middleware pemilik lulus 344 tes Python per versi, 24 bridge dan sembilan pemeriksaan lifecycle.
- Pada `708ba9e`, dua debit dengan respons hilang, masing-masing dua unit dari stok lima, menyisakan tiga unit setelah rekonsiliasi berurutan. Pada `4247bea`, kedua urutan menghasilkan satu unit. Nomor urut permintaan disimpan sebelum debit. Tidak ada pembelian ulang saat memulihkan hasil.
- Uji tambahan pada `4247bea` menggunakan stok tujuh, tiga pesanan dua unit, ketiga respons debit hilang dan satu restart. Kombinasikan enam urutan penerimaan hasil dengan delapan kemungkinan keberadaan `remaining_stock` pada tiga tanda terima pemasok. Seluruh 48 kombinasi menyisakan satu unit, tiga pembelian dan tiga pengiriman sintetis.

## Bukti per tahap

Pelaksanaan pada 19 Desember 2026 WIB, macOS 27.2.1 arm64, CPython 3.14.9 dan 3.12.15 dari uv, SQLite 3.53.1, Node 22.23.5, npm 10.9.9 dan Baileys 7.0.0-rc14. Revisi pemasangan awal `5a80cef` dan dasar PRD `f74130f` berbeda pada dokumentasi saja. Keduanya lulus 228 tes Python pada masing-masing versi, pemeriksaan sintaks Node dan 22 tes bridge dari arsip Git bersih. Semua pengujian menggunakan data rekaan.

| Tahap dan cakupan | Pembanding dan hasil sebelum perubahan | Kandidat dan hasil |
| --- | --- | --- |
| 1 · A, B, K · [akun](../../../checks/test_accounts.py) | Pada `6bb52fd`, izin dan tiga chatbot paralel bertahan. Lima dari tujuh skenario tambahan gagal, termasuk pasangan tujuan yang berbeda, nama tampilan, tiga QR dan akun lambat. | `fe2b8b3` sampai `b8182a0` lulus 235 tes. Lima kasus pembatalan, alias dan pembersihan berikutnya gagal pada `e9d608d` lalu lulus di `a9a17cb`. Tiga pemeriksaan tambahan gagal sebelum `e96b840`. Keempat belas tes akun lulus setelah perbaikan. |
| 2 · C, D, E, H, J, L · [produk dan harga](../../../checks/test_sales_catalog.py) | Pada `fe2b8b3`, 10 dari 11 gagal atau belum tersedia. Jeda manual saat menyusun jawaban sudah bekerja. | `e9d608d` lulus 246 tes. SKU, varian, harga per akun, penawaran yang berubah, stok nol, peralihan topik, katalog privat serta pemisahan modal dan harga jual tercakup. |
| 3 · [pembaca](../../../checks/test_catalog_sources.py) dan [permintaan dari DM](../../../checks/test_live_catalog.py) | `a9a17cb` lulus 251 tes lama. Modul pembaca belum ada. Enam tes penyegaran langsung gagal. Dua tes tambahan menangkap pergantian sumber saat interval berjalan dan lampiran tanpa teks. | `9a9b605` lulus 263 tes pembaca dan regresi. `e96b840` lulus 273 tes termasuk penyegaran, konflik sumber, menu sibuk, varian parsial, interupsi dan dua harga dari satu hasil stok. |
| 1–3 · [pemeriksaan tambahan](../../../checks/test_catalog_boundaries.py) | Delapan skenario gagal di `e96b840`. Sapaan pendek juga masih mengakses pemasok. Tes lama penonaktifan DM menangkap regresi pada ID internal kontak. | `f242abf` lulus sembilan kasus ini termasuk kutipan iklan DM, koreksi izin LID, stok saat garansi berubah, pembatalan iklan, data usang dan harga tetap. |
| 4 · F, I · [pesanan](../../../checks/test_orders.py), [checkout](../../../checks/test_checkout.py) dan [bukti](../../../checks/test_payment_boundaries.py) | Pada `e96b840`, pemberitahuan “sudah transfer” tetap satu, modul pesanan dan enam alur checkout belum tersedia. Sepuluh kasus tambahan gagal di `cfba083`. Uji bridge lampiran dokumen dan kutipan PDF juga gagal sebelum perubahannya. | `dfc4fc5` lulus 289 tes. `f242abf` lulus 304 tes. `892abc2` lulus 323 tes termasuk dua nominal identik, bukti ganda, waktu lama, transaksi terlambat, perubahan izin, kutipan, penerima dan hasil tool. |
| 5 · G · [pembelian dan pengiriman](../../../checks/test_fulfillment.py) | Delapan dari sembilan skenario awal gagal di `f242abf`. Uji tanda sampai gagal sebelum dukungan bridge ditambahkan. Empat kasus reservasi, pencabutan dan notifikasi gagal di `892abc2`, lima kasus tambahan pemasok gagal di `f2517e4`. | `cfba083` lulus 313 tes. `f2517e4` lulus 327 tes. `ebe0284` lulus 332 tes. `9aff2f5` lulus 334 tes termasuk persaingan stok antar akun, pembuka pengiriman, satu debit, satu penjualan iklan dan pemulihan hasil. |

### Cara mengulang

Gunakan satu direktori sementara per revisi. Dari root repo, isi variabel `REV` dengan commit yang akan diuji. Jalankan suite Python pada kedua versi tersebut.

```sh
OUT="$(mktemp -d)"
git archive "$REV" | tar -x -C "$OUT"
cd "$OUT"
python3.12 -m unittest discover -s checks -v
python3.14 -m unittest discover -s checks -v
npm ci --prefer-offline --no-audit --no-fund
npm run check
node --test checks/test_bridge.mjs
python3.14 checks/check_hermes_api.py "$HOME/.hermes/hermes-agent/hermes_cli/data/plugin_api.json"
```

Untuk regresi persis versi lama, ganti direktori `checks` **di arsip sementara** dengan isi `git archive 5a80cef checks`. Untuk melihat selisih satu perilaku, salin hanya berkas tes terkait dari kandidat ke arsip pembanding sebelumnya beserta fixture yang diperlukan. Jalankan `python -m unittest discover -s checks -p test_accounts.py -v` atau nama berkas terkait. Hasil gagal akibat modul atau aksi yang belum tersedia dipisahkan dari regresi atas perilaku lama di tabel.

## Verifikasi rilis terisolasi

Arsip `9aff2f5` lulus 334 tes pada tiap versi Python dan 22 tes Node. Dengan seluruh direktori `checks` dari instalasi `5a80cef` menggantikan tes kandidat, hasilnya 228 tes Python per versi dan 22 tes Node tanpa perubahan tes lama. Pemeriksaan API publik memakai manifest dari Hermes lokal. Pemeriksaan jalur pemilik tambahan di [test_control_owner_path.py](../../../checks/test_control_owner_path.py) gagal pada `f74130f` di aksi pertama yang belum ada, lalu lulus dengan middleware, hook dan handler terdaftar pada kandidat.

### Instalasi, pembaruan dan pemulihan

Uji dengan CLI Hermes 1.0.6 `bfc3c81caa`, Python 3.14.9, runtime Node 26.12.1 dan Git 2.54.0. Gunakan HOME dan HERMES_HOME baru, remote Git lokal berisi objek commit asli dan dua akun offline sintetis. Sandbox macOS memblokir jaringan dan penulisan di luar direktori sementara. Dependensi berasal dari cache lokal dan dicocokkan dengan lockfile. Izin dependensi Node diberikan melalui prompt standar Hermes.

| Pemeriksaan CLI | Hasil untuk `f242abf`, `9aff2f5`, `708ba9e` dan `4247bea` |
| --- | --- |
| 1–3. Instal dan aktifkan `5a80cef`, nonaktifkan lalu aktifkan lagi | Status sesuai pada `plugins info` dan `plugins list`. Data dua akun identik. |
| 4–6. `plugins update` ke kandidat, nonaktifkan lalu aktifkan lagi | Commit dan berkas cocok dengan arsip. Modul Node bisa dimuat. Data dua akun identik. |
| 7–9. Kembali ke `5a80cef` dengan pin, uji penolakan update pada pin lalu pasang pin kandidat | Pin dan status sesuai. Data dua akun identik pada setiap transisi. |

Pengujian terpisah membuka ulang direktori yang sama menggunakan bridge Baileys simulasi dan kelas Service dari masing-masing revisi. Urutan versi lama → kandidat → versi lama → kandidat mempertahankan pairing sintetis tanpa QR kedua, tanda terima pesan yang sudah ada, izin DM, produk privat, kesepakatan dan jeda. Pesanan yang dibuat pada kandidat pertama tetap tersedia setelah pemulihan kandidat.

### Batas hasil

- **Hermes asli dengan penyedia simulasi.** Profil sementara memuat `PluginManager`, `PluginContext.dispatch_tool` dan registri Hermes. Satu DM sintetis memicu satu pencarian SKU. Model menerima stok 6 dan harga Rp38.000. Modal Rp28.000 tetap privat. Uji kedua menjalankan pencarian pembayaran penerima, pengecekan saldo, satu pembelian simulasi dan satu pengiriman ke DM asal. Menjalankan pemeriksaan berikutnya tidak mengulang debit atau pesan.
- **Contoh panduan.** Contoh JSON di [panduan penjualan](../../penjualan.md) diuji dengan catatan Markdown lokal, respons stok sintetis dan dua DM. Harga Rp36.000 dan Rp31.200 sesuai aturan masing-masing akun. Garansi serta bahan tersedia. Modal dan pemasok tidak masuk ke model tamu.
- **Tanpa layanan nyata.** Pengujian berkas membaca data sintetis lokal. Google Sheets, Drive dan Telegram memakai respons simulasi. Tidak ada login pemasok, verifikasi rekening sungguhan, kontak ke WhatsApp, pembelian, transfer, pengiriman nyata atau perubahan pada profil aktif. Data sintetis yang bertahan belum membuktikan koneksi perangkat produksi.
- **Sebelum pemakaian perdagangan nyata.** Diperlukan sumber transaksi penerima yang bisa dikaitkan dengan ID pesanan atau catatan pemilik, serta tool toko dengan saldo prabayar, pembelian dan pencarian transaksi yang idempoten. Pembaca Telegram yang sudah ditinjau hanya dipakai untuk katalog. Pilihan penyedia dan kondisi sebenarnya perlu diverifikasi secara terpisah.
