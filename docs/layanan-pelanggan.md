# Mengelola chatbot dan pelanggan lewat DM Hermes

Gunakan sesi Hermes mana pun yang menyediakan `whatsapp_control` di profil yang sama. Sebut akun bila ada beberapa akun tanpa pilihan bawaan. Semua contoh di sini memakai data rekaan. Pemasangan versi ini mempertahankan izin, persona, model, jadwal, dan tautan yang ada. Fitur tambahan aktif saat pemilik memilihnya.

## Cara memberi perintah

| Contoh permintaan ke Hermes | Tindakan Control |
| --- | --- |
| “Balas Rina dan Dika dalam bahasa Jawa. Di grup Toko tetap pakai bahasa Indonesia.” | `set_persona`, `get_persona`, `clear_persona`. Instruksi lebih khusus diutamakan. |
| “Kalau Rina minta admin, tutup dengan sopan, beri tahu aku, lalu diam sampai aku lanjutkan.” | `set_handoff` dengan `until_resumed` dan `notify_owner`. Aktifkan lagi dengan `resume`. |
| “Tunggu dua detik untuk menggabungkan pesan di grup Toko. Tampilkan indikator mengetik.” | `set_flow` dengan `batch_ms=2000` dan `typing=true`. |
| “Pelajari gaya balasanku ke Rina selama 30 hari. Tunjukkan dulu hasilnya.” | `learn_style` dengan `days=30`. Profil diterapkan hanya lewat `set_style`. |
| “Pantau DM toko. Siapa yang masih menunggu foto sejak kemarin?” | `set_inbox`, lalu `inbox` dan `search_inbox`. |
| “Catat Rina nego Vario hitam. Kami sepakat DP dua juta. Catatan pribadiku, cek berkas.” | `update_customer` dengan `product_id`, `agreement`, `labels` dan `note`. |
| “Kirim foto Vario hitam ke grup jual beli Jember besok jam sembilan.” | `send_media` dengan `product_id`, `type=image`, `audience_name` dan `run_at_local`. |
| “Di grup ini layani hanya kutipan langsung iklanku.” | `set_sales` dengan `ad_only=true`. Izin, jam aktif dan ketentuan mention tetap berlaku. |
| “Buatkan draf untuk Rina, aku sendiri yang kirim.” | `draft_context` memberi bahan ke Hermes. Draf muncul di sesi Hermes tempat kamu meminta draf. |
| “Besok jam empat sore hubungi Rina kalau dia belum membalas.” | `send_text` dengan `if_unanswered=true` dan waktu kirim. |
| “Ingatkan aku satu jam sebelum janji pukul sembilan. Tiap malam kirim rekap jam delapan.” | `remind_owner` memakai waktu pengingat. `set_report` memakai `report_time=20:00`. |

## Siapa yang dibalas

- Untuk “semua DM kecuali dua nomor ini”, gunakan `dm_mode=all` dan `dm_contact_replies` dengan nilai `false` per nomor. Nomor tidak harus tersimpan atau pernah mengirim pesan. Untuk satu nomor gunakan `set_dm_reply`. Gunakan nomor internasional.
- Untuk “semua grup kecuali grup ini”, gunakan `group_mode=all` dan tambahkan ID grup lewat `add_exclude_chats`. Untuk mengabaikan seseorang di DM sekaligus grup, tambahkan nomor pengirim ke daftar itu. Gunakan `remove_exclude_chats` untuk mencabut satu pengecualian. `exclude_chats` mengganti seluruh daftar lintas chat.
- Di grup, setiap pesan wajib memuat mention WhatsApp ke akun penerima. Kutipan, teks nama atau mention sebelumnya tidak cukup. Perintah kirim langsung dan posting terjadwal tetap berjalan.
- Pesan yang sudah diizinkan mendapat balasan, termasuk sapaan. Meminta bantuan Dyra untuk data produk tetap menjaga percakapan aktif. Permintaan berbicara langsung dengan orang mengaktifkan aturan pengambilalihan DM.
- Pada akun yang juga dipakai Hermes bawaan, Control menyerahkan percakapan yang dilayani gateway kepada Hermes. Status menampilkan peringatan jika gateway dapat menawarkan pairing sendiri. Jika WhatsApp hanya memberi LID tanpa pemetaan nomor, pengecualian berbasis nomor baru bisa dicocokkan setelah identitas tersedia.

## Cakupan dan jeda

Hermes dapat memilih `chat`, `chats`, atau satu cakupan `dm`, `group`, `all` lewat `persona_scope`, `flow_scope`, `inbox_scope`, atau `sales_scope`. Pengambilalihan memakai `handoff_scope=dm` atau kontak tertentu. `policy` menampilkan aturan tersimpan. Aksi `clear_handoff`, `clear_flow`, `clear_style`, `clear_inbox` dan `clear_sales` menghapus aturan terpilih agar aturan lebih umum berlaku kembali.

