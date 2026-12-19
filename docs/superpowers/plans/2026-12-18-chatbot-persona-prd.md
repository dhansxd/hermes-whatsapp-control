# PRD — Persona chatbot per kontak dan grup

**Persona manual · 18 Desember 2026 · WhatsApp Control**

Status implementasi dan hasil pengujian ada di [rencana WhatsApp Control](2026-12-03-whatsapp-control.md#manual-chatbot-personas).

Lihat juga [cara mempelajari gaya tulis dari balasan manual](2026-12-18-whatsapp-control-wacrew-prd.md#4-gaya-tulis-dari-pesan-pemilik). Profil gaya terapan dibaca sebelum instruksi manual. Instruksi manual pemilik mendapat prioritas.

## Tujuan

Pemilik bisa memberi instruksi kepada chatbot lewat Hermes agar cara membalas sesuai dengan percakapan. Misalnya, Rina mendapat jawaban dalam bahasa Jawa ngoko saat mengirim DM. Ketika Rina menulis di grup Toko, chatbot menjawab dengan gaya profesional yang dipilih untuk grup Toko.

Pada [versi acuan `0543bae`](https://github.com/dhansxd/hermes-whatsapp-control/blob/0543bae8b1bf2c3893f773388bf5b6f652f64dcf/chatbot.py#L618-L649), semua percakapan chatbot dalam satu akun menggunakan nilai `instructions` yang sama. Pemilik ingin mengatur bahasa, dialek, sapaan, nada, panjang jawaban, dan penggunaan emoji untuk percakapan yang dipilih. Instruksi ditulis dalam teks bebas.

## Cakupan yang diminta

Setiap contoh merupakan perintah tersendiri. Pemilik bisa memilih beberapa tujuan dalam satu perintah tanpa mengatur setiap chat satu per satu.

| Sasaran | Contoh perintah pemilik |
| --- | --- |
| Satu kontak | “Kalau Rina DM, jawab pakai bahasa Jawa ngoko.” |
| Beberapa kontak | “Untuk DM Rina dan Dika, jawab santai seperti teman dekat.” |
| Semua DM | “Di semua chat pribadi, sapa dengan sopan dan jawab singkat.” |
| Satu grup | “Di grup Toko, jawab sebagai admin yang profesional.” |
| Beberapa grup | “Di grup Toko dan Gudang, jawab langsung ke inti tanpa emoji.” |
| Semua grup | “Di semua grup, pakai bahasa Indonesia dan hindari sapaan panjang.” |
| Gabungan kontak dan grup | “Untuk DM Rina dan Dika serta grup Toko dan Gudang, gunakan gaya layanan pelanggan.” |
| Semua DM dan grup | “Di seluruh percakapan akun ini, jawab dengan ramah dan bahasa sehari-hari.” |

“Semua” berlaku juga untuk chat baru di cakupan tersebut. Pengaturan tetap terpisah per akun WhatsApp yang tertaut. Persona DM seseorang hanya berlaku di DM dengannya. Di grup, persona mengikuti grup tempat pesan masuk.

## Perilaku yang harus dipertahankan

- Hermes memahami perintah pemilik. WhatsApp Control langsung menjalankan tindakan yang dipilih Hermes dan melaporkan hasilnya. Tidak ada pemeriksaan maksud oleh LLM kedua, format kalimat wajib, atau konfirmasi ulang untuk perintah yang jelas.
- Persona mengatur cara chatbot menjawab di cakupan yang dipilih pemilik. Instruksi global maupun khusus tidak menentukan kelayakan pesan untuk dibalas. Setiap pesan grup yang memicu balasan wajib memuat mention akun penerima. Memasang, mengubah atau menghapus persona tidak mengaktifkan balasan, mengirim pesan, mengubah jadwal, atau membatalkan jeda. Ikuti [izin balas dan pengambilalihan](2026-12-19-whatsapp-control-sales-prd.md#22-semua-kecuali-dan-pemicu-balasan).
- Akun yang hanya memiliki instruksi lama tetap berperilaku seperti sebelumnya. Pengaturan persona tersimpan saat gateway dimulai ulang atau plugin diperbarui.
- Riwayat tetap terpisah per akun dan chat. Model hanya menerima instruksi yang berlaku untuk percakapan itu. Chatbot tetap memakai model yang dipilih di Hermes tanpa akses ke alat atau memori pemilik.
- Fitur ini tidak mengubah percakapan pemilik dengan Hermes, kode inti Hermes, pairing, maupun WhatsApp Live.

## Pengelolaan lewat Hermes

| Kebutuhan | Contoh perintah | Hasil |
| --- | --- | --- |
| Atur atau ubah | “Mulai sekarang, jawab Rina dengan bahasa Jawa krama.” | Ubah instruksi DM Rina saja. |
| Tambahkan arahan | “Untuk Rina, tambahkan juga agar tidak memakai emoji.” | Pertahankan arahan bahasa yang sudah ada untuk Rina. |
| Lihat | “Persona apa yang berlaku untuk Rina?” | Tampilkan instruksi yang dipakai dan asalnya. Pemilik juga bisa meminta daftar pengaturan. |
| Samakan | “Samakan persona Dika dengan Rina.” | Salin instruksi sekali. Perubahan berikutnya pada persona Rina tidak ikut mengubah persona Dika. |
| Hapus | “Hapus persona khusus Rina.” | DM Rina kembali mengikuti pengaturan yang lebih umum. Pengaturan Dika tetap utuh. |

## Cara instruksi digabungkan

Secara bawaan, instruksi dibaca berurutan dari akun, jenis chat, lalu chat tertentu. Model diminta mengutamakan arahan yang lebih khusus jika terjadi pertentangan. Misalnya, akun diminta menjawab singkat tanpa emoji, semua DM memakai bahasa Indonesia, dan DM Rina memakai bahasa Jawa ngoko.

| Pilihan | Hasil di DM Rina |
| --- | --- |
| Bertingkat (bawaan) | Jawab singkat dalam bahasa Jawa ngoko tanpa emoji. |
| “Pakai persona ini saja” | Gunakan hanya arahan bahasa Jawa ngoko dari persona Rina. Aturan panjang jawaban dan emoji dari akun tidak ikut. |

Hermes memilih aksi tool dari perintah pemilik. Ketiga aksi dapat memakai `chat`, `chats` atau `persona_scope` (`dm`, `group`, `all`). Pengaturan tersimpan di `accounts.json` masing-masing profil. Instruksi seluruh akun tetap memakai kolom lama `instructions`.

- `set_persona` menerima `instructions`. Mode bawaan `inherit` mengganti instruksi pada sasaran itu sambil mempertahankan aturan umum. `only` mengabaikan aturan yang lebih umum. `append` menambahkan teks pada aturan tersebut, dengan tetap mempertahankan pilihan pewarisan. Untuk menyalin sekali, kirim `source_chat` sebagai pengganti teks.
- `get_persona` menampilkan instruksi efektif dan asalnya. Tanpa sasaran, aksi ini menampilkan daftar pengaturan yang tersimpan.
- `clear_persona` menghapus aturan sasaran. Chat kembali mengikuti aturan yang lebih umum, atau bawaan chatbot jika tidak ada instruksi yang berlaku.

## Skenario penerimaan

1. Uji kedelapan cakupan pada tabel dengan data sintetis. Periksa instruksi yang benar-benar dikirim ke model untuk tujuan terpilih, tujuan lain, dan chat baru. Untuk pilihan gabungan, mengubah satu tujuan kemudian tidak mengubah tujuan lainnya.
2. Kirim pesan simulasi dari Rina lewat DM dan grup Toko. Ulangi DM dengan nomor dan ID WhatsApp (LID) yang terverifikasi milik Rina. Pastikan hasil konsisten di DM dan tetap terpisah dari grup serta akun lain.
3. Periksa bahwa instruksi bahasa yang eksplisit berlaku walaupun bahasa pesan masuk berbeda. Periksa juga jalur balasan teks saat gambar tidak dapat diproses.
4. Terapkan contoh tumpang tindih pada mode bertingkat dan terpisah. Cocokkan persona yang ditampilkan Hermes dengan instruksi yang diterima model, lalu hapus pengaturan khusus dan periksa hasilnya kembali.
5. Atur persona saat balasan mati, di luar jadwal, di grup dengan dan tanpa mention akun penerima, dan selama jeda manual. Pastikan chatbot tetap diam jika pesan tidak memenuhi aturan yang berlaku.
6. Bandingkan konfigurasi lama dengan versi kandidat pada skenario yang sama. Uji penyimpanan setelah restart dan pembaruan. Catat commit, lingkungan, hasil pengujian lama dan baru, serta batas pengujian di [rencana utama](2026-12-03-whatsapp-control.md).
