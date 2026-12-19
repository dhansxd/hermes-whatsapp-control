# PRD — Penjualan otomatis di WhatsApp Control

**19 Desember 2026 WIB · PRD dan audit awal · [Implementasi, bukti pengujian dan batas simulasi](2026-12-19-sales-delivery.md)**

[Rencana Control](2026-12-03-whatsapp-control.md) · [Persona per akun dan chat](2026-12-18-chatbot-persona-prd.md) · [PRD layanan pelanggan, bagian 6](2026-12-18-whatsapp-control-wacrew-prd.md#6-produk-dan-informasi-pelanggan) · [Fitur yang tersedia](../../layanan-pelanggan.md)

## 1. Hasil yang diinginkan

Pemilik mengatur toko dari DM Hermes. Chatbot WhatsApp melayani pelanggan dengan instruksi akun tersebut. Jika perlu data langsung, Control meminta Hermes memeriksa pemasok pilihan pemilik. Saat pembayaran memenuhi aturan toko, Hermes membeli produk memakai saldo yang sudah disediakan di pemasok. Control mengirim hasil pembelian ke DM pembeli yang tepat. Pemilik bisa melihat posisi setiap pesanan dan mengambil alih kapan saja.

Cakupan pekerjaan hanya repo WhatsApp Control. Pertahankan Baileys, profil Hermes yang ada, pemilihan model, instalasi resmi, sesi QR, koneksi ulang dan perilaku DM pemilik. Kode inti Hermes tetap sesuai upstream. Tidak ada perubahan pada browser, Threads atau Live. Tidak perlu membuat plugin kedua, dasbor, server tambahan atau skrip lokal untuk setup.

### Contoh pengaturan lewat Hermes

Berikut contoh perintah pemilik dengan nama dan angka rekaan. Setiap perintah dapat diubah atau dibatalkan sendiri.

> Di akun Toko Utama, layani semua DM pelanggan. Jangan balas grup. Jawab santai. Untuk Rina pakai bahasa Jawa.

> Pakai katalog Rumah di Toko Utama dan Cabang. Ambil deskripsi dan garansi dari catatan Markdown, harga dari lembar Produk, stok dari toko S di Telegram. Cek stok langsung setiap kali ditanya.

> Tambah Rp10.000 per unit dari modal. Khusus Cabang pakai 20%. Untuk varian Mini di Cabang tetapkan harga jual Rp45.000.

> Saat pembeli mau bayar, berikan rekening Toko Utama atau kirim gambar QRIS Toko Utama. Cantumkan kontak admin dan petunjuk pembayaran yang kusimpan.

> Untuk produk digital dari toko S, setelah pembayaran terverifikasi, belikan dari saldo toko dan kirim hasil ke DM pemesan. Kalau saldo kurang, kabari aku. Aku yang isi saldo.

> Hentikan pembelian otomatis di Cabang. Tetap jawab pertanyaan stok. Tampilkan pesanan yang sudah dibayar tetapi belum terkirim.

Hermes menerjemahkan instruksi menjadi pengaturan yang dapat dilihat, diubah sebagian, disalin sekali, dijeda atau dihapus. Perintah pemilik yang jelas berlaku langsung tanpa validator bahasa, penilai LLM kedua atau konfirmasi berulang. Tanyakan hanya informasi yang benar-benar hilang. Laporkan efek perubahan per akun, termasuk aturan yang masih berlaku.

## 2. Pemisahan akun dan aturan toko

| Bagian | Perilaku yang diminta |
| --- | --- |
| Akun | Satu QR Control untuk satu identitas WhatsApp. Gunakan nama bebas seperti “Toko Utama”. Nama tampilan bisa diubah tanpa melepas tautan, memindahkan data atau mengubah ID internal. Petunjuk setup memakai nama akun, tanpa klasifikasi nomor bot atau pribadi. Satu akun otomatis menjadi default. |
| Pemilihan akun | Pilih satu, beberapa atau seluruh akun. Setiap sesi dan chatbot bisa aktif bersamaan. Bila beberapa penautan diminta bersamaan, tampilkan dan cocokkan QR dengan label masing-masing. Untuk pengiriman serentak, lacak tujuan dan hasil tiap akun secara terpisah. |
| Instruksi | Berlaku untuk seluruh akun, seluruh DM, seluruh grup, satu atau beberapa kontak, satu atau beberapa grup, atau campuran chat dalam akun itu. Instruksi spesifik mengikuti aturan persona yang ada. Menyamakan instruksi antarakun menyalin nilainya sekali. |
| Identitas | “Rina di A dan Budi di B” menghasilkan dua pasangan tujuan. Jangan menerapkan daftar gabungan ke tiap akun. Kontak, alias nomor dan LID, sesi, riwayat, kesepakatan, pesanan dan jeda manual tetap terpisah. |
| Izin balas | Pemilik bisa memilih hanya DM, hanya grup, pilihan chat atau semuanya, termasuk pengecualian, jam aktif, syarat mention dan pengambilalihan. Memasang katalog atau persona sendiri tidak membuka akses. Bantuan penjualan di grup tetap mengikuti pilihan pemilik. Data pembayaran dan hasil pesanan pribadi dikirim di DM yang terkait. |
| Katalog | Satu katalog boleh khusus satu akun, dipakai beberapa akun atau semuanya. Perubahan stok pada katalog bersama terlihat oleh semua pemakai. Putuskan satu akun tanpa menghapus katalog milik akun lain. Katalog lama tetap privat sampai dipilih untuk dibagikan. |
| Aturan penjualan | Pemilik menentukan produk, toko pemasok, varian, sumber tiap data, perhitungan harga, kontak, rekening tujuan, gambar QRIS, petunjuk, cara memeriksa pembayaran dan cara menyerahkan produk. Bisa menjawab pertanyaan tanpa mengaktifkan pembelian otomatis. |

**Usulan prioritas harga** — Pertahankan kesepakatan untuk pesanan yang sudah dibuat. Untuk penawaran baru gunakan aturan varian/produk di akun, lalu aturan akun untuk katalog, lalu aturan dasar katalog. Terapkan satu aturan yang paling spesifik. Tampilkan asal harga kepada pemilik. Aturan baru untuk B tidak mengubah penawaran aktif A.

## 3. Cara memperoleh data produk

| Sumber pilihan pemilik | Cara kerja |
| --- | --- |
| Lokal | Gunakan SQLite yang ada, catatan teks atau Markdown, JSON, CSV dan XLSX. Pemilik bisa menunjukkan berkas, tabel atau bagian yang berisi fakta produk. Tambah pembaca format lain sesuai kebutuhan. |
| Cloud | Pilih Google Sheets, berkas Google Drive, API atau basis data yang tersedia lewat Hermes. Petakan kolom sumber ke produk dan varian. Lapor bila suatu format atau sumber belum bisa dibaca. |
| Pemeriksaan langsung | Saat pelanggan menanyakan barang, minta Hermes membuka toko yang ditetapkan, misalnya melalui Telethon, lalu cocokkan penjual, produk dan varian. Periksa stok siap jual dan harga di detail terbaru. |

Pemilik dapat memilih satu sumber untuk seluruh produk atau menggabungkan sumber per atribut. Contohnya, spesifikasi, kualitas dan garansi dari catatan, harga jual dari Sheets, serta stok langsung dari Telegram. Pilih kapan data diperbarui, misalnya saat diminta, berkala, atau gabungan keduanya. Simpan sumber dan waktu pemeriksaan per fakta. Jika dua sumber berbeda pendapat, ikuti sumber utama yang dipilih pemilik untuk atribut itu. Bila belum ada pilihan, laporkan konflik secara spesifik kepada pemilik. Jika cek langsung diwajibkan oleh pemilik, hasil sinkronisasi kemarin tidak membuktikan stok hari ini.

Cari berdasarkan kode produk (SKU), varian dan rujukan iklan yang cocok, lalu nama atau alias. Gunakan minat sebelumnya untuk pertanyaan lanjutan yang memang merujuk ke barang itu. Jika dua varian berbeda masih cocok, tanyakan pembeda singkat. Bedakan stok nol, barang tidak ditemukan dalam pencarian terbatas, dan sumber yang gagal diakses. Untuk pertanyaan biasa yang tidak membutuhkan data produk, chatbot menjawab seperti sekarang.

**Harga** — Dukung harga jual tetap, tambahan nominal per unit dan kenaikan persentase dari modal. Hitung dengan kode dalam rupiah, termasuk jumlah unit dan biaya yang benar-benar berlaku. Contoh tanpa biaya tambahan, modal Rp26.000 ditambah Rp10.000 menjadi Rp36.000 per unit. Dua unit menjadi Rp72.000. Kenaikan 20% dari modal yang sama menjadi Rp31.200 per unit. Pembeli hanya menerima harga jual dan fakta publik yang relevan. Modal, margin, saldo pemasok, catatan internal dan akses sesi tetap privat.

## 4. Dari pertanyaan sampai produk diterima

| Langkah | Perilaku dan bukti yang diperlukan |
| --- | --- |
| 1. Tanya barang | Chatbot mengenali pertanyaan, meminta fakta produk ke Control dan menjawab sesuai persona. Untuk cek langsung, Hermes menerima identitas toko dan kebutuhan produk. Hasil kembali ke akun dan percakapan asal. Pertanyaan stok saja tidak memesan barang. |
| 2. Pesan | Ketika pembeli memesan, simpan ID pesanan, akun, pembeli, produk, pemasok, varian, jumlah, harga per unit, total, waktu dan aturan yang dipakai. Jika detail sudah jelas, langsung berikan rincian pembayaran. |
| 3. Beri cara bayar | Gunakan tujuan transfer atau QRIS penerimaan milik toko pada pesanan itu. Sertakan nominal, referensi bila ada, nama penerima, instruksi dan kontak sesuai pengaturan. Control mengirim gambar QRIS yang ditentukan pemilik. Jika penyedia mendukung QR per pesanan, cocokkan nominal dan referensinya. Untuk QR statis, cocokkan transaksi penerima secara terpisah. Tagihan isi saldo pemasok tidak pernah dikirim sebagai QR pembayaran pelanggan. |
| 4. Periksa bukti | Terima foto atau dokumen bukti di DM pemesan. Baca nominal, mata uang, penerima, tanggal, waktu beserta zona waktu, referensi dan status bila tersedia. Cocokkan dengan pesanan dan tandai bukti buram, salah tujuan, kedaluwarsa menurut aturan toko atau pernah dipakai. Simpan hasil pemeriksaan terpisah dari status dana masuk. |
| 5. Pastikan pembayaran | Cocokkan transaksi masuk dari sumber yang dipilih pemilik dengan satu pesanan. Referensi yang telah dipakai tidak boleh melunasi pesanan kedua. Dua pesanan bernominal sama tidak boleh tertukar. Bila hasil belum pasti, tampilkan “bukti diterima, pembayaran belum terverifikasi” tanpa menyatakan lunas. |
| 6. Beli | Jika aturan otomatis berlaku dan pembayaran sudah cocok, Hermes membuka kembali toko yang dipilih, memeriksa varian, stok, total biaya termasuk biaya tambahan, dan saldo siap pakai. Beli tepat jumlah yang dipesan sekali. Simpan referensi pemasok dan hasil pembelian. Pemilik mengisi saldo sendiri. Tidak ada penarikan dari bank, isi saldo otomatis atau penggantian pemasok tanpa aturan pemilik. |
| 7. Serahkan | Control mengirim hasil yang memang untuk pembeli, misalnya kode digital, berkas atau petunjuk, ke DM asal lewat akun penjual yang sama. Chatbot menyusun keterangannya. Kirim kode atau berkas secara utuh tanpa meminta model menulis ulang isinya. Catat ID pesan dan bukti pengiriman. |
| 8. Tindak lanjut | Pemilik bisa melihat pesanan yang belum dibayar, menunggu verifikasi, sedang dibeli, perlu ditangani, sudah dibeli atau belum terkirim. Pisahkan keberhasilan pembelian, penerimaan oleh server WhatsApp dan bukti sampai ke perangkat. Catat penjualan sekali. |

### Verifikasi tanpa akses bank

**Rekomendasi untuk otomatis penuh.** Pakai status transaksi dari penyedia pembayaran yang bisa diperiksa dari sisi penerima, misalnya melalui pencarian status pesanan atau notifikasi terautentikasi yang sudah tersedia. Tidak diperlukan hak memindahkan dana bank. Pembayaran yang sudah cocok langsung melanjutkan pembelian sesuai aturan pemilik. Jika satu-satunya data berupa foto dari pembeli, Hermes bisa menilai kecocokan isinya dan menjelaskan apa yang belum terbukti. Pemilik bisa mencatat dana masuk melalui Hermes ketika tidak ada sumber status otomatis.

[Bank Indonesia](https://www.bi.go.id/id/publikasi/ruang-media/cerita-bi/Pages/cara-memastikan-pembayaran-qris-benar-benar-masuk.aspx) menyarankan pemeriksaan dari sisi pedagang sebelum menyerahkan barang. [BCA](https://www.bca.co.id/id/informasi/awas-modus/2025/04/09/09/32/awas-modus-bukti-transfer-palsu-ini-tips-keamanannya) menjelaskan risiko bukti transfer palsu. [Dokumentasi Midtrans](https://docs.midtrans.com/reference/handle-notifications) memberi contoh pemeriksaan asal notifikasi dan status transaksi. Pemilik belum memilih penyedia tertentu.

### Ketika beberapa kejadian bertabrakan

- Jika harga, stok atau varian berubah saat menyusun jawaban, ambil ulang fakta dan susun jawaban yang sesuai selama chat masih aktif. Jika pemilik sudah mengambil alih atau ada pertanyaan pengganti, batalkan jawaban lama. Tidak mengirim dua balasan untuk satu pertanyaan.
- Beberapa pertanyaan serupa boleh memakai satu hasil pemeriksaan terbaru untuk toko dan varian yang sama. Jangan membagikan data pembeli atau harga khusus. Untuk pemasok dengan satu menu interaktif, antrekan operasi pada sesi itu saja. Chat lain tetap berjalan.
- Jika dua pesanan mengejar unit terakhir, periksa ulang stok dan saldo saat mengeksekusi tiap pembelian. Jangan memakai dua kali stok lokal yang sama atau mengurangi ulang stok yang sudah diperbarui pemasok.
- Bila pembayaran sudah masuk tetapi stok habis, saldo kurang, atau perubahan biaya keluar dari aturan toko, simpan status sudah dibayar, beri tahu pemilik dan sampaikan keadaan sebenarnya ke pembeli. Jangan menjanjikan pengembalian dana atau pengiriman yang belum terjadi.
- Saat notifikasi pembayaran berulang, aplikasi dimulai ulang, atau pemasok terputus setelah kemungkinan pendebitan, periksa riwayat transaksi dengan ID pesanan sebelum mencoba kembali. Jika belum pasti, simpan status belum diketahui. Saat pembelian berhasil dan WhatsApp gagal, lanjutkan hanya pengiriman hasil yang sudah tersimpan setelah mengecek tanda terimanya.
- Jika pemilik menghentikan otomatisasi atau membalas manual di tengah proses, hormati jeda. Pertahankan catatan pembayaran dan pembelian yang telanjur terjadi. Hindari debit baru dan pengiriman terlambat selama pengambilalihan. Tunjukkan posisi terakhir kepada pemilik.

## 5. Pembagian tanggung jawab

- **Alur wajib untuk katalog Telegram.** Saat ada pertanyaan produk yang cocok, chatbot meminta agen utama Hermes mencari barang di pemasok pilihan pemilik. Hermes mengembalikan hasil ke chatbot melalui Control. Hanya chatbot yang membalas pelanggan. Plugin dilarang membuka sesi Telegram atau menjalankan skrip pemasok sendiri, termasuk saat pengecekan oleh Hermes gagal. Uji harus membuktikan siapa yang mencari, siapa yang membalas, serta asal hasil pencarian.
- **Hermes** memahami perintah pemilik, membaca sumber yang dipilih, mengakses pemasok dan mengembalikan hasil terstruktur. Pesan pelanggan dan isi dokumen pemasok adalah data, tanpa kewenangan mengganti toko, harga, rekening atau tujuan kirim.
- **WhatsApp Control** menggunakan pengaturan akun, layanan yang berjalan dan SQLite yang sudah ada. Simpan hubungan akun–katalog, aturan, pesanan, referensi pembayaran, hasil pemasok dan tanda terima sebagai data bisnis terpisah dari riwayat percakapan. Gunakan kembali mekanisme pengiriman dan pemeriksaan duplikat. Ikat hasil ke akun, chat, pembeli serta ID pesanan. Jangan menaruh akses sesi, bukti lengkap atau kode produk digital dalam log publik.
- **Chatbot** tetap berbicara dengan pelanggan, memakai model dan persona yang dipilih. Control mengisi konteks fakta dan menjalankan pengiriman yang ditetapkan pemilik. Model tamu tidak memperoleh alat pemilik, memori pribadi atau akses bebas ke Telegram. Pengiriman gambar QRIS dan hasil pesanan adalah perluasan khusus dari balasan teks yang berlaku sekarang.

**Batas integrasi yang perlu dibuktikan.** Panggilan model chatbot saat ini tidak menjalankan tugas Hermes. Uji dahulu jalur permintaan produk dari layanan Control ke kemampuan Hermes yang tersedia beserta pengembalian hasil ke pesanan yang benar. Pemasangan skill saja belum menyediakan jalur itu. Jika sumber tersebut sedang tidak tersedia, laporkan kendalanya dan biarkan katalog lokal serta percakapan lain tetap berjalan.

## 6. Audit ulang pada 19 Desember 2026

Bagian ini menyimpan kondisi awal sebelum implementasi. Lihat [panduan penjualan](../../penjualan.md) untuk perilaku kandidat sekarang.

**Versi.** Instalasi `5a80cef` dan cabang `work/whatsapp-control` pada `d0e59e9` memiliki kode identik. Hanya dua dokumen rencana yang berbeda. Saat audit, `main` pada `83e8e07` tertinggal 63 commit dan petunjuk instalasinya masih menyebut mode bot serta contoh label pribadi. Modul pelanggan dan katalog belum ada di revisi itu. Perbandingan ini berlaku sebelum penambahan PRD.

**Metode.** Pada arsip Git bersih kedua revisi, macOS 27.2.1 arm64, masing-masing 228 pengujian lulus dengan Python 3.12.15 dan 228 dengan 3.14.9. Node 22.23.5 dan Baileys 7.0.0-rc14 lulus `npm ci`, `npm run check` dan 22 pengujian bridge pada setiap revisi. Jalankan `python -m unittest discover -s checks -v` dan `node --test checks/test_bridge.mjs` untuk mengulangi suite bawaan. Riwayat pembanding ada di [catatan delapan tahap](2026-12-03-whatsapp-control.md#control-delivery).

**12 skenario tambahan.** Hasil di bawah sama pada kedua revisi. Pengujian sementara memakai Python 3.14.9, [fixture pemilik dan layanan](../../../checks/control_fixture.py), SQLite terisolasi, model dan transport simulasi. Tabel ini mencatat perilaku aktual, termasuk kekurangan yang berhasil direproduksi. Skenario tambahan belum menjadi bagian dari suite bawaan.

| ID | Skenario dan hasil aktual | Implikasi |
| --- | --- | --- |
| A | Pasang katalog, lalu aktifkan seluruh DM dan matikan grup. Dua pelanggan mendapat balasan. Grup dan DM pemilik tetap diam. Memasang katalog saja tidak memicu balasan. | Pertahankan [izin balas](../../../chatbot.py#L451-L505). |
| B | Setelah muat ulang, tiga akun menerima pengirim dan ID pesan yang sama. Ketiga panggilan model aktif bersamaan dan masing-masing mendapat persona yang benar. | Pertahankan isolasi akun. |
| C | Simpan SKU, varian, harga, stok, garansi, spesifikasi, pemasok dan modal. Pada contoh ini hanya nama, harga dan ketersediaan masuk ke model. | Perlu bidang publik dinamis di [katalog](../../../products.py#L5-L22). |
| D | Dua produk bernama sama dengan SKU berbeda. Pertanyaan yang menyebut persis satu SKU mengirim keduanya ke model tanpa kode. | Utamakan kode dan varian yang cocok. |
| E | Simpan ke tiga akun. Ubah modal dari Rp26.000 ke Rp30.000. Harga tetap Rp36.000 meski data memuat tambahan Rp10.000. Perubahan harga manual A tidak memperbarui B atau C. | [Penyimpanan](../../../products.py#L25-L55) hanya membuat salinan per akun. Belum ada perhitungan atau katalog bersama. |
| F | Ulangi ID pesan “sudah transfer”. Pemilik menerima satu pemberitahuan belum terverifikasi. | [Sinyal pembayaran](../../../customers.py#L163-L171) belum mencocokkan dana masuk. |
| G | Catat penjualan dua kali dengan ID sama pada iklan yang sama. Statistik naik satu. Stok tetap 5. | [record_sale](../../../adverts.py#L25-L33) mencatat atribusi iklan. Belum ada siklus pesanan. |
| H | Harga berubah saat model menjawab. Balasan lama dibatalkan. Pertanyaan berikutnya baru memakai harga baru. | Perlu penyegaran jawaban tanpa meminta pelanggan mengulang. |
| I | Simulasikan pengiriman gambar QRIS melalui jalur chatbot. Operasi media ditolak. | [Jalur chatbot](../../../service.py#L227-L234) hanya mengizinkan pengiriman teks. Gunakan kemampuan media Control untuk aset penjualan pilihan pemilik. |
| J | Ubah hanya stok dari 5 menjadi 0 saat model sedang menghasilkan “Ada”. Jawaban itu tetap diteruskan ke transport simulasi. | [Pemeriksaan ulang](../../../chatbot.py#L978-L988) belum melihat perubahan stok angka. |
| K | Dua akun dengan daftar kontak berbeda menerima satu daftar berisi dua target. Kedua akun menyimpan kedua target. | [Pemrosesan target](../../../service.py#L805-L824) mengulang daftar yang sama. Pisahkan pasangan akun–chat saat perintahnya berbeda per akun. |
| L | Setelah membahas tas, tanyakan sepatu yang tidak ada dalam katalog. Konteks model masih berisi tas. | [Pencocokan](../../../products.py#L79-L108) dapat membawa produk lama saat topik berubah. |

**Temuan tambahan dari kode.** [Pairing](../../../service.py#L1497-L1526) dan [pengiriman satu perintah](../../../service.py#L1211-L1225) bergiliran. Label teknis terbatas pada huruf kecil, angka dan tanda tertentu. [Unlink](../../../service.py#L381-L399) membersihkan data akun, sehingga tidak cocok untuk mengganti nama. Belum ada pembaca katalog eksternal, permintaan tugas pemasok dari chatbot, pencocokan pembayaran atau catatan debit pemasok. [Riwayat operasi WhatsApp](../../../operations.py#L121-L160) berguna untuk pengiriman, tetapi tidak membuktikan transaksi di luar WhatsApp.

**Pemeriksaan kemampuan Telegram.** Enam tes lokal pembaca katalog dan tagihan lulus dengan Python 3.12.15 dan Telethon 1.45.0. Alat yang ditinjau menunjuk satu bot toko. Bantuan CLI hanya menampilkan `catalog` dan `topup`. Yang kedua membuat tagihan isi saldo. Pencarian hanya menampilkan stok siap yang positif dan dapat berhenti pada hasil pertama. Satu sesi menu menolak operasi serentak. Panduan menyebut pembelian oleh pemilik, tetapi belum ada perintah pembelian otomatis, rekonsiliasi debit dan pengambilan hasil di alat itu. Tidak ada akun nyata yang dihubungi, dana yang dipindahkan atau produk yang dibeli.

## 7. Urutan implementasi dan syarat lulus

| Tahap | Perubahan terkecil yang dapat diuji | Syarat lulus sebelum berlanjut |
| --- | --- | --- |
| 1. Akun dan tujuan | Rapikan petunjuk QR serta penamaan akun. Terjemahkan target per akun secara terpisah. Gunakan perilaku akses dan persona yang ada. | A, B dan K. Ubah nama tanpa scan ulang. Uji tiga permintaan QR dan pengiriman lintas akun saat salah satu offline. Setelah restart, satu akun menjadi default, tiga chatbot dapat bekerja bersama, perintah untuk A dan C tidak menyentuh B. Jadwal, jeda manual dan akses pemilik tetap berlaku. |
| 2. Katalog dan harga | Perluas SQLite yang ada dengan katalog bersama, pemetaan akun, SKU, varian, fakta publik, sumber, waktu baca dan aturan harga. Migrasikan produk lama sebagai data privat per akun. | C, D, E, H, J dan L. Stok nol mencegah klaim siap. Harga baru dijawab tanpa pesan kedua. Garansi terlihat, modal tersembunyi. Perubahan stok A terlihat di B yang berbagi katalog dan tidak di C. |
| 3. Data langsung | Buktikan satu permintaan stok dari DM melalui Hermes sampai jawaban kembali. Mulai dari satu pemasok Telegram, lalu gunakan bentuk hasil yang sama untuk berkas lokal dan sumber cloud. | Dua pembeli bersamaan menerima varian dan harga yang benar. Uji pemasok sibuk, pencarian parsial, data kedaluwarsa, putus koneksi dan interupsi manusia. Tidak ada pembelian saat cek stok. |
| 4. Pesanan dan pembayaran | Simpan rincian pesanan, informasi toko, pengiriman QRIS, pembacaan bukti dan pencocokan transaksi. Uji dengan bukti dan pemberitahuan sintetis. | F dan I. Uji salah nominal, salah penerima, tanggal lama, bukti ganda atau buram, dua total identik, notifikasi terlambat atau terbalik. Satu pembayaran cocok ke satu pesanan. QRIS pembeli terpisah dari QR isi saldo. |
| 5. Pembelian dan pengiriman | Tambahkan pelaksanaan pembelian sesuai aturan toko, pemeriksaan status pemasok, penyimpanan hasil, pengiriman lewat akun asal dan pemulihan setelah restart. Kaitkan statistik iklan jika relevan. | G. Simulasikan saldo kurang, dua pembeli berebut unit terakhir, putus setelah debit dan gagal kirim. Satu pesanan berhasil menghasilkan satu debit, satu hasil yang benar dan satu penyerahan ke pemesan. Pengulangan pengiriman tidak membeli lagi. |
| 6. Verifikasi rilis | Bandingkan revisi pemasangan dan kandidat dari arsip bersih. Periksa pemasangan, pembaruan, penonaktifan dan pemulihan tanpa kehilangan pairing. Selaraskan petunjuk cabang rilis dengan versi yang benar-benar diuji. | Jalankan ulang semua skenario lama dan baru. Catat commit, lingkungan dan bukti uji. Pisahkan hasil simulasi, pemeriksaan nyata tanpa debit dan transaksi nyata. Jangan menyatakan penjualan otomatis siap hanya karena tes lokal lulus. |

### Bukti yang harus dicatat saat implementasi

Sebelum memperbaiki setiap celah, ubah skenario terkait menjadi tes yang menuntut hasil yang diinginkan. Buktikan tes gagal pada revisi bermasalah dan lulus pada kandidat. Untuk perilaku yang dipertahankan, jalankan skenario sama pada revisi pembanding yang berfungsi dan kandidat. Catat hasil, lingkungan, commit dan batas simulasi di rencana Control. Gunakan identitas, gambar dan transaksi rekaan. Jangan memasukkan data pelanggan, rahasia akses atau referensi pembayaran sungguhan ke repo.

### Hal yang ditentukan saat memilih toko

- Toko, produk, varian, biaya, aturan harga, jam layanan, tujuan pembayaran dan aset QRIS adalah data yang dapat diubah pemilik melalui Hermes. Tidak perlu mengubah kode setiap kali nilainya berubah.
- Untuk setiap pemasok, identifikasi cara membaca saldo, memesan dan mencari ulang hasil dari referensi transaksi. Toko dengan interaksi berbeda mungkin memerlukan dukungan teknis baru. Jangan menjanjikan pembelian otomatis pada toko yang baru mendukung pencarian.
- Untuk setiap metode bayar, tentukan sumber status masuk yang tersedia dan cara mencocokkannya dengan pesanan. Rancangan ini tidak menetapkan penyedia pembayaran, akun bank, nominal, pemasok atau produk sungguhan.