- Jeda manual bawaan 30 menit. Pilih `manual_pause_seconds` atau `manual_until_resumed`. Untuk permintaan admin, gunakan `seconds` atau `until_resumed`. Model yang sama memilih tindakan dan teks penutup. Jeda tersimpan sebelum pengiriman. Bila pengiriman gagal, bot tetap diam. Notifikasi opsional berisi cuplikan dan lama jeda. Pengaturan lama `handoff_seconds` tetap menjeda tanpa penutup.
- `pauses`, `pause`, `extend_pause` dan `resume` mengelola jeda. Pesan selama jeda bisa menjadi konteks ketika pengambilalihan dipilih dan riwayat aktif. Hanya pertanyaan baru yang diproses sesudah jeda.
- `set_flow` juga mendukung `mark_read`, `presence_ms`, `multipart` dan `part_delay_ms`. Kehadiran dan tanda baca pesan bergantung pada WhatsApp. Pengelompokan dibatasi 12 pesan dan tiga kali jeda gabung. Hingga empat bagian bisa dikirim bila model memisahkan paragraf. Interupsi menghentikan bagian yang belum dikirim. Pesan dalam perjalanan tetap mungkin sampai.
- `react` dan `edit_text` memakai `chat`, `source_id` dan `text` pada pesan yang masih tersedia. Edit berlaku untuk teks terkirim milik sendiri. Teks reaksi kosong menghapus reaksi. Chatbot tamu tetap mengirim teks saja.
- `set_reply_schedule` dengan `schedule_mode=active` dan `temporary=true` menambahkan masa layanan. Di luar interval itu aturan semula berlaku. Jeda dan pengecualian tetap berlaku. Gunakan `local_time` dan zona waktu Hermes atau sistem, atau berikan zona IANA.

## Riwayat yang tersedia

`set_inbox` memilih chat yang akan dipantau sejak perintah diberikan. Antrean membedakan `waiting_owner`, `waiting_customer` dan `done`. Waktu tunggu dihitung dari pertanyaan pertama yang belum dijawab. Kategori harga, foto, COD, lokasi dan stok adalah perkiraan dari teks. Hermes dapat meninjau pesan sumber dan memperbaiki `state` atau `open_topics` lewat `update_customer`. Untuk grup, pilih juga `sender` saat mengubah satu pembeli.

`search_inbox` menerima teks `query`, batas waktu Unix `since` dan `before`, serta pengirim. Untuk pertanyaan berdasarkan makna, Hermes membaca hasil dalam rentang terkait dan menyertakan ID pesan. Pencarian langsung mencocokkan teks. Transkrip tersedia jika pemrosesan pesan suara memang aktif dan berhasil. Data pesan sekali lihat dikecualikan.

Riwayat pesan dibatasi `history_limit` per percakapan, bawaan 20, maksimum 100. Nilai 0 mematikan penyimpanan riwayat dan analisis gaya. Catatan, label, minat, kesepakatan yang dicatat pemilik, status antrean dan tanda terima operasi dikelola terpisah. Menghentikan pemantauan mengakhiri pencatatan baru untuk cakupan tersebut. Penghapusan akun membersihkan data terkait.

Analisis gaya memeriksa sampel manual yang tersedia dalam antrean terpilih serta cache terbaru Baileys, maksimal 200 pesan per akun selama 10 menit untuk cache. Rentang yang diminta bisa lebih panjang daripada data yang ada. Periksa jumlah sampel dan waktu awal serta akhir. Profil berisi pengukuran dan penanda gaya umum. Perbaiki deskripsinya melalui `set_style`. Instruksi manual mendapat prioritas.

## Katalog dan iklan

Lihat [panduan penjualan](penjualan.md) untuk katalog bersama, aturan harga per akun, pembacaan stok langsung, pembayaran, pesanan dan pemulihan setelah gangguan.

`save_product` memperbarui kolom yang dipilih pada `product_id`. `products` menampilkan katalog pemilik dan `delete_product` menghapus produk. Bidang publik meliputi `name`, `year`, `color`, `mileage`, `condition`, `location`, `price`, `availability` dan `description`. Simpan modal, margin, batas nego dan pemasok di `cost`, `margin`, `minimum` dan `supplier`. Kolom `private` dapat menampung catatan pemilik. Hanya taruh informasi untuk pembeli dalam deskripsi publik, teks iklan dan kesepakatan.

- Pilih `product_ids` di `set_sales`. Pemilihan memperhitungkan kutipan iklan, SKU, varian, nama, alias, warna, tahun dan minat pembeli. Bila beberapa unit cocok, model diarahkan meminta detail. `notify_on` mengenali petunjuk COD, kedatangan dan pembayaran pada percakapan yang dilayani. Pernyataan pembeli tetap perlu dibedakan dari penerimaan uang.
- Simpan materi di `ad` dan lokasi berkas lokal di `photo` atau `video`. Berkas harus tersedia saat membuat kiriman. Jadwal menyimpan salinan materi. `set_audience`, `audiences`, dan `delete_audience` mengelola kumpulan tujuan. Status memakai kontak saja. Pilih `send_text`, `send_media` atau `post_status` dengan ID produk.
- Iklan ditautkan ke tanda terima akun, chat dan ID pesan. Kutipan langsung tetap bisa dikenali sesudah restart. Stok nol atau `availability=sold` membatalkan jadwal iklan terkait yang masih mengantre. Materi yang telah dikirim tetap ada. `ad_stats` membedakan kutipan teramati, pembeli unik dan penjualan yang dicatat pemilik dengan `record_sale`, `source_id`, `chat` dan `sale_id`. Pembelian otomatis yang berasal dari kutipan iklan menambahkan penjualan satu kali.

## Tindak lanjut dan laporan

Saat koneksi pulih, tindak lanjut bersyarat menunggu sinyal sinkronisasi Baileys. Aktivitas baru, jeda, perubahan identitas, percakapan selesai atau produk terjual dapat membatalkan pengiriman. `operation_status` menampilkan tujuan yang dilewati beserta alasannya. `scheduled_operations` dan `cancel_scheduled` tetap dipakai untuk jadwal satu kali.

`report` mengambil ringkasan saat ini. `set_report` memakai tanggal setempat dan mengirim ke nomor pemilik yang tercatat saat aturan dibuat. `clear_report` menghentikan laporan harian. Seluruh laporan bergantung pada percakapan yang dipilih dan data yang sempat diterima. Tanda terima server tidak membuktikan pesan terlihat di perangkat tujuan.
