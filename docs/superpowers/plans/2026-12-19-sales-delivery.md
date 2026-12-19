# Pelaksanaan penjualan WhatsApp Control

**Revisi 19 Desember 2026 · Implementasi lokal selesai diuji dalam simulasi.** Lihat [hasil kandidat](#hasil-kandidat-lokal). Acuan terbaru ada di [PRD §2–5](2026-12-19-whatsapp-control-sales-prd.md#2-pemisahan-akun-dan-aturan-toko). Daftar centang lama di bawah bagian riwayat hanya membuktikan pekerjaan terdahulu.

## Audit perombakan

**Tujuan.** Satu penjawab untuk setiap pesan. Chatbot melayani informasi dan meneruskan transaksi. Dyra memproses setiap pembelian dan menentukan hasil yang boleh diserahkan. Pemilik dapat mengubah aturan di Hermes tanpa mengganti kode untuk tiap toko.

**Lingkup.** Arsip Git Control `f35304e` cocok dengan commit plugin terpasang. Pembanding `8b05f57` mendahului perubahan pembaca Telegram. Hermes lokal `bfc3c81caa`. Periksa hanya konfigurasi dan hubungan identitas yang diperlukan. Jangan salin nomor, ID asli, data sesi atau kredensial ke repo. Tidak mengubah instalasi, izin, kontak, data pelanggan atau kode Hermes.

### Penentuan penjawab

1. [Adapter Control](../../../adapter.py) menjalankan perangkat Baileys sendiri. [Pesan masuk](../../../service.py#L259) mencapai worker terpisah. Diamnya Hermes, urutan kedatangan pesan dan jeda setelah balasan manual tidak menentukan siapa yang seharusnya menjawab.
2. [Pengaturan bot](../../../service.py#L241) membentuk `_owner_exclusions` dari `owner` dan `owner_chat`. [Pemeriksaan balasan](../../../chatbot.py#L453) juga mengabaikan identitas sendiri dan akun tertaut. Tidak ditemukan pembacaan kebijakan WhatsApp bawaan di jalur itu. [Otorisasi tool](../../../__init__.py#L235) mengatur siapa yang boleh mengendalikan Control. Menambahkan pengirim ke daftar yang tidak dibalas chatbot tidak boleh menambah pemilik tool.
3. Pada Hermes pembanding, `plugins/platforms/whatsapp/adapter.py` dan `gateway/platforms/whatsapp_common.py` memilih kebijakan profil serta daftar efektif dari konfigurasi atau lingkungan. `gateway/platforms/access_policy_mixin.py` memeriksa DM dan grup. `gateway/whatsapp_identity.py` menghubungkan nomor dan LID pada sesi terkait. `gateway/authz_mixin.py` dan `gateway/run_inbound.py` menentukan otorisasi lanjutan, termasuk pairing yang disetujui, serta perilaku DM tak berizin. Lolos pemeriksaan awal belum membuktikan bahwa agen akan menjawab.
4. Membaca `WHATSAPP_ALLOWED_USERS` saja tidak mencakup prioritas konfigurasi, perubahan akses, grup dan alias. Mengamati pesan yang sudah masuk ke Hermes saja bisa terlambat. Pada permukaan `PluginContext` yang ditinjau belum ditemukan satu fungsi publik yang memberi putusan lengkap untuk pesan dari perangkat lain. Sebelum memilih cara menghubungkan keduanya, buktikan data efektif yang tersedia untuk profil dan akun penerima, termasuk saat Control berdiri sendiri. Jangan menebak dari label QR atau jeda waktu. Hindari ketergantungan pada metode internal Hermes dan pertahankan upstream.

**Uji tambahan A1–A7.** Hasil kedua arsip sama untuk akun dan pesan rekaan. Gunakan [ControlFixture](../../../checks/control_fixture.py), model dan transport simulasi. Untuk pemeriksaan awal Hermes gunakan `WhatsAppBehaviorMixin._should_process_message` dengan dua pengirim DM terpilih, mode grup Hermes mati dan akun penerima yang sama. Uji hanya keputusan penerimaan adaptor dan efek Control. Tidak ada pengiriman oleh Hermes asli.

| ID | Langkah reproduksi | Hasil aktual |
| --- | --- | --- |
| A1 | Buka seluruh DM, kirim dari pemilik, nomor kedua di daftar Hermes dan nomor asing. | Pemilik lolos penerimaan Hermes, Control diam. Nomor kedua lolos penerimaan Hermes dan memicu satu panggilan model serta satu kiriman Control. Nomor asing ditolak adaptor dan menerima satu balasan Control. |
| A2 | Saat model sedang menyusun balasan, tambahkan pengirim ke `exclude_chats`. Ulangi dengan perubahan daftar lingkungan Hermes saja. | Pengecualian Control menghentikan pengiriman. Perubahan daftar Hermes masih menghasilkan satu kiriman. |
| A3 | Kecualikan kontak tersimpan dan grup. Kirim dari kontak itu melalui nomor atau LID dengan nomor pendamping. Uji grup terlarang dengan mention, grup lain dengan dan tanpa mention, lalu matikan syarat mention. | Pengecualian biasa bekerja. Pada grup lain, tanpa mention 0, mention akun 1, tanpa syarat mention 1. Kontak dalam `exclude_chats` juga diam sebagai anggota grup. Daftar lama berlaku lintas DM dan grup. |
| A4 | Aktifkan satu DM lewat `set_dm_reply`, lalu kecualikan kontak lewat `configure`. Ulangi dengan izin satu jam yang masih aktif. | Keduanya mengirim satu balasan. Di [urutan izin](../../../chatbot.py#L473) keputusan kontak dan jendela waktu bisa dikembalikan sebelum memperhitungkan pengecualian. Arah sebaliknya, membuka kembali satu DM setelah pengecualian lama, memang didukung [tes lama](../../../checks/test_contact_access.py#L988). |
| A5 | Kecualikan grup, lalu kirim pembaruan `exclude_chats` berisi kontak saja. Kirim lagi ke grup semula. | [Penggabungan pengaturan](../../../service.py#L540) mengganti daftar penuh. Grup lama menerima balasan. Pertahankan arti penggantian daftar eksplisit dan bedakan instruksi menambah, menghapus satu atau mengganti semua. |
| A6 | Aktifkan semua DM, mulai tanpa riwayat alias, kirim LID tunggal tanpa nomor pendamping. Direktori simulasi memetakan LID ke kontak yang dikecualikan. Ulangi untuk pemilik. | Masing-masing memicu satu balasan. [Pencarian identitas](../../../chatbot.py#L713) tidak selalu terjadi sebelum keputusan awal. Uji ini menyuntikkan peristiwa langsung ke worker. [Bridge](../../../bridge.mjs#L494) dapat melengkapi nomor bila mengetahuinya. |
| A7 | Mulai dengan buku kontak kosong dan semua DM aktif. Sebelum pesan pertama, nonaktifkan satu nomor internasional lewat `set_dm_reply` dengan `enabled=false`. Muat ulang layanan. Kirim dari nomor itu dan nomor baru lainnya. Ulangi dengan `exclude_chats`. | Pada kedua jalur, nomor yang dikecualikan mendapat 0 balasan, nomor lain 1. Di grup terbuka, pengirim yang sama mendapat 1 balasan lewat aturan DM saja, 0 lewat pengecualian lintas chat. LID disertai nomor dan LID yang sudah dikenali mendapat 0. Saat pesan pertama hanya membawa LID yang belum terhubung ke nomor, kedua jalur masih membalas 1 kali. |

**Perilaku lama yang diganti.** Pada versi yang diaudit, [pengaturan](../../../settings.py#L33) menerima `require_mention=false` secara umum atau per grup. [Chatbot](../../../chatbot.py#L503) dapat membalas tanpa mention dan [opsi diam](../../../chatbot.py#L935) dapat menyerahkan keputusan membalas kepada model. Keduanya bertentangan dengan [aturan terbaru pemilik](2026-12-19-whatsapp-control-sales-prd.md#22-semua-kecuali-dan-pemicu-balasan). Hasil grup tanpa mention pada A3, A5 dan A7 adalah bukti perilaku lama. Saat menguji izin anggota atau pengecualian grup pada kandidat, sertakan mention akun penerima agar penolakan karena tidak ada mention tidak menutupi kegagalan aturan lain.

**Perilaku yang dipertahankan.** [Persona per sasaran](../../../chatbot.py#L403) dan [pengambilalihan DM](../../../chatbot.py#L925) sudah tersedia. Filter kutipan iklan yang dipilih pemilik tetap memerlukan mention di grup. [Pelacakan pelanggan](../../../customers.py#L111) dapat berjalan sebelum keputusan balas. Pisahkan perintah Hermes dari permintaan pelanggan juga di jalur ini, tanpa menghapus fungsi pencatatan pilihan pemilik.

### Informasi, pesanan dan stok

| ID | Jejak audit | Hasil dan dampak |
| --- | --- | --- |
| B1 | [Pemilihan](../../../products.py#L321), [penyegaran](../../../customers.py#L173), [pemanggilan](../../../live_catalog.py#L41) | Pada `f35304e`, produk belum tercatat mendapat nol kandidat. Pertanyaan harga lokal memicu dua sumber stok simulasi. Pemilihan stok utama baru berlaku setelah keduanya dibaca. |
| B2 | [Permintaan agen](../../../catalog_sources.py#L301), [skill](../../../skills/whatsapp-control/SKILL.md) | Hanya jalur Telegram memanggil agen profil. Permintaan berisi bot, kueri, pencocokan dan kolom. Jalur `hermes` memanggil alat. Dalam simulasi, hasil model yang sesuai bentuk dan identitas diterima setelah terminal sukses dengan keluaran tak terkait. Keberhasilan alat saja tidak membuktikan asal fakta. |
| B3 | [Informasi untuk model](../../../products.py#L46), [harga](../../../products.py#L29) | Simulasi mengubah stok 9 menjadi 3 tanpa mengganti harga atau garansi. Atribut kustom di tingkat atas tersimpan tetapi tidak masuk ke konteks, atribut sederhana di `specs` diteruskan. Kalkulasi bawaan terbatas pada harga tetap, tambahan dan persentase. Belum ada jalur umum meminta Dyra mengambil arahan dari riwayat pemilik. |
| C1 | [Aksi model](../../../chatbot.py#L980), [pembuatan pesanan](../../../checkout.py#L112), [pemeriksaan](../../../checkout.py#L222), [pembelian](../../../fulfillment.py#L106) | Di kedua arsip, [FulfillmentTest](../../../checks/test_fulfillment.py) dengan produk siap baca, pembelian otomatis dan penerimaan sintetis menghasilkan satu pesanan. Dua kali `shop.due()` memicu pemeriksaan penerimaan, penawaran, satu pembelian dan satu kiriman berstatus `accepted`. Tidak ada tugas agen Dyra di jalur ini. Alat merchant dipanggil langsung. Status itu belum membuktikan penerimaan perangkat. |
| C2 | [Bukti](../../../chatbot.py#L890), [pencocokan](../../../orders.py#L184), [penyerahan](../../../fulfillment.py#L183) | Kedua arsip memisahkan bukti dari percakapan biasa. Namun tanpa `proof_tool`, [pembaca gambar](../../../checkout.py#L188) masih memakai model `whatsapp_control.chatbot` dengan skema `whatsapp_payment_proof`. Dalam [uji gambar](../../../checks/test_checkout.py#L88), hasil `matched` tetap menghasilkan `paid=False`. Alihkan pemeriksaan ke Dyra. Pertahankan pemisahan bukti dan status lunas, referensi pembayaran, kontrol duplikat, pemulihan setelah koneksi putus dan pengiriman berkas utuh. [Pilihan toko](../../../checkout.py#L56) sekarang memakai DM dan tujuan pembayaran. Pembelian pemasok serta penyerahan terkait `auto_buy`. Perlu jalur hasil dari Dyra untuk barang milik sendiri, tanpa pembelian pemasok. |
| D1 | [Perubahan stok](../../../products.py#L258), [pembaca eksternal](../../../catalog_sources.py#L209) | Pada `f35304e` dengan Sheets simulasi, baca 10, catat pembelian dua unit, stok internal 8. Baca ulang sumber yang masih 10, stok kembali 10. Ganti sumber menjadi B, hasil 15. Penggantian sumber sudah bisa dilakukan per produk. Belum ada penulisan balik umum sesuai aturan maupun pilihan untuk mempertahankan stok manual setelah pembelian. |

### Bukti pengujian audit

Arsip Git bersih di macOS arm64. Gunakan HOME dan HERMES_HOME sementara, dependensi Node lokal dan SQLite terisolasi. Jalankan `python -B -m unittest discover -s checks`, `node --check bridge.mjs` dan `node --test checks/test_bridge.mjs`. Pengujian tambahan di tabel memakai fixture sementara, belum ditambahkan ke suite repo.

| Revisi | Python 3.12.15 | Python 3.14.9 | Node 22.23.5 | Simulasi tambahan |
| --- | --- | --- | --- | --- |
| `8b05f57` | Tidak diulang | 353 lulus | Tidak diulang | A1–A7, C1, C2 |
| `f35304e` | 354 lulus | 354 lulus | Sintaks lulus, 24 lulus | A1–A7, B1–B3, C1, C2, D1 |

**Pemeriksaan tambahan setelah perubahan aturan grup.** Pada Python 3.14.9, delapan tes terarah lulus pada masing-masing arsip. Enam menguji aturan mention, cakupan persona, izin serta pengambilalihan. Dua tes mendokumentasikan opsi yang ditarik pemilik, yaitu [pengecualian mention per grup](../../../checks/test_chatbot.py#L139) dan [pilihan diam model](../../../checks/test_flow.py#L236). Simpan bukti pembanding ini dan perbarui ekspektasi yang memang berubah saat implementasi. Tetap uji pemisahan grup, larangan balasan ganda dan pengambilalihan.

Semua angka di atas membuktikan kondisi pembanding. Tidak ada kandidat kode baru, koneksi ke toko, pengiriman WhatsApp, penagihan atau pembelian nyata.

### Cara menghubungkan chatbot dengan Dyra

**Usulan teknis untuk diuji.** Gunakan satu cara untuk meminta bantuan agen di profil aktif. Bandingkan dengan pemanggilan profil yang sudah ada di [pembaca katalog](../../../catalog_sources.py#L301). Memanggil alat terdaftar lewat `dispatch_tool` cukup untuk pembacaan langsung yang dipilih pemilik, tetapi tidak dengan sendirinya menjalankan tugas Dyra. Memasukkan pesan ke percakapan pemilik juga belum membuktikan hasil bisa kembali ke pemesan tanpa balasan ganda.

| Permintaan | Yang diberikan kepada Dyra | Hasil yang kembali ke Control |
| --- | --- | --- |
| Informasi | Kebutuhan pembeli, atribut yang kurang, instruksi pemilik dan sumber yang relevan. Untuk riwayat chat, Dyra dapat memakai kemampuan pencarian sesi Hermes. | Fakta yang diizinkan untuk pelanggan dan status pemeriksaan. Simpan keterangan internal terpisah. |
| Transaksi | Rujukan pesanan, rincian yang disepakati dan bukti pada jalur privat. | Keputusan Dyra, status serta barang yang ditujukan ke pesanan itu jika sudah lunas dan siap. Kirim melalui jalur pengiriman yang sudah ada tanpa meneruskan barang ke model bahasa. |
| Perubahan data | Peristiwa yang dipilih, rujukan transaksi, tujuan dan perubahan yang diminta. | Keterangan apakah data sudah berubah. Jangan menganggap permintaan yang terkirim sebagai penulisan yang berhasil. |

Control mempertahankan hubungan permintaan dengan akun, percakapan, pembeli dan pesanan asal. Uji hasil terlambat, datang terbalik, ganda dan salah tujuan. Gunakan catatan pesanan serta tanda terima yang ada. Tidak perlu menjadikan format sumber, nama pemasok, proses terminal atau percakapan tertentu sebagai syarat universal.

## Urutan perombakan

Pemilik menyetujui pelaksanaan enam tahap ini. Pertahankan skenario berikut sebagai uji regresi. Jalankan dahulu di `f35304e` untuk menunjukkan kegagalan dan perilaku yang sudah benar. Bandingkan dengan kandidat, catat commit, lingkungan, hasil dan batas uji. Jangan menghapus tes lama agar suite lulus.

- [x] **1. Pisahkan percakapan.** Di `adapter.py`, `service.py` dan `chatbot.py` hubungkan keputusan per profil, akun penerima, chat dan pengirim sebelum memulai respons. Periksa keputusan ini lagi setelah menunggu dan sebelum mengirim, termasuk ketika memulihkan transaksi. Buktikan sumber identitas dan kebijakan efektif menggunakan Hermes pembanding. Perluas `checks/test_hermes_sessions.py` dan `checks/test_contact_access.py` dengan A1, A2 dan A6. Kedua nomor langsung ke Hermes menghasilkan nol panggilan model tamu, katalog, checkout dan kiriman Control. Uji tambah, cabut, restart, akun Control berbeda, profil lain, gateway tidak dikonfigurasi, alias lama atau berpindah, grup dan hak tool yang tidak berubah.
- [x] **2. Terapkan pilihan penerima.** Di `settings.py`, `service.py`, `chatbot.py` dan `customers.py` pertahankan izin lama yang tidak bertentangan. Perbarui cakupan yang diminta saja. Uji A3–A5 dan A7 di `checks/test_contact_access.py`, `checks/test_chatbot.py` dan `checks/test_flow.py`. Untuk “semua DM kecuali nomor ini”, gunakan izin per nomor tanpa perlu mencari nama kontak. Uji beberapa nomor yang belum disimpan, nomor lain yang tetap dilayani, perubahan buku kontak dan muat ulang. Periksa cara memperoleh nomor dari LID sebelum balasan pertama. Jika pasangan identitas tidak tersedia, catat keterbatasan tanpa menebak atau mengecualikan semua nomor baru.
  - [x] **Grup.** Tanpa mention yang menunjuk akun penerima, pastikan nol panggilan model, pencarian produk, indikator mengetik dan kiriman, termasuk pesan lanjutan, pesan dalam satu rangkaian, kutipan iklan, teks nama biasa, mention anggota lain, grup baru dan jadwal aktif. Dengan mention valid, hanya akun yang disebut dan diizinkan yang menjawab. Uji juga anggota dan grup yang dikecualikan, serta perubahan izin sebelum kirim.
  - [x] **Konfigurasi lama.** Uji `require_mention=false` global dan per grup serta `allow_silent=true`, termasuk setelah restart. Pada kandidat, nilai lama tidak boleh menghapus kewajiban mention atau membuat chatbot memilih diam. Perbarui skema tool, petunjuk skill dan skenario lama yang secara eksplisit mengandalkan kedua opsi itu. Pertahankan perintah manual dan posting terjadwal.
  - [x] **Izin dan pengambilalihan.** DM yang diizinkan tidak memerlukan mention. Uji sapaan, ucapan terima kasih, pertanyaan produk dan pesan biasa tanpa penilai relevansi atau pilihan acak. Bedakan “Ini bot?” dari “Saya ingin bicara langsung dengan pemilik”. Uji satu penutup bila diatur, jeda, lanjut, dan kontak lain yang tetap dilayani. Jangan memicu pengambilalihan hanya karena perlu bantuan Dyra.
  - [x] **Instruksi.** Uji [delapan cakupan persona](2026-12-18-chatbot-persona-prd.md#cakupan-yang-diminta) di `checks/test_contact_access.py`, termasuk daftar gabungan dan beberapa akun. Instruksi spesifik mengatur jawaban tanpa membuka izin atau melewati mention. Pertahankan perintah pemilik.
- [x] **3. Hubungkan kebutuhan informasi ke Dyra.** Di `products.py`, `catalog_sources.py`, `live_catalog.py`, `customers.py` dan `chatbot.py` pisahkan sumber, instruksi, fakta publik, pembaca dan waktu baca. Uji B1–B3 di `checks/test_sales_catalog.py`, `checks/test_catalog_sources.py` dan `checks/test_live_catalog.py`. Tambahkan riwayat pemilik, garansi toko, sumber yang diganti saat menunggu, dua pembeli bersamaan dan alat nonterminal. Hanya informasi yang diminta boleh memicu pencarian. Lihat [matriks sumber](#tahap-3-sumber-informasi-produk).
- [x] **4. Serahkan transaksi ke Dyra.** Di `chatbot.py`, `checkout.py`, `orders.py` dan `fulfillment.py` bedakan permintaan informasi, pesanan, bukti dan hasil untuk pemesan. Uji C1–C2 di `checks/test_checkout.py`, `checks/test_payment_boundaries.py` dan `checks/test_fulfillment.py`. Pada kedua jalur baca, permintaan beli dan bukti sampai ke Dyra. Uji bahwa gambar bukti tidak masuk ke model chatbot, bukti cocok tetap berbeda dari pembayaran lunas dan bukti saja tidak memicu pengiriman. Tanpa hasil Dyra tidak terjadi checkout pemasok atau penyerahan. Uji bukti salah, dua nilai sama, pembayaran belum pasti, barang sendiri, pembelian bersaldo, DM privat dari grup, hasil salah akun, jeda saat debit dan pemulihan. Satu hasil untuk satu pemesan tanpa memasukkan isinya ke model tamu.
- [x] **5. Perbarui sumber sesuai instruksi.** Di `products.py`, `live_catalog.py` dan `fulfillment.py` kaitkan perubahan dengan ID transaksi dan aturan pemilik. Uji D1 di `checks/test_live_catalog.py` dan `checks/test_fulfillment.py`. Untuk stok 10 dan dua unit terjual, manual tetap 10 sampai perintah pemilik, otomatis menjadi 8 pada tujuan yang dipilih. Uji nilai pemasok yang sudah 8, penulisan gagal atau respons hilang, penjualan serentak, pembacaan lama, pengaturan harga terpisah, dan hasil setelah restart. Jangan mengulang pembelian untuk memperbaiki penulisan.
- [x] **6. Periksa seluruh alur.** Selaraskan permukaan tool di `__init__.py`, skill bawaan, README dan panduan dengan perilaku yang telah diuji. Jalankan kedua suite Python dan bridge dari arsip bersih. Ulangi instalasi, pembaruan, disable, enable dan pemulihan pada profil simulasi. Pertahankan pairing, model chatbot, DM Hermes, izin per akun, penjadwalan, iklan, status, pengiriman eksplisit dan riwayat setiap akun. Pastikan tidak ada konfirmasi tambahan atau aturan bisnis khusus platform.

## Hasil kandidat lokal

**19 Desember 2026, kode `4a6cf87` di cabang `work/whatsapp-control`.** Arsip Git bersih, macOS 27.2.1 arm64, HOME dan HERMES_HOME sementara, basis data terisolasi. Pengujian memakai data rekaan dan transpor simulasi. Tidak ada perubahan ke kode sumber Hermes, profil aktif, QR asli, akun pembayaran atau pemasok.

| Perbandingan | Hasil |
| --- | --- |
| Seluruh suite `f35304e` → `4a6cf87` | `python -m unittest discover -s checks` meningkat dari 354 menjadi 421 tes lulus, masing-masing di Python 3.12.15 serta 3.14.9. `npm run check` dan 24 tes `node --test checks/test_bridge.mjs` lulus di Node 22.23.5 pada kedua arsip. |
| Penerima dan cakupan | Dari 20 kasus tambahan pada `f35304e`, dua lulus, 15 gagal dan tiga operasi belum didukung. Semua lulus di kode perutean `5357233`. Tambahan di `5444db4` mencakup mode chat sendiri, daftar penerimaan bridge, LID angka polos serta pengecualian DM berurutan. Pesan lintas akun penjual masih bisa mendapat balasan biasa, tanpa menjadi pesanan pembeli. |
| Pencarian | Delapan dari sembilan kasus awal di `checks/test_dynamic_facts.py` belum berhasil di `f35304e`. Kesembilan lulus di `45d296e`. Pemeriksaan tambahan mencakup asal baris, akses hanya ke sumber relevan, hasil terbalik, instruksi riwayat, harga tetap, atribut publik dan pembelian lanjutan. |
| Transaksi | 15 dari 78 kasus terarah gagal di `f35304e`. Semua lulus pada integrasi `111c7f0`. Kasus tambahan di `5444db4` mencakup penerima berbeda, bukti terlambat, kutipan foto bukti setelah restart, laporan tanpa pesanan dan perubahan identitas anggota grup. |
| Perubahan data | Empat dari lima kasus awal stok gagal di `f35304e`, kelimanya lulus di `6a1acc9`. `e642102` menguji jawaban tujuan yang bertentangan, penggantian produk, perubahan prioritas, dan waktu baca per atribut. |
| Kompatibilitas | `checks/check_hermes_api.py` lulus dengan manifest acuan CI `422ad18618` dan Hermes `bfc3c81caa`. Di lingkungan Python Hermes, 15 tes perutean lulus. `hermes_yaml.safe_load` membaca konfigurasi sementara. `StreamJsonEmitter` asli menghasilkan peristiwa pencarian sesi rekaan yang dibaca Control sebagai stok 3 ditambah 10 menjadi 13. |
| Siklus plugin | Hermes CLI 1.0.6 dengan repositori Git lokal dan profil sementara. Pemindaian awal menolak frasa Indonesia di bagian riwayat. Setelah redaksi diperjelas di `8c45bdf`, 12 tahap lulus dengan pemindai tetap aktif. Dua akun tetap terhubung tanpa QR tambahan setelah pembaruan, pemulihan dan instalasi ulang. Skill dan 71 aksi tersedia saat aktif. Status nonaktif dan penghapusan menampilkan nol aksi. |

**Batas pengujian.** Hasil ini menguji keputusan serta perpindahan data melalui protokol Hermes. Belum ada percakapan model nyata, WhatsApp nyata, akses pemasok, penulisan ke sumber milik pemilik atau transaksi uang. Hasil sumber eksternal memerlukan akses Hermes yang sesuai. Jika dua perangkat belum mengenali nomor di balik suatu LID, aturan berbasis nomor belum dapat dicocokkan. Keputusan akses gateway mengikuti profil penerima dan data yang tersedia pada saat pemeriksaan. Plugin tidak mengubah kebijakan gateway.

**Pilihan sementara.** Hasil pencarian produk yang belum tercatat dipakai untuk menjawab dan untuk pesanan terkait. Pertanyaan lanjutan menggunakan riwayat pembeli yang diizinkan serta memeriksa ulang harga. Penyimpanan produk permanen dilakukan lewat `save_product`. Penjualan yang belum memiliki arahan pembaruan tetap mengikuti perhitungan stok lokal yang sudah ada. Menulis ke sumber lain memerlukan arahan pemilik.

## Riwayat enam tahap terdahulu

Tahap awal merujuk [PRD penjualan](2026-12-19-whatsapp-control-sales-prd.md#tahapan-terdahulu-yang-menjadi-pembanding). Titik awal `f74130f`, pemasangan `5a80cef`. Gunakan worktree Control. Pertahankan API lama, akun, akses, jadwal, profil, data dan jalur Baileys. Jangan ubah Hermes atau plugin lain. Pakai data, penyedia dan transaksi simulasi. Perintah jelas langsung berlaku. Setiap tahap memakai tes pembanding, tes gagal sebelum perbaikan, pemeriksaan regresi, peninjauan dan commit.

### Task 1. Akun dan tujuan

- [x] Uji A, B, K pada fixture di checks. Tiga penautan bersamaan menyimpan QR yang tepat. Satu akun offline tidak memblokir pengiriman serentak ke akun lain. Pastikan penautan bersamaan dengan identitas sama, unlink dan cleanup tidak merusak sesi. Pertahankan urutan pekerjaan di satu akun, tanda terima, pengiriman berjadwal dan deduplikasi.
- [x] Di service.py dan cli.py, pisahkan nama tampilan bebas dari ID Baileys stabil. Tampilkan nama pada status, dukung pemilihan dengan nama, penamaan saat pairing dan ganti nama melalui tool tanpa scan ulang. Pertahankan label lama, default tunggal dan identitas saat restart. Gunakan QR per permintaan dengan label yang sesuai. Rapikan contoh di README dan after-install.
- [x] Di service.py, settings.py dan __init__.py dukung pasangan akun ke daftar chat dalam satu instruksi persona atau kebijakan percakapan. Jika daftar kontak berbeda jangan gabungkan target. Jaga pemakaian lama untuk memilih satu daftar bersama secara eksplisit. Pertahankan akses pemilik, alias LID, kebijakan DM dan grup. Jalankan suite penuh Python dan uji Node bila mengubah bridge.

### Task 2. Katalog, harga, kecocokan

- [x] Uji C, D, E, H, J dan L. Perluas products.py dan customers.py dengan katalog privat dan bersama, tautan per akun, SKU dan varian, biaya dan harga per akun, garansi dan atribut publik. Pertahankan ID serta minat dan perjanjian yang ada. Cegah kebocoran modal dan data privat.
- [x] Hubungkan aksi pemilik di __init__.py, settings.py dan service.py. Batalkan atau perbarui jawaban yang menjadi usang di chatbot.py tanpa mengulang efek. Uji perubahan stok 5 ke 0, harga baru, interupsi, kutipan dan produk tak dikenal.

### Tahap 3. Sumber informasi produk

**Temuan pada `f35304e`.** [Pembaca katalog](../../../catalog_sources.py) memilih cara membaca berdasarkan jenis sumber. Berkas, Sheets, Drive dan pemanggilan alat terdaftar menggunakan pembaca otomatis. Hanya pilihan Telegram yang memulai tugas agen utama. Jalur itu mengharuskan bot, kueri, penjual, judul, varian dan hasil dari terminal. [Pemilihan produk](../../../products.py) berawal dari daftar yang sudah tersimpan. [Pembaruan katalog](../../../customers.py) berjalan untuk produk yang cocok sebelum chatbot menyusun jawaban. Karena itu, uji stok satu pemasok belum membuktikan kebebasan memilih cara pencarian atau kemampuan mencari barang yang belum tersimpan.

**Pembanding 19 Desember 2026.** Arsip bersih `f35304e` di macOS arm64 lulus 354 tes pada masing-masing Python 3.12.15 dan 3.14.9 serta 24 tes Node 22.23.5. Perilaku yang dipertahankan mencakup profil dan pairing, harga per akun, katalog bersama, data privat, jadwal, interupsi dan satu balasan ke chat asal. Konfigurasi lama yang meminta Dyra memeriksa Telegram harus tetap berfungsi. Angka ini berlaku untuk versi lama.

**Catatan pembahasan sumber**

1. Pemilik memilih sumber, pembaca, pemicu dan tujuan pembaruan secara terpisah. Gunakan contoh perintah sehari-hari dalam [PRD bagian 3](2026-12-19-whatsapp-control-sales-prd.md#3-sumber-dan-cara-memperoleh-informasi-produk).
2. Bahas cakupan katalog eksternal. Bila pemilik menunjuk satu toko, apakah semua barang di toko itu bisa dicari tanpa dicatat satu per satu? Bagaimana jika pemilik hanya ingin menawarkan produk tertentu?
3. Tentukan kapan hasil pencarian hanya dipakai untuk jawaban saat ini dan kapan boleh disimpan untuk dipakai lagi. Bahas apa yang berlaku jika pemilik tidak menentukan pilihan tersebut.
4. Cocokkan kebutuhan dengan pembaca dan alat yang sudah tersedia. Catat kebutuhan akses yang benar-benar belum tersedia per sumber. Hindari menetapkan daftar platform, format, nama alat atau kolom wajib untuk semua kasus.

**Kriteria untuk kandidat yang akan dibuat**

| Yang dibandingkan | Bukti yang dicari |
| --- | --- |
| Sumber sama, cara berbeda | Spreadsheet yang sama bisa dibaca otomatis tanpa tugas Dyra, lalu diperiksa Dyra saat pemilik mengubah cara pengecekan. |
| Cara sama, sumber berbeda | Ganti sumber dari berkas lokal ke layanan cloud, situs, API atau platform lain yang tersedia. Aturan pembacaan, harga dan akun lain tetap berlaku. |
| Permintaan ke Dyra | Uji melalui kemampuan Hermes yang sesuai, termasuk sumber yang tidak memakai terminal, bot, penjual atau varian. Pastikan hasil kembali ke chatbot yang meminta dan hanya chatbot itu yang membalas. |
| Beberapa fakta | Harga lokal dan stok dari Dyra. Pertanyaan harga saja tidak memicu cek stok. Pertanyaan keduanya menghasilkan satu jawaban. |
| Waktu dan kegagalan | Uji pembaruan manual, berkala dan saat ditanya. Bedakan stok nol, hasil tidak ditemukan dan sumber gagal. Hindari klaim stok dari data kedaluwarsa atau penggantian sumber di luar aturan pemilik. |
| Isolasi dan pengambilalihan | Dua pelanggan dari akun berbeda menanyakan barang yang sama. Harga, data privat, riwayat dan tujuan balasan tetap sesuai. Bila pemilik mengambil alih saat menunggu, balasan otomatis lama tidak terkirim. |
| Katalog dan izin | Mengubah sumber tidak mengaktifkan chatbot, mengubah izin DM atau grup, atau memicu pembelian. Aturan konfigurasi lama tidak berubah diam-diam. |

Catat bukti untuk tiap kasus berupa sumber yang digunakan, apakah Dyra dipanggil, informasi yang diterima chatbot, tujuan dan jumlah balasan. Gunakan contoh sintetis dan bedakan uji simulasi dari akses nyata. Lengkapi kasus produk yang belum tercatat dan penyimpanan hasil setelah keputusan diskusi dibuat.

### Task 4. Pesanan dan pembayaran

- [x] Uji F dan I. Simpan pesanan dan kebijakan toko, tujuan pembayaran, QRIS dan bukti terpisah. Uji kecocokan transaksi penerima untuk satu pesanan termasuk duplikat, transaksi serupa dan notifikasi terlambat. Jalur gambar pelanggan tidak memberi hak transaksi.

### Task 5. Pembelian dan penyerahan

- [x] Uji G, persaingan unit terakhir, saldo kurang, jeda, pemulihan debit ambigu dan pengiriman gagal. Hubungkan pemeriksaan ulang dan pembelian pemasok dengan hasil dan tanda terima Control. Buktikan pembayaran, debit, pengiriman dan statistik terpisah per pesanan.

### Task 6. Rilis

- [x] Bandingkan arsip bersih dan paket terpasang, uji lifecycle Hermes dalam profil terisolasi dengan data simulasi. Catat commit, lingkungan, uji gagal dan berhasil serta batas uji nyata. Perbarui petunjuk penggunaan. Jaga profil aktif tetap utuh.

## Riwayat pengujian kandidat di work/whatsapp-control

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
