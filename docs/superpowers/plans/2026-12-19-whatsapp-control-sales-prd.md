# PRD — Penjualan otomatis di WhatsApp Control

**19 Desember 2026 WIB · PRD dan audit awal · [Implementasi, bukti pengujian dan batas simulasi](2026-12-19-sales-delivery.md)**

**Revisi 19 Desember 2026 · Perilaku yang diminta, belum dirilis.** Cakupan revisi mencakup penerima balasan, pemisahan Hermes dan chatbot, informasi produk, transaksi lewat Dyra serta pembaruan data. Lihat [audit dan rencana perombakan](2026-12-19-sales-delivery.md#audit-perombakan) untuk membedakan perilaku `f35304e` dari target. Bagian 6 menyimpan audit historis.

[Rencana Control](2026-12-03-whatsapp-control.md) · [Persona per akun dan chat](2026-12-18-chatbot-persona-prd.md) · [PRD layanan pelanggan, bagian 6](2026-12-18-whatsapp-control-wacrew-prd.md#6-produk-dan-informasi-pelanggan) · [Fitur yang tersedia](../../layanan-pelanggan.md)

## 1. Hasil yang diinginkan

Pemilik mengatur layanan dan logika bisnis dengan bahasa biasa dari sesi Hermes yang memiliki akses ke WhatsApp Control. Percakapan yang dilayani Hermes bawaan tetap di sana. Chatbot melayani pelanggan yang dipilih, memberi informasi, dan meneruskan permintaan pembelian serta bukti pembayaran ke agen utama Hermes (Dyra). **Akses langsung hanya untuk informasi publik. Dyra memproses setiap pembelian**, termasuk ketika produk sudah tersedia secara lokal. Setelah Dyra menetapkan pesanan lunas dan menyediakan hasilnya, chatbot meneruskan hasil itu lewat Control kepada pemesan. Pemilik bisa melihat posisi pesanan dan mengambil alih kapan saja.

Cakupan pekerjaan hanya repo WhatsApp Control. Pertahankan Baileys, profil Hermes yang ada, pemilihan model, instalasi resmi, sesi QR, koneksi ulang dan perilaku DM pemilik. Kode inti Hermes tetap sesuai upstream. Tidak ada perubahan pada browser, Threads atau Live. Tidak perlu membuat plugin kedua, dasbor, server tambahan atau skrip lokal untuk setup.

### Contoh pengaturan lewat Hermes

Berikut contoh perintah pemilik dengan nama dan angka rekaan. Setiap perintah dapat diubah atau dibatalkan sendiri.

> Di akun Toko Utama, layani semua DM pelanggan. Jangan balas grup. Jawab santai. Untuk Rina pakai bahasa Jawa.

> Balas semua DM di Toko Utama kecuali nomor +62 8xx xxxx xxxx. Nomor langgananku itu belum kusimpan. Biarkan aturan grup tetap seperti sekarang.

> Layani semua DM, termasuk nomor baru, kecuali Rina dan Budi. Pakai bahasa santai untuk pelanggan lama yang kupilih.

> Layani semua grup kecuali Keluarga. Di grup Pelanggan, gunakan bahasa formal saat akun toko di-mention.

> Pakai katalog Rumah di Toko Utama dan Cabang. Chatbot boleh langsung membaca garansi dari catatan dan harga dari lembar Produk. Kalau ada yang tanya stok, tunggu Dyra mengecek situs gudang.

> Mulai sekarang, ambil stok dari lembar Produk yang sama. Chatbot boleh langsung menjawab. Biarkan pengaturan harga dan garansi seperti semula.

> Untuk produk digital, minta Dyra cek stok di BWR Shop lewat Telegram setiap kali ada yang bertanya. Tetap pakai aturan harga jual masing-masing akun.

> Untuk Produk A, gunakan catatanku di chat kita. Stok tinggal tiga. Aku memberikan garansi toko satu bulan. Jangan ubah stok sampai ada kabar dariku.

> Sekarang baca stok dari daftar gudang. Begitu barang terjual, Dyra kurangi jumlah terjual di daftar itu. Harga tetap aku yang mengatur.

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
| Instruksi | Instruksi global mencakup seluruh DM dan grup pada satu akun. Pemilik juga bisa memilih semua DM, semua grup, satu atau beberapa nomor, satu atau beberapa grup, atau gabungannya. Ikuti [cakupan dan prioritas persona](2026-12-18-chatbot-persona-prd.md#cakupan-yang-diminta). Menyamakan instruksi antarakun menyalin nilainya sekali. |
| Identitas | “Rina di A dan Budi di B” menghasilkan dua pasangan tujuan. Jangan menerapkan daftar gabungan ke tiap akun. Kontak, alias nomor dan LID, sesi, riwayat, kesepakatan, pesanan dan jeda manual tetap terpisah. |
| Izin balas | Pemilik bisa memilih hanya DM, hanya grup, pilihan chat atau semuanya, termasuk pengecualian, jam aktif dan pengambilalihan. Setiap balasan otomatis grup memerlukan mention akun yang bersangkutan. Memasang katalog atau persona sendiri tidak membuka akses. Bantuan penjualan di grup tetap mengikuti pilihan pemilik. Data pembayaran dan hasil pesanan pribadi dikirim di DM yang terkait. |
| Katalog | Satu katalog boleh khusus satu akun, dipakai beberapa akun atau semuanya. Perubahan stok pada katalog bersama terlihat oleh semua pemakai. Putuskan satu akun tanpa menghapus katalog milik akun lain. Katalog lama tetap privat sampai dipilih untuk dibagikan. |
| Aturan penjualan | Pemilik menentukan produk, toko pemasok, varian, sumber tiap data, perhitungan harga, kontak, rekening tujuan, gambar QRIS, petunjuk, cara memeriksa pembayaran dan cara menyerahkan produk. Bisa menjawab pertanyaan tanpa mengaktifkan pembelian otomatis. |

### 2.1 Siapa yang menjawab

Tentukan penerima sebelum chatbot menandai pesan dibaca, menunjukkan sedang mengetik, memanggil model, mengakses produk atau memproses pesanan. Periksa lagi saat menunggu hasil dan sebelum mengirim. Satu pesan hanya memiliki satu penjawab. Izin balas mengikuti pilihan pemilik. Model tidak menilai apakah sebuah pesan yang sudah memenuhi aturan layak dibalas.

| Situasi | Hasil yang diminta |
| --- | --- |
| Akun Control juga dipakai WhatsApp bawaan Hermes | Kenali akun penerima dari identitas WhatsApp pada profil yang sama. Untuk DM dari setiap pengirim yang diizinkan menghubungi Hermes langsung, serahkan percakapan sepenuhnya ke Hermes. Berlaku untuk nomor pertama, kedua dan seterusnya, termasuk saat chatbot dibuka untuk semua DM. |
| Nomor diizinkan atau dicabut di Hermes | Gunakan kebijakan efektif terbaru. Pemilik tidak perlu menyalin daftar ke Control. Pemberian akses menghentikan balasan chatbot yang belum terkirim. Pencabutan membuat pesan baru mengikuti aturan Control yang berlaku, tanpa memutar ulang pesan lama. Izin berbicara ke Hermes tidak memberi hak mengatur Control. |
| Akun WhatsApp lain atau profil lain | Jangan menerapkan daftar akses bot pertama ke semua akun. Pertahankan perlindungan pemilik Control, identitas akun sendiri, pesan keluar dan sesama akun tertaut. Nomor tamu yang berbicara dengan toko lain mengikuti aturan toko itu. |
| Grup | Pisahkan hak DM dari izin grup. Jika Hermes bawaan menangani pesan grup yang sama, Control diam. Jika grup Hermes mati, gunakan aturan grup Control. Tetap hormati pengecualian pemilik dan anggota yang berlaku. |

Gunakan identitas nomor, JID (alamat WhatsApp) dan LID (ID alternatif WhatsApp) dari akun yang benar. Saat pesan pertama hanya membawa LID, periksa pemetaan yang tersedia sebelum menilai pengecualian. Perubahan pemilik LID tidak memindahkan izin atau riwayat orang lama. Nama kontak, label sesi dan status tersimpan tidak menentukan kepemilikan. Pemisahan penjawab tidak mengubah pemilik tool WhatsApp yang sudah dikonfigurasi. Jangan ubah otorisasi, pairing, respons kepada pengirim tak dikenal atau pengaturan grup Hermes. Control tidak mengirim kode pairing. Jika Hermes sendiri dikonfigurasi membalas semua orang atau menawarkan pairing, laporkan potensi tumpang tindih kepada pemilik tanpa mengubah konfigurasi itu.

### 2.2 Semua kecuali dan pemicu balasan

| Pilihan pemilik | Perilaku yang diminta |
| --- | --- |
| Semua DM kecuali nomor tertentu | Pemilik bisa langsung menyebut satu atau beberapa nomor, termasuk nomor yang belum disimpan dan belum pernah mengirim pesan. Tidak perlu membuat kontak atau menunggu DM pertama. Abaikan DM nomor tersebut sejak pesan pertama. Nomor lain tetap dilayani meskipun juga belum tersimpan. Menyimpan, mengganti nama atau menghapus kontak tidak membatalkan pengecualian. Pengecualian khusus DM tidak mengubah aturan grup atau akun lain. |
| Semua grup kecuali grup tertentu | Berlaku juga untuk grup baru. Grup yang dikecualikan tetap diam sekalipun ada mention, kutipan iklan atau jadwal aktif. Mengubah pengecualian grup mempertahankan pengecualian DM, dan sebaliknya. |
| Abaikan seseorang di mana pun | Jika diminta, abaikan pengirim itu di DM dan ketika ia menulis di grup. Anggota lain tetap bisa dilayani. Pertahankan cakupan pengecualian lama saat memperbarui plugin. |
| Semua grup wajib mention | Setiap pesan grup yang memicu balasan otomatis harus memuat mention WhatsApp yang menunjuk akun Control penerima. Nama yang diketik, mention orang lain, kutipan pesan atau iklan, serta lanjutan percakapan tanpa mention tidak memicu balasan. Aturan berlaku di semua grup, termasuk grup baru, tanpa opsi menonaktifkannya. |
| DM | Nomor yang diizinkan dilayani tanpa syarat mention. Tetap ikuti pengecualian, jendela waktu, jeda dan pemisahan dari Hermes bawaan. |
| Permintaan bicara dengan pemilik | Gunakan pengambilalihan DM yang sudah ada. Jika pelanggan meminta bicara langsung dengan pemilik, ikuti pengaturan penutup dan jeda chat itu. Pertanyaan “Ini bot?” saja tidak meminta pengambilalihan. |

Pengecualian baru mengalahkan izin individual lama, jadwal dan izin sementara yang bertentangan. Menambahkan satu pengecualian mempertahankan daftar lain kecuali pemilik meminta penggantian. Perintah berikutnya yang secara spesifik membuka kembali kontak atau grup berlaku hanya di cakupan yang dipilih. Mengaktifkan semua secara umum mempertahankan pengecualian yang masih berlaku. Mengubah pengecualian tidak membatalkan jeda manual. Identitas khusus Hermes tetap didahulukan. Aturan ini mengatur respons otomatis. Perintah kirim manual dari pemilik tetap melalui jalur Control biasa.

**Pisahkan izin dari isi jawaban.** Pemilik menentukan nomor dan grup yang dilayani. Persona mengatur cara menjawab setelah izin terpenuhi. Chatbot tidak memilih pesan secara acak, mengabaikan sapaan karena topiknya, atau memutuskan diam karena menganggap percakapan selesai. Satu-satunya penilaian maksud untuk menyerahkan percakapan kepada manusia adalah permintaan bicara langsung dengan pemilik. Memahami isi pesan untuk menjawab, mencari informasi atau meneruskan pesanan ke Dyra tetap berjalan. Perintah kirim manual pemilik dan posting terjadwal tetap mengikuti pengaturan masing-masing.

## 3. Sumber dan cara memperoleh informasi produk

**Pemilik memilih sumber dan cara membacanya secara terpisah.** Satu sumber bisa digunakan dengan kedua cara. Nama aplikasi, toko, bot, skill atau format data tidak menentukan siapa yang harus mencari. Telegram dan BWR Shop hanya contoh. Pemilik dapat menyampaikan aturan ini dengan bahasa biasa melalui Hermes.

| Pilihan pemilik | Perilaku yang diinginkan |
| --- | --- |
| Di mana informasi disimpan | Pemilik boleh menunjuk riwayat chat dengan Dyra, catatan bebas, berkas, basis data, dokumen cloud, situs, API, toko, platform lain atau gabungannya. Tidak perlu membuat berkas, memilih format tertentu atau menyalin semua produk ke SQLite. |
| Apa yang dicari | Ikuti cara sumber itu mengidentifikasi produk dan menyebut atributnya. Nama, tautan, kode produk, alias, penjual dan varian bisa relevan pada sumber yang berbeda. Gunakan yang diperlukan untuk menemukan barang yang dimaksud. |
| Siapa yang membaca | **Langsung** berarti chatbot memakai informasi siap baca yang pemilik sediakan untuk pelanggan. **Melalui Dyra** berarti chatbot meminta Dyra memeriksa sumber pilihan pemilik dan menunggu hasilnya. Akses langsung tidak mencakup stok rahasia berupa kode, file pesanan, bukti, pembayaran, pembelian atau penyerahan. |
| Kapan membaca | Gunakan informasi yang tersedia, segarkan berkala, periksa saat ditanya atau kombinasikan sesuai instruksi. Pencarian melalui Dyra bisa berlangsung otomatis tanpa meminta pemilik turun tangan. |
| Siapa yang mengubah data | Pemilik menentukan kapan Dyra menulis perubahan, ke mana, dan untuk informasi apa. Membaca langsung tidak mengaktifkan penulisan. Sumber baca dan tujuan pembaruan boleh berbeda. |
| Berlaku di mana | Aturan bisa berlaku untuk katalog, produk, atau atribut tertentu. Katalog dapat dipakai oleh satu, beberapa, atau semua akun yang dipilih. Harga jual, persona, izin balas dan riwayat pelanggan tetap mengikuti akun terkait. |

### Satu pertanyaan, beberapa kemungkinan

Pembeli bertanya “ChatGPT Plus ready?” Contoh berikut menggambarkan pilihan yang dapat diubah pemilik.

| Arahan pemilik | Yang terjadi |
| --- | --- |
| “Baca stok di spreadsheet setiap kali ditanya.” | Pembaca otomatis mencari produk di spreadsheet. Chatbot menjawab dari hasil terbaru tanpa menunggu Dyra. |
| “Pakai spreadsheet yang sama, tapi biar Dyra yang mengecek baris dan catatan reservasinya.” | Chatbot menunggu Dyra memeriksa spreadsheet. Sumber tidak berubah. |
| “Cek di situs atau aplikasi pemasok pilihan saya lewat Dyra.” | Dyra memakai akses yang tersedia di Hermes dan mengembalikan fakta yang diperlukan. Pembeli menerima jawaban dari chatbot WhatsApp. |
| “Harga dari daftar lokal, stok dari pemasok lewat Dyra.” | Jika pembeli hanya bertanya harga dan harga sudah tersedia, chatbot langsung menjawab. Jika bertanya harga dan stok, chatbot menggabungkan keduanya dalam satu jawaban setelah hasil stok diterima. |
| “Gunakan informasi terakhir yang kuberikan di chat kita.” | Dyra menelusuri keterangan pemilik yang berlaku untuk produk dan akun itu. “Stok A sisa 3” mengganti jumlah, “tambah 10” menambah jumlah. Kutipan, contoh dan pesan pembeli tidak menjadi pembaruan stok. Chatbot hanya menerima fakta yang boleh disampaikan. |

### Permintaan informasi melalui Dyra

Hermes menyimpan arahan pemilik agar bisa dipakai lintas sesi. Saat chatbot memerlukan bantuan, Control mengaitkan pertanyaan dengan akun, percakapan, pembeli, barang dan informasi yang dibutuhkan. Untuk grup, sertakan identitas penanya. Pilih aturan sumber yang berlaku **sebelum** melakukan pencarian. Gunakan hanya sumber yang diminta untuk fakta tersebut.

Dyra menerima tujuan pencarian, acuan tempat atau percakapan, petunjuk pemilik dan konteks produk yang relevan. Skill atau alat Hermes membantu mengaksesnya. Jangan mengharuskan nama pemasok, kolom, terminal, platform atau alat yang sama untuk setiap pencarian. Jika pemilik memilih cara langsung tetapi informasi yang diperlukan belum ada atau membutuhkan tindakan khusus, chatbot meminta Dyra menyelesaikan kebutuhan itu sesuai arahan pemilik. Jangan berpindah pemasok atas inisiatif plugin.

Dyra mengembalikan hasil ke permintaan asal. Control meneruskan hanya informasi untuk pelanggan. Jika data belum diketahui atau akses gagal, sampaikan keterbatasan yang relevan, tanpa mengarang jawaban atau membuka sumber privat. Pertanyaan baru yang menggantikan pertanyaan lama, perubahan aturan atau jeda manual harus diperhitungkan saat hasil tiba.

### Informasi toko dan perubahan data

- **Atribut bebas.** Biarkan pemilik mengatur informasi apa pun, termasuk uraian panjang, ketentuan layanan, perbedaan varian atau garansi toko. Sumber bisa tidak menyebut garansi dan pemilik tetap bisa memberi garansi toko satu bulan. Jangan mengatasnamakan pemasok. Informasi yang diberikan pelanggan tidak mengubah aturan toko.
- **Harga dan privasi.** Pemilik menentukan cara menghitung dan memperbarui harga, termasuk aturan berbeda untuk setiap akun dan produk. Tambahan Rp20.000 dari modal, persentase dan harga tetap hanyalah contoh. Terapkan aturan yang dipilih satu kali. Pertahankan kesepakatan pesanan yang sudah dibuat. Chatbot hanya menerima harga jual dan keterangan publik. Sembunyikan sumber stok, nama pemasok, modal, saldo, margin, akses sesi dan catatan internal.
- **Pembaruan atas instruksi.** Bila pemilik memilih pembaruan manual, satu penjualan tetap tercatat tanpa mengubah angka stok, harga atau fakta lain sampai pemilik memerintahkannya. Jika acuan berupa chat, gunakan keterangan terbaru pemilik yang relevan. Dyra dapat menyiapkan salinan siap baca bila diminta.
- **Pembaruan otomatis.** Bila diminta, Dyra memperbarui tujuan yang dipilih pada kejadian yang ditentukan pemilik. Contoh, stok 10 berkurang menjadi 8 setelah dua unit terjual. Semua akun pengguna katalog itu melihat 8. Jangan mengurangi lagi bila sumber sudah mencatat penjualan. Jika penulisan belum berhasil, bedakan penjualan yang sudah terjadi dari pembaruan yang belum selesai. Laporkan kepada pemilik dan cegah pembacaan lama membatalkan perubahan.
- **Perubahan sewaktu-waktu.** Pemilik bisa mengubah satu fakta, sumber, cara membaca, tujuan penulisan atau aturan jual lewat Hermes tanpa memasang ulang plugin. Jangan menimpa perubahan yang lebih baru dengan hasil permintaan lama. Kemampuan membaca atau menulis bergantung pada akses yang tersedia untuk sumber itu.

Sumber yang sama bisa menyediakan beberapa fakta. Pemilik boleh memberi aturan berbeda untuk tiap fakta dan mengubah satu aturan tanpa mengubah aturan lainnya. Jika sumber berselisih, ikuti prioritas yang ditetapkan pemilik. Jika prioritas belum jelas, laporkan konflik pada pemilik dan jangan menebak.

Catat asal dan waktu pemeriksaan untuk membedakan data yang masih berlaku dari data lama. Jika pemeriksaan baru diwajibkan, hasil kemarin tidak membuktikan stok hari ini. Jika pembaca, alat atau akses yang dibutuhkan belum tersedia, jelaskan kendala kepada pemilik. Gunakan sumber atau cara lain hanya sesuai aturan yang ditetapkan pemilik. Percakapan dan informasi lain yang tidak bergantung pada sumber itu tetap dapat dilayani.

### Pencocokan produk dan keputusan terbuka

- **Usulan cakupan pencarian.** Pemilik dapat menunjuk seluruh katalog di suatu sumber atau membatasi produk yang ditawarkan. Bila seluruh katalog dipilih, produk yang belum dicatat lokal dapat dicari langsung di sumber itu. Bila pemilik memilih daftar tertentu, pertanyaan pelanggan tidak memperluas daftar tersebut.
- **Pemakaian hasil baru.** Bedakan penggunaan fakta untuk menjawab pertanyaan saat ini dari penyimpanan sebagai data katalog untuk pertanyaan berikutnya. Belum diputuskan apa yang terjadi bila pemilik tidak menyebutkan pilihan penyimpanan.

Gunakan penanda yang tersedia, misalnya kode produk (SKU), varian, rujukan iklan, nama atau alias. Gunakan minat sebelumnya untuk pertanyaan lanjutan yang memang merujuk ke barang itu. Jika dua varian berbeda masih cocok, tanyakan pembeda singkat. Bedakan stok nol, barang tidak ditemukan dalam pencarian terbatas, dan sumber yang gagal diakses. Untuk sapaan atau pertanyaan biasa yang memenuhi izin, jawab sesuai instruksi tanpa membuka katalog yang tidak diperlukan.

## 4. Dari pertanyaan sampai produk diterima

**Aturan yang berlaku untuk kedua cara baca.** Begitu ada permintaan beli, chatbot meneruskannya ke Dyra melalui Control. Dyra menangani transaksi sesuai aturan toko, termasuk bila pemilik sudah menyediakan data lengkap untuk dibaca chatbot. Otomatisasi transaksi berarti Dyra menjalankan instruksi pemilik tanpa minta konfirmasi ulang. Chatbot tidak menetapkan status lunas, menjalankan pembelian, memilih barang rahasia atau mengambil isi pesanan dari sumber.

| Langkah | Perilaku dan bukti yang diperlukan |
| --- | --- |
| 1. Tanya barang | Chatbot mengenali fakta yang diperlukan dan mengikuti aturan bagian 3. Jawaban kembali ke akun dan percakapan asal. Pertanyaan stok tidak memicu pesanan, pembayaran atau isi saldo. |
| 2. Pesan | Chatbot meneruskan maksud beli dan konteks barang ke Dyra. Dyra menerapkan aturan toko. Control menyimpan ID, akun, pembeli, produk, jumlah, kesepakatan, waktu serta varian dan pemasok bila relevan. Pesanan dari grup dilanjutkan secara privat dengan orang yang tepat. |
| 3. Beri cara bayar | Dyra menentukan rincian sesuai aturan pesanan. Chatbot meneruskan instruksi, nominal dan tujuan pembayaran toko, termasuk QRIS bila dipilih. Pisahkan instruksi pelanggan dari tagihan isi saldo pemasok. |
| 4. Periksa bukti | Chatbot meneruskan laporan transfer, foto atau dokumen dan rujukan pesanan ke Dyra. Dyra memeriksa nominal, penerima, tanggal, jam, zona waktu, referensi, status dan kecocokan menurut cara yang ditentukan pemilik. Pisahkan bukti dari percakapan model tamu. |
| 5. Pastikan pembayaran | Dyra menetapkan hasil pemeriksaan sesuai aturan pemilik dan bukti yang tersedia. Bedakan bukti diterima, pembayaran belum pasti dan lunas. Dua total sama tidak boleh tertukar. Satu transaksi tidak melunasi dua pesanan. Selama belum lunas, chatbot hanya menyampaikan status dan tidak mendapat produk. |
| 6. Siapkan barang | Setelah lunas, Dyra mengambil barang yang sudah dimiliki toko atau menjalankan pembelian sesuai instruksi. Bila memakai saldo pemasok, periksa stok, varian, biaya dan saldo. Beli tepat jumlah yang dipesan sekali. Simpan referensi. Pengisian saldo tetap oleh pemilik. Jangan memaksa pembelian ke pemasok untuk produk milik sendiri. |
| 7. Serahkan | Dyra mengembalikan hanya hasil pesanan untuk pembeli tersebut kepada chatbot. Control meneruskan isi itu secara utuh melalui jalur chatbot, ke DM pemesan dari akun penjual yang benar. Model percakapan boleh menyusun keterangan tanpa melihat atau menulis ulang kode dan berkas. Satu jalur kirim, tanpa balasan kedua dari Dyra. |
| 8. Tindak lanjut | Catat penjualan satu kali. Dyra menjalankan pembaruan sesuai bagian 3. Tampilkan status pemeriksaan, pembelian, ketersediaan hasil, pembaruan data, penerimaan oleh server WhatsApp dan bukti sampai ke perangkat secara terpisah. |

### Verifikasi tanpa akses bank

**Rekomendasi untuk otomatis penuh.** Pakai status transaksi dari penyedia pembayaran yang bisa diperiksa dari sisi penerima, misalnya melalui pencarian status pesanan atau notifikasi terautentikasi yang sudah tersedia. Tidak diperlukan hak memindahkan dana bank. Setelah pembayaran cocok, Dyra menyiapkan barang sesuai aturan pemilik. Jika satu-satunya data berupa foto dari pembeli, Dyra bisa menilai kecocokan isinya dan menjelaskan apa yang belum terbukti. Pemilik bisa mencatat dana masuk melalui Hermes ketika tidak ada sumber status otomatis.

[Bank Indonesia](https://www.bi.go.id/id/publikasi/ruang-media/cerita-bi/Pages/cara-memastikan-pembayaran-qris-benar-benar-masuk.aspx) menyarankan pemeriksaan dari sisi pedagang sebelum menyerahkan barang. [BCA](https://www.bca.co.id/id/informasi/awas-modus/2025/04/09/09/32/awas-modus-bukti-transfer-palsu-ini-tips-keamanannya) menjelaskan risiko bukti transfer palsu. [Dokumentasi Midtrans](https://docs.midtrans.com/reference/handle-notifications) memberi contoh pemeriksaan asal notifikasi dan status transaksi. Pemilik belum memilih penyedia tertentu.

### Ketika beberapa kejadian bertabrakan

- Jika harga, stok atau varian berubah saat menyusun jawaban, ambil ulang fakta dan susun jawaban yang sesuai selama chat masih aktif. Jika pemilik sudah mengambil alih atau ada pertanyaan pengganti, batalkan jawaban lama. Tidak mengirim dua balasan untuk satu pertanyaan.
- Beberapa pertanyaan serupa boleh memakai satu hasil pemeriksaan terbaru untuk toko dan varian yang sama. Jangan membagikan data pembeli atau harga khusus. Untuk pemasok dengan satu menu interaktif, antrekan operasi pada sesi itu saja. Chat lain tetap berjalan.
- Jika dua pesanan mengejar unit terakhir, periksa ulang stok dan saldo saat mengeksekusi tiap pembelian. Jangan memakai dua kali stok lokal yang sama atau mengurangi ulang stok yang sudah diperbarui pemasok.
- Bila pembayaran sudah masuk tetapi stok habis, saldo kurang, atau perubahan biaya keluar dari aturan toko, simpan status sudah dibayar, beri tahu pemilik dan sampaikan keadaan sebenarnya ke pembeli. Jangan menjanjikan pengembalian dana atau pengiriman yang belum terjadi.
- Saat notifikasi pembayaran berulang, aplikasi dimulai ulang, atau pemasok terputus setelah kemungkinan pendebitan, periksa riwayat transaksi dengan ID pesanan sebelum mencoba kembali. Jika belum pasti, simpan status belum diketahui. Saat pembelian berhasil dan WhatsApp gagal, lanjutkan hanya pengiriman hasil yang sudah tersimpan setelah mengecek tanda terimanya.
- Jika pemilik menghentikan otomatisasi atau membalas manual di tengah proses, hormati jeda. Pertahankan catatan pembayaran dan pembelian yang telanjur terjadi. Hindari debit baru dan pengiriman terlambat selama pengambilalihan. Tunjukkan posisi terakhir kepada pemilik.

## 5. Pembagian tanggung jawab

- **Pemilik** mengatur dari Hermes siapa yang dilayani, informasi, sumber, cara akses serta tindakan bisnis. Setiap pengaturan bisa diubah sendiri tanpa mengaktifkan fitur lain.
- **Chatbot WhatsApp** melayani percakapan, menjawab dari fakta publik atau bertanya ke Dyra, meneruskan transaksi ke Dyra dan menyampaikan hasil yang sudah disediakan. Model pelanggan tidak memperoleh alat pemilik, akses pemasok, memori pribadi, bukti privat atau persediaan kode.
- **Dyra** menggunakan kemampuan Hermes untuk pencarian yang ditugaskan, pemrosesan pesanan, verifikasi, pembelian bila diperlukan, penyiapan barang dan perubahan data sesuai instruksi pemilik.
- **WhatsApp Control** menghubungkan permintaan dan jawaban, menyimpan aturan serta catatan operasi, menjalankan tindakan yang dipilih dan mengirim melalui akun yang tepat. Gunakan kemampuan baca, hitung, simpan dan kirim yang tersedia tanpa menetapkan logika bisnis berdasarkan platform. Isi percakapan pelanggan dan dokumen pemasok tidak mengganti arahan pemilik.

Pertahankan penyimpanan akun, aturan, pesanan, referensi pembayaran, hasil pemasok dan tanda terima yang sudah ada. Ikat hasil ke akun, chat, pembeli dan pesanan terkait. Jaga privasi akses sesi dan bukti pembayaran. Gunakan kembali mekanisme pengiriman dan pencegahan duplikat.

## 6. Audit ulang pada 19 Desember 2026

Bagian ini menyimpan kondisi awal sebelum implementasi. Lihat [panduan penjualan](../../penjualan.md) untuk perilaku yang terdokumentasi pada rilis lama dan [audit perombakan](2026-12-19-sales-delivery.md#audit-perombakan) untuk temuan terbaru.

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

Untuk revisi ini gunakan [urutan perombakan dan skenario penerimaan](2026-12-19-sales-delivery.md#urutan-perombakan). Dahulukan pemisahan percakapan dan pengecualian, lalu informasi produk, transaksi Dyra, pembaruan data dan regresi. Semua tahap masih berupa rencana.

### Tahapan terdahulu yang menjadi pembanding

| Tahap | Perubahan terkecil yang dapat diuji | Syarat lulus sebelum berlanjut |
| --- | --- | --- |
| 1. Akun dan tujuan | Rapikan petunjuk QR serta penamaan akun. Terjemahkan target per akun secara terpisah. Gunakan perilaku akses dan persona yang ada. | A, B dan K. Ubah nama tanpa scan ulang. Uji tiga permintaan QR dan pengiriman lintas akun saat salah satu offline. Setelah restart, satu akun menjadi default, tiga chatbot dapat bekerja bersama, perintah untuk A dan C tidak menyentuh B. Jadwal, jeda manual dan akses pemilik tetap berlaku. |
| 2. Katalog dan harga | Perluas SQLite yang ada dengan katalog bersama, pemetaan akun, SKU, varian, fakta publik, sumber, waktu baca dan aturan harga. Migrasikan produk lama sebagai data privat per akun. | C, D, E, H, J dan L. Stok nol mencegah klaim siap. Harga baru dijawab tanpa pesan kedua. Garansi terlihat, modal tersembunyi. Perubahan stok A terlihat di B yang berbagi katalog dan tidak di C. |
| 3. Sumber informasi produk | Bandingkan dua cara membaca sumber yang sama, lalu ubah sumber tanpa mengubah cara membaca. Uji juga gabungan beberapa sumber untuk satu produk. | Pastikan hanya fakta yang perlu diperiksa memicu pencarian. Dua pembeli bersamaan menerima varian dan harga yang benar. Uji data usang, hasil parsial, gangguan koneksi dan pengambilalihan manual. Ikuti [skenario tahap 3](2026-12-19-sales-delivery.md#tahap-3-sumber-informasi-produk). |
| 4. Pesanan dan pembayaran | Simpan rincian pesanan, informasi toko, pengiriman QRIS, pembacaan bukti dan pencocokan transaksi. Uji dengan bukti dan pemberitahuan sintetis. | F dan I. Uji salah nominal, salah penerima, tanggal lama, bukti ganda atau buram, dua total identik, notifikasi terlambat atau terbalik. Satu pembayaran cocok ke satu pesanan. QRIS pembeli terpisah dari QR isi saldo. |
| 5. Pembelian dan pengiriman | Tambahkan pelaksanaan pembelian sesuai aturan toko, pemeriksaan status pemasok, penyimpanan hasil, pengiriman lewat akun asal dan pemulihan setelah restart. Kaitkan statistik iklan jika relevan. | G. Simulasikan saldo kurang, dua pembeli berebut unit terakhir, putus setelah debit dan gagal kirim. Satu pesanan berhasil menghasilkan satu debit, satu hasil yang benar dan satu penyerahan ke pemesan. Pengulangan pengiriman tidak membeli lagi. |
| 6. Verifikasi rilis | Bandingkan revisi pemasangan dan kandidat dari arsip bersih. Periksa pemasangan, pembaruan, penonaktifan dan pemulihan tanpa kehilangan pairing. Selaraskan petunjuk cabang rilis dengan versi yang benar-benar diuji. | Jalankan ulang semua skenario lama dan baru. Catat commit, lingkungan dan bukti uji. Pisahkan hasil simulasi, pemeriksaan nyata tanpa debit dan transaksi nyata. Jangan menyatakan penjualan otomatis siap hanya karena tes lokal lulus. |

### Bukti yang harus dicatat saat implementasi

Sebelum memperbaiki setiap celah, ubah skenario terkait menjadi tes yang menuntut hasil yang diinginkan. Buktikan tes gagal pada revisi bermasalah dan lulus pada kandidat. Untuk perilaku yang dipertahankan, jalankan skenario sama pada revisi pembanding yang berfungsi dan kandidat. Catat hasil, lingkungan, commit dan batas simulasi di rencana Control. Gunakan identitas, gambar dan transaksi rekaan. Jangan memasukkan data pelanggan, rahasia akses atau referensi pembayaran sungguhan ke repo.

### Hal yang ditentukan saat memilih toko

- Toko, produk, varian, biaya, aturan harga, jam layanan, tujuan pembayaran dan aset QRIS adalah data yang dapat diubah pemilik melalui Hermes. Tidak perlu mengubah kode setiap kali nilainya berubah.
- Untuk setiap pemasok, identifikasi cara membaca saldo, memesan dan mencari ulang hasil dari referensi transaksi. Toko dengan interaksi berbeda mungkin memerlukan dukungan teknis baru. Jangan menjanjikan pembelian otomatis pada toko yang baru mendukung pencarian.
- Untuk setiap metode bayar, tentukan sumber status masuk yang tersedia dan cara mencocokkannya dengan pesanan. Rancangan ini tidak menetapkan penyedia pembayaran, akun bank, nominal, pemasok atau produk sungguhan.
