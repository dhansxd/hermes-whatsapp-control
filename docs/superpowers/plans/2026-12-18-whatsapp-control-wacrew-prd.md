# PRD — DM harian, layanan pelanggan, dan iklan grup

**WhatsApp Control · Delapan tahap implementasi · 18 Desember 2026**

[Rencana utama](2026-12-03-whatsapp-control.md) · [PRD persona manual](2026-12-18-chatbot-persona-prd.md) · [Video pengantar](https://www.tiktok.com/@share_info_repo/video/7716553299939396870) · [Kode WACrew yang ditinjau](https://github.com/sumioshi/wacrew/tree/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc)

Pemilik mengelola percakapan pribadi dan jualan dari sesi Hermes yang memiliki akses Control. Dalam chat sehari-hari, chatbot perlu memahami rangkaian pesan dan memberi ruang saat pemilik mengambil alih. Dalam jualan, pemilik perlu tahu siapa yang menunggu dan produk mana yang ditanyakan, termasuk ketika pembeli mengutip iklan lama.

Dokumen ini menyimpan usulan awal dan referensi riset. Bagian “Saat ini” menggambarkan kode sebelum pengerjaan. Delapan tahap diterapkan pada cabang Control menggunakan kode sendiri. Semua contoh memakai data rekaan. Lihat [panduan penggunaan](../../layanan-pelanggan.md) serta [hasil uji dan batasnya](2026-12-03-whatsapp-control.md#control-delivery).

## Urutan implementasi

| Topik | Manfaat bagi pemilik | Asal gagasan |
| --- | --- | --- |
| [1. Persona manual](#1-persona-manual) | Memilih gaya balasan untuk tiap percakapan | PRD Control yang sudah ada |
| [2. Pengambilalihan](#2-pengambilalihan-dan-kelanjutan-percakapan) | Menangani pelanggan sendiri tanpa disela dan tanpa kehilangan kesepakatan | Control, WACrew, dan usulan baru |
| [3. Cara membalas](#3-cara-membalas-pesan) | Menjawab satu rangkaian pesan secara utuh | Adaptasi WACrew dan pengaturan ritme |
| [4. Gaya tulis](#4-gaya-tulis-dari-pesan-pemilik) | Mengurangi kebutuhan menulis persona dari nol | Adaptasi WACrew untuk bahasa pemilik |
| [5. Kotak masuk](#5-pelanggan-yang-menunggu) | Menemukan pelanggan dan pertanyaan yang terlewat | Antrean, label, dan catatan WACrew |
| [6. Pengetahuan produk](#6-produk-dan-informasi-pelanggan) | Memberi jawaban berdasarkan data jualan yang berlaku | Usulan Control dengan referensi memori WACrew |
| [7. Iklan grup](#7-iklan-grup-dan-status) | Menangani balasan atas iklan tertentu di grup ramai | Usulan Control dengan referensi kutipan WACrew |
| [8. Tindak lanjut](#8-tindak-lanjut-dan-laporan) | Menepati janji dan mengetahui kapan perlu turun tangan | Penjadwalan Control dan draf WACrew |

## Perilaku yang tetap berlaku

- Hermes memahami instruksi pemilik. Tool Control menjalankan aksi yang dipilih dan mengembalikan hasil. Perintah yang jelas tetap langsung berjalan tanpa validator maksud, pemeriksa LLM kedua, atau konfirmasi tambahan.
- Pertahankan kode inti Hermes, profil yang digunakan, pairing, pemilihan model, akun default, koneksi ulang, dan pengelolaan plugin melalui Hermes. WhatsApp Live tetap terpisah.
- Pertahankan kebijakan balas per akun, kontak dan grup, pengecualian, mention, jadwal, serta jeda manual. Perubahan persona tidak membuka akses balas. Riwayat tetap terpisah per akun dan chat.
- Chatbot tamu saat ini menjawab dengan teks tanpa tool dan tanpa memori pemilik. Reaksi atau pengiriman media otomatis memerlukan pembahasan tersendiri. Pemilik tetap bisa memerintahkan pengiriman manual.
- Gunakan sesi Hermes yang ada. Panel web, server MCP, kantor virtual, dan pemasangan WACrew tidak termasuk usulan. Mode konfirmasi bawaan WACrew dan aturan penolakan teksnya tidak dibawa ke Control.

### Revisi penerima balasan, 19 Desember 2026

Target terbaru ada di [aturan percakapan per akun](2026-12-19-whatsapp-control-sales-prd.md#21-siapa-yang-menjawab). DM yang dilayani Hermes bawaan pada nomor yang sama tetap ditangani Hermes. Semua nomor yang berhak menghubunginya diperhitungkan. Chatbot tidak menyela atau mengirim pesan pairing. Memilih semua DM mencakup nomor tersimpan dan nomor baru. Pemilik bisa langsung mengecualikan satu atau beberapa nomor meski belum tersimpan dan belum pernah mengirim DM. Nomor lain yang belum tersimpan tetap dilayani. Pemilik dapat mengecualikan grup atau anggota. Setiap balasan otomatis di grup wajib dipicu mention WhatsApp kepada akun penerima. Instruksi global, per nomor dan per grup tetap mengatur isi jawaban. Periksa [hasil simulasi](2026-12-19-sales-delivery.md#penentuan-penjawab) sebelum menganggap fitur tersebut lengkap.

## 1. Persona manual

**Acuan.** Control memakai satu [instruksi per akun](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/chatbot.py#L617-L643). [PRD persona](2026-12-18-chatbot-persona-prd.md) merinci delapan cakupan, cara mengubah, menambah, melihat, menyamakan dan menghapus instruksi.

**Contoh penerimaan.** “Pakai bahasa Jawa ngoko di DM Rina dan Dika. Di grup Toko, jawab sebagai admin.” Saat Rina menulis di grup Toko, chatbot memakai persona grup. Pengaturan DM dan grup lain tidak berubah.

**Implementasi tahap pertama.** Instruksi bertingkat berlaku secara bawaan. Pemilik bisa memilih “pakai persona ini saja” dan meminta instruksi yang berlaku beserta asalnya. Lihat [cara instruksi digabungkan](2026-12-18-chatbot-persona-prd.md#cara-instruksi-digabungkan). Hasil tahap berikutnya tercatat di [rencana pelaksanaan](2026-12-18-control-delivery.md).

## 2. Pengambilalihan dan kelanjutan percakapan

**Saat ini.** [Balasan manual di DM](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/chatbot.py#L528-L557) memicu jeda 30 menit dari balasan manual terbaru. Saat `handoff_seconds` aktif, model bisa mengenali permintaan bicara dengan manusia. [Jalur handoff](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/chatbot.py#L617-L665) menjeda DM tanpa pesan penutup. [Riwayat chatbot](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/chatbot.py#L441-L462) mencatat pertukaran dengan chatbot. Balasan manual selama jeda belum otomatis masuk ke riwayat itu.

**Usulan.**

- Saat pelanggan meminta admin asli, kirim satu pesan penutup sesuai persona, misalnya “Baik, Kak. Saya berhenti membalas dulu supaya admin bisa melanjutkan di sini.” Lalu diam di chat itu. Bedakan permintaan ini dari pertanyaan “Ini bot?” atau pembicaraan umum tentang AI.
- Pemilik bisa memilih lama jeda, memperpanjang, melanjutkan lebih awal, atau membiarkan chatbot diam sampai diaktifkan kembali. Bahas durasi jeda untuk satu kontak, beberapa kontak, dan seluruh DM, termasuk saat pemilik membalas manual.
- Jika pemilik menginginkan pemberitahuan, kirim ringkasan permintaan dan status jeda ke DM pemilik. Jangan mengklaim admin sudah menerima permintaan jika pengiriman pemberitahuan belum berhasil.
- Jika pemilik membalas saat AI masih menyusun atau mengirim beberapa pesan, hentikan bagian yang belum terkirim. Saat aktif lagi, gunakan konteks relevan dari chat yang sama. Pesan selama jeda tidak diputar ulang sebagai permintaan baru.

**Contoh penerimaan.** Pemilik menyepakati Rp14,5 juta secara manual setelah chatbot menyebut Rp15 juta. Ketika pembeli mengirim pesan baru setelah jeda, chatbot mengenali kesepakatan terakhir. Setelah restart, tidak ada pesan penutup ganda atau balasan tertunda. Kontak lain tetap dilayani.

**Referensi.** [Deteksi operator dan pertanyaan tentang AI](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/estilo/identidade.ts#L159-L209), [panduan pengembalian kendali](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/.claude/skills/autonomo/SKILL.md#L90-L100) dan [pembatalan pengiriman](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/vigia.ts#L33-L57). Aturan waktu WACrew berbeda dari Control. Pesan penutup satu kali dan pemulihan konteks di Control adalah usulan.

**Untuk dibahas.** Kapan chatbot kembali aktif, apa isi pemberitahuan pemilik, dan bagaimana jika pesan penutup gagal? Jika handoff diperluas ke grup, apakah jeda berlaku untuk anggota yang meminta atau seluruh grup?

## 3. Cara membalas pesan

| Kebutuhan | Hasil yang diusulkan | Referensi kode |
| --- | --- | --- |
| Pesan beruntun | Gabungkan “Mas”, “Vario hitam”, “masih ada?” dari pengirim yang sama menjadi satu pertanyaan. Pertimbangkan foto dan transkrip pesan suara yang menyertainya. | [rajada.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/rajada.ts), [conversa.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/estilo/conversa.ts) |
| Pengirim masih mengetik atau merekam | Gunakan sinyal yang tersedia. Jika informasi baru masuk, sesuaikan jawaban sebelum dikirim. Ketika sinyal hilang, percakapan tetap bisa berlanjut. | [vigia.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/vigia.ts#L59-L73), [gateway.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/whatsapp/gateway.ts#L905-L918) |
| Ritme balasan | Bahas tanda sudah dibaca, indikator mengetik, satu atau beberapa gelembung pesan, serta jeda sesuai persona. | [baloes.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/baloes.ts), [latencia.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/latencia.ts), [presenca.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/presenca.ts) |
| Reaksi dan koreksi | Atas perintah pemilik, beri 👍 pada pesan tertentu atau edit teks yang sudah dikirim jika WhatsApp masih mengizinkan. | [sendReaction dan editText](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/whatsapp/gateway.ts#L383-L405), [pemilihan pesan](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/reagir-alvo.ts) |
| Keputusan membalas | Gunakan izin nomor, grup, jadwal dan jeda yang berlaku. Chatbot tidak memilih diam berdasarkan topik atau dugaan percakapan selesai. Pertahankan pengenalan permintaan langsung untuk bicara dengan pemilik. | [Pengambilalihan DM](#2-pengambilalihan-dan-kelanjutan-percakapan) |

**Contoh penerimaan.** Dua orang masing-masing me-mention akun yang sama di grup. Pertanyaan mereka tetap terpisah. Pesan berikutnya tanpa mention tidak memicu balasan. Jika pemilik menyela setelah bagian pertama dikirim, bagian kedua dibatalkan dan bagian pertama tidak dikirim ulang.

**Untuk dibahas.** Kapan rangkaian dianggap selesai? Apakah persona menentukan pemecahan pesan, tanda sudah dibaca, dan penggunaan emoji?

## 4. Gaya tulis dari pesan pemilik

**Usulan.** “Pelajari caraku membalas Rina selama 30 hari terakhir.” Gunakan pesan manual yang dapat dikenali asalnya. Pisahkan pesan pemilik, chatbot, dan pihak lain. Amati sapaan, dialek, singkatan, tawa, emoji, tanda baca, panjang pesan, dan kebiasaan mengirim beberapa pesan. Bedakan konteks pribadi dan pekerjaan. Sesuaikan contoh untuk bahasa Indonesia dan Jawa.

**Contoh penerimaan.** Pesan otomatis yang berulang tidak ikut membentuk gaya pemilik. Profil DM Rina tidak membawa isi chat pribadi ke grup Toko. Jika riwayat yang tersedia hanya sebagian, hasil menyebutkan rentang yang benar-benar dianalisis.

**Referensi.** [Pemilahan asal dan pengukuran](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/voz/medir.ts), [pembuatan profil](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/voz/gerar.ts#L48-L80), [pola per chat](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/estilo/contexto.ts#L37-L63) dan [asal pesan](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/whatsapp/origem.ts). WACrew mengukur kebiasaan menulis. Penyesuaian bahasa dan penerapan ke delapan cakupan persona perlu dirancang di Control.

Pola yang dicatat di [tells.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/estilo/tells.ts) dan [revisar.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/estilo/revisar.ts) bisa menginspirasi contoh gaya bahasa yang menghindari pembukaan kaku, permintaan maaf berulang dan balasan identik. Gunakan sebagai bahan penyusunan persona tanpa menyalin validator pengiriman.

**Untuk dibahas.** Riwayat mana yang boleh dipakai, apakah profil dibuat sekali atau diperbarui, dan bagaimana pemilik mengoreksi hasilnya? Tentukan hubungannya dengan persona manual dan perilaku saat riwayat dimatikan.

## 5. Pelanggan yang menunggu

**Usulan.** Pemilik bisa bertanya “Siapa yang belum aku balas sejak kemarin?” Hermes menampilkan kontak, waktu tunggu sejak pertanyaan pertama yang belum dijawab, topik, dan hal yang masih perlu ditangani. Pemilik bisa menandai selesai, menambahkan catatan atau label seperti calon pembeli, nego, menunggu pembayaran, DP, lunas, pelanggan lama, atau reseller.

- Pisahkan pelanggan yang menunggu jawaban dari pembeli yang sedang ditunggu kabarnya. Pertanyaan baru membuka kembali percakapan yang sudah ditandai selesai.
- Tampilkan pertanyaan yang terlewat saat satu pesan berisi beberapa permintaan. “Berapa harganya, ada foto dan bisa COD?” masih menyisakan dua hal jika baru harga yang dijawab.
- Sediakan pencarian isi chat dan transkrip pesan suara. Pencarian berdasarkan makna seperti “siapa yang menawar sekitar Rp18 juta minggu lalu?” adalah usulan lanjutan. Sertakan rujukan pesan asal agar pemilik bisa memeriksa hasil.

**Contoh penerimaan.** Pembeli menunggu sejak pukul 09.00 lalu mengirim pengingat pukul 10.00. Antrean tetap menghitung sejak pukul 09.00. Balasan penutup “terima kasih” saja tidak otomatis menjadi pertanyaan baru.

**Referensi.** [inbox.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/inbox.ts#L58-L159) menghitung waktu tunggu. [caixa-de-entrada.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/caixa-de-entrada.ts) menyusun antrean. [triage.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/triage.ts#L15-L29) menyimpan label, catatan dan status. [busca.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/busca.ts) dan [transcribe.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/transcribe.ts) memberi contoh pencarian dan transkripsi. Mendeteksi pertanyaan yang baru dijawab sebagian memerlukan logika tambahan.

**Untuk dibahas.** Apakah pemilik ingin melihat semua chat atau hanya yang dipilih? Informasi apa yang disimpan agar pencarian dan antrean tetap berguna tanpa mengarsipkan semua percakapan?

## 6. Produk dan informasi pelanggan

Ikuti [pemisahan informasi dari transaksi](2026-12-19-whatsapp-control-sales-prd.md#4-dari-pertanyaan-sampai-produk-diterima). Akses langsung hanya memberikan informasi publik. Pesanan dan bukti pembayaran diteruskan ke Dyra pada kedua jalur baca. Sesudah Dyra memastikan lunas dan menyediakan barang untuk pemesan itu, chatbot meneruskan hasil melalui Control.

**Usulan baru.** Pemilik bisa mengelola informasi produk lewat Hermes. Contoh untuk kendaraan meliputi nama, tahun, warna, jarak tempuh, kondisi, harga, lokasi, ketersediaan, foto, dan video. Pisahkan informasi yang boleh dipakai untuk menjawab pembeli dari harga modal, catatan pemasok, keuntungan, dan batas negosiasi internal.

- Ingat produk yang diminati pelanggan serta kesepakatan yang relevan di chat itu. Catatan internal pemilik tetap terpisah dari konteks chatbot tamu.
- Saat pembeli meminta foto, pemilik tetap dapat mengirimkannya melalui Control. Opsi chatbot mengirim media produk secara otomatis akan memperluas perilaku teks yang berlaku sekarang.
- Pemilik dapat meminta pemberitahuan untuk situasi tertentu, misalnya pembeli siap COD, ingin membayar DP, atau sudah sampai di lokasi. Bedakan pernyataan pelanggan dari pembayaran yang telah diverifikasi.

**Contoh penerimaan.** Dua kendaraan serupa memiliki harga berbeda. Pembeli menanyakan unit hitam. Jawaban memakai data unit hitam. Harga modal tidak masuk ke konteks chatbot. Bila pemilik memilih pembaruan otomatis saat terjual, pertanyaan berikutnya memakai status terbaru.

**Referensi.** [memory.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/memory.ts#L6-L23) memberi contoh catatan yang dikurasi per percakapan. Gunakan gagasan pemisahan konteksnya. Memori pribadi Hermes tetap milik pemilik. [Panduan penjualan WACrew](https://wacrew.com.br/en/whatsapp-automation-for-ecommerce/) menjelaskan batas dukungan produk. Katalog dan keterkaitan dengan iklan merupakan usulan Control.

**Keputusan pemilik.** Aturan sumber, pembaca, pembaruan otomatis atau manual, dan tujuan penulisan bisa berubah lewat Hermes. Bila informasi yang diperlukan belum siap, chatbot meminta bantuan Dyra sesuai arahan pemilik. Pengambilalihan oleh manusia tetap mengikuti aturan tersendiri.

## 7. Iklan grup dan Status

**Saat ini.** Control mendukung pengiriman pesan, media, penerusan, Status, dan penjadwalan. [Catatan operasi](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/operations.py#L188-L232) menyimpan ID pesan keluar. [Cache pesan terbaru](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/bridge.mjs#L161-L162) dibatasi 200 pesan dan 10 menit. [Pembacaan kutipan gambar](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/bridge.mjs#L470-L505) mengacu ke pesan asli yang tersedia. Iklan yang dibalas beberapa hari kemudian perlu cara lain untuk mengenali produknya.

| Usulan | Contoh penggunaan dan hasil yang diharapkan |
| --- | --- |
| Materi iklan tersimpan | “Simpan foto, video dan deskripsi ini sebagai Vario Hitam.” Gunakan kembali materi melalui perintah untuk grup atau Status. |
| Kumpulan tujuan | “Posting Vario Hitam ke kumpulan Jual Beli Jember besok pagi.” Kumpulan dapat berisi grup atau kontak pilihan. Tujuan yang sama hanya menerima satu kiriman untuk operasi tersebut. |
| Balas khusus iklan | “Di grup ini hanya layani yang membalas iklanku.” Simpan hubungan akun, grup, dan ID pesan iklan dengan produk agar tetap tersedia setelah restart. Saat pembeli mengutip iklan dan me-mention akun toko sambil bertanya “Masih ada?”, gunakan produk yang dirujuk. Obrolan lain tetap berjalan tanpa balasan bot. |
| Grup ramai | Saat Rina bertanya, ketikan Dika tidak menghentikan jawaban untuk Rina. Jika Rina menambahkan informasi, perbarui jawaban. Jika pemilik mengambil alih, ikuti kebijakan yang dipilih. |
| Perubahan harga dan stok | “Vario Hitam terjual, hentikan semua jadwal iklannya.” Batalkan jadwal terkait yang belum berjalan. Jawaban atas iklan lama memakai status terbaru. Bedakan materi yang sudah terbit dari kiriman yang masih terjadwal. |
| Statistik per iklan | “Iklan mana yang paling banyak ditanyakan?” Bedakan jumlah balasan, pembeli unik, dan penjualan yang benar-benar tercatat. Tampilkan hanya hubungan yang bisa ditelusuri. |

**Contoh penerimaan.** Pasang dua iklan di grup yang sama. Setelah cache berakhir dan gateway dimulai ulang, kutipan dengan mention akun toko atas iklan pertama tetap merujuk produk pertama. Obrolan umum dan kutipan iklan orang lain tidak memicu balasan khusus iklan. Jika hubungan pesan dan produk tidak diketahui, jangan menebak produk dari kiriman terakhir.

**Referensi.** [mapper.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/whatsapp/mapper.ts#L520-L535) membaca isi dan pengirim kutipan. [perfil.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/perfil.ts#L130-L157) memilih anggota yang sedang dilayani. [vigia.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/src/humano/vigia.ts#L33-L73) mengatur interupsi. [Laporan dan perbaikan grup ramai #219](https://github.com/sumioshi/wacrew/pull/219) menjelaskan kasus pesan yang terus tertunda. Pemetaan iklan ke produk, kumpulan tujuan, dan statistik merupakan usulan baru.

Kutipan iklan dan setiap pertanyaan lanjutan di grup wajib menyebut akun toko dengan mention WhatsApp. Pengecualian dan jadwal grup tetap berlaku. **Untuk dibahas.** Jika harga berubah, apakah materi terjadwal mengikuti harga terbaru atau mempertahankan salinan awal?

## 8. Tindak lanjut dan laporan

| Usulan | Contoh perintah | Hasil yang diharapkan |
| --- | --- | --- |
| Draf pribadi | “Buatkan balasan untuk pembeli ini, aku yang kirim.” | Hermes menampilkan draf di DM pemilik. Tidak ada pesan keluar ke pembeli. |
| Tindak lanjut bersyarat | “Besok sore hubungi peminat Vario yang belum membalas.” | Periksa kondisi lagi saat jatuh tempo. Lewati pembeli yang sudah merespons. |
| Janji pelanggan | “Ingatkan aku sebelum Rina datang besok jam sembilan.” | Ingatkan pemilik sesuai waktu setempat. Bedakan pengingat pemilik dari pesan ke pelanggan. |
| Laporan harian | “Setiap malam laporkan pembeli baru dan yang masih menunggu.” | Ringkas pertanyaan terbuka, permintaan manusia, dan janji yang perlu ditangani di DM pemilik. |
| Mode sementara | “Selama aku tidur layani pelanggan toko. Besok pagi aku ambil alih.” | Gunakan jadwal yang sudah ada. Setelah interval berakhir, chat mengikuti kebijakan pemilik. |

**Referensi.** [copilot.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/copilot.ts#L78-L100) menyiapkan ringkasan dan draf tindak lanjut. [novidades.ts](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/web/lib/novidades.ts) membantu menemukan pesan baru. Control sudah dapat [melihat dan membatalkan jadwal](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/service.py#L413-L421). Pengiriman bersyarat serta laporan berkala adalah usulan tambahan.

**Contoh penerimaan.** Pembeli menjawab ketika gateway sedang terputus. Setelah tersambung, periksa perkembangan chat sebelum meneruskan tindak lanjut. Pengingat untuk pemilik tidak terkirim ke pembeli. Kiriman yang sudah diterima server tidak dikirim dua kali.

**Untuk dibahas.** Apa yang dianggap respons pembeli? Apakah balasan manual pemilik, perubahan stok, atau penandaan selesai ikut membatalkan tindak lanjut? Pilih pemicu notifikasi dan jadwal laporan sesuai kebutuhan pemilik.

## Catatan sumber dan verifikasi

- Semua tautan berkas WACrew merujuk ke revisi `bbbd9f9`. Control dibandingkan dengan revisi `0543bae`. Peninjauan ini berdasarkan kode sumber. Belum ada pengujian integrasi kedua proyek.
- WACrew menggunakan TypeScript dan [Baileys ^7.0.2](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/package.json). Control menggunakan Python, JavaScript dan [Baileys 7.0.0-rc14](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/package.json). Tinjau kecocokan fungsi dan pengujian sebelum memilih bagian yang akan diadaptasi. Untuk penggunaan ulang kode, periksa [LICENSE](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/LICENSE) dan [NOTICE](https://github.com/sumioshi/wacrew/blob/bbbd9f91d87735eded9fe4374cf98cf0878cf1cc/NOTICE) WACrew serta pertahankan atribusi yang relevan.
- Saat topik dipilih untuk implementasi, gunakan skenario di atas dengan data sintetis. Bandingkan perilaku yang harus dipertahankan pada commit acuan yang berfungsi dan kandidat. Untuk bug, reproduksi kegagalan pada versi bermasalah. Catat commit, lingkungan, hasil dan batas pengujian di rencana utama.
- Periksa kembali akun tunggal dan multiakun, alias nomor dan LID, isolasi riwayat, balasan manual, jadwal dan zona waktu, koneksi ulang, tanda terima, serta pencegahan kirim ganda. Bedakan bukti simulasi, penerimaan oleh server WhatsApp, dan pesan yang benar-benar terlihat di perangkat penerima.
