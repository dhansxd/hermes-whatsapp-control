# Penjualan lewat WhatsApp Control

Pemilik mengatur toko dari sesi Hermes yang menyediakan `whatsapp_control`. Pembeli tetap berbicara dengan chatbot akun yang mereka hubungi. Pemasangan katalog tidak mengaktifkan balasan. Pembelian otomatis baru berjalan untuk pesanan yang dibuat dengan aturan pembelian aktif, setelah transaksi penerima terverifikasi dan ketika akun mengizinkan pemrosesan.

**Status pengujian.** Alur pemesanan, pembayaran, debit dan pengiriman sudah diuji dengan simulasi. Tidak ada akun pembayaran atau pemasok nyata bawaan. Pembaca Telegram yang diperiksa mendukung pencarian katalog. Pembelian memerlukan kemampuan terpisah untuk memeriksa saldo, membeli dan mencari transaksi lewat ID pesanan. Lihat [bukti pengujian](superpowers/plans/2026-12-19-sales-delivery.md).

## Contoh instruksi di Hermes

> Ganti nama akun Cabang menjadi Toko Surabaya. Aktifkan chatbot hanya di semua DM akun ini. Matikan grup. Untuk Rina gunakan bahasa Jawa.

> Bagikan katalog Rumah ke Toko Utama dan Toko Surabaya. Produk M1 adalah tas varian Mini. Ambil modal dan stok dari berkas inventaris. Tambahkan Rp10.000 per unit untuk Toko Utama. Di Surabaya naikkan 20%.

> Di Toko Utama pakai rekening dan gambar QRIS yang kukirim untuk pembayaran pelanggan. Cantumkan petunjuk transfer dan kontak admin. Jangan aktifkan pembelian otomatis dulu.

> Tampilkan pesanan yang sudah dibayar dan belum dikirim. Jeda percakapan dengan Rina. Hentikan pembelian otomatis di Toko Utama.

Nama, kode, nominal, alamat dan tool di bawah adalah contoh rekaan. Hermes menerjemahkan permintaan ke aksi `whatsapp_control`. Pemilik tidak perlu menyalin JSON.

## Akun dan katalog

Satu QR menautkan satu akun dengan nama bebas. `rename_account` mengganti nama tampilan dan mempertahankan ID, riwayat serta sesi. Jika hanya satu akun tertaut, akun itu otomatis menjadi pilihan utama. `accounts` memilih nama atau ID. `["*"]` memilih semua akun yang ada saat perintah dijalankan.

Gunakan `account_chats` saat tujuan di setiap akun berbeda. Contohnya, `set_persona` dengan `{"Toko Utama":["15550100101"],"Cabang":["15550100102"]}` dan satu nilai `instructions` menyalin instruksi ke dua percakapan yang dipilih. Persona, izin, periode aktif, jeda dan data pembeli berlaku per akun. Lihat [layanan pelanggan](layanan-pelanggan.md) untuk instruksi dan jadwal.

| Aksi | Dampak |
| --- | --- |
| `link_catalog` | Hubungkan `catalog` ke satu atau beberapa akun. Sertakan `product_ids` pada akun asal untuk membagikan produk privat yang dipilih. Akun asal tetap mengenal ID lama. |
| `catalogs`, `products` | Lihat tautan dan data efektif per akun, termasuk sumber tiap atribut, status pembacaan dan asal harga. |
| `save_product` | Perbarui kolom yang dikirim. ID tanpa nama katalog tetap privat untuk produk baru. ID `Rumah/M1` merujuk ke produk bersama ketika Rumah tertaut. |
| `unlink_catalog` | Lepaskan akun yang dipilih. Produk bersama tetap tersedia bagi akun lain. Menghapus produk bersama dengan `delete_product` menghapusnya dari katalog bersama. |
| `set_sales` | Tentukan chat atau `sales_scope` dan produk yang boleh ditawarkan. Pilih `product_ids: ["*"]` untuk semua produk yang tersedia pada akun. |
| `set_pricing` | Tetapkan satu aturan `pricing` untuk `product_id`, `catalog` atau seluruh akun. Objek kosong menghapus aturan pada tingkat tersebut. |

Urutan harga dari yang paling spesifik adalah produk di akun, katalog di akun, akun, produk, lalu harga dasar katalog. Aturan pertama yang berlaku dipakai satu kali. Atur dasar bersama dengan `pricing` saat menautkan katalog. `{"fixed":45000}` menetapkan harga tetap. `{"add":10000}` menambah nilai per unit dan `{"percent":20}` menaikkan harga berdasarkan modal ditambah biaya per unit. Hasil dibulatkan ke rupiah. Dengan modal Rp26.000 tanpa biaya, dua unit dengan tambahan Rp10.000 berjumlah Rp72.000. Kenaikan 20% menghasilkan Rp31.200 per unit.

## Memilih sumber

Contoh pengaturan satu produk bersama melalui tool pemilik.

```json
{
  "action": "save_product",
  "accounts": ["Toko Utama"],
  "product_id": "Rumah/M1",
  "product": {
    "sku": "M1", "name": "Tas", "variant": "Mini", "supplier": "Toko S",
    "pricing": {"add": 10000}, "fee": 0,
    "sources": {
      "info": {
        "kind": "file", "path": "produk.md", "section": "Tas Mini",
        "fields": {"warranty": "Garansi", "quality": "Bahan"}, "interval_seconds": 3600
      },
      "gudang": {
        "kind": "hermes", "tool": "lookup_inventory", "args": {"sku": "M1"},
        "match": {"sku": "M1", "variant": "Mini"},
        "fields": {"stock": "qty", "cost": "unit_price"}, "live": true
      }
    }
  }
}
```

- Pilih `access: direct` untuk data yang siap dibaca atau `access: dyra` untuk meminta Hermes memeriksa acuan milik pemilik. Sumber yang sama bisa dibaca dengan cara yang berbeda. Contohnya, Dyra mencari di catatan pemilik atau memeriksa pemasok lewat skill profil. Chatbot hanya melihat hasil publik. Bila diperlukan, pemilik dapat mengatur `fallback` pada sumber langsung untuk meminta Dyra saat pembaca gagal.
- Produk boleh memiliki atribut tambahan di `public`. Untuk mengambil atribut dari sumber gunakan kunci seperti `public.bahan` di `fields`. Pilih satu sumber per fakta sebelum mencari. Pertanyaan tentang harga lokal tidak membutuhkan pemeriksaan stok. Untuk rumus harga lain, Dyra dapat membaca atau memeriksa harga jual akhir pada sumber pilihan pemilik dan memetakannya ke `price` tanpa tambahan harga kedua.
- Untuk menawarkan seluruh katalog tanpa mencatat setiap produk, gunakan `set_sales` dengan `product_ids: ["*"]` dan `lookup`. Isinya dapat berupa `{"access":"dyra","reference":"Catatan stok Toko A","instructions":"Cari produk di catatanku yang terbaru","fields":{"stock":"stok","cost":"modal"},"pricing":{"add":20000},"public":{"warranty":"30 hari dari toko"}}`. Hasil dipakai untuk permintaan dan pesanan terkait. Untuk menyimpan produk secara tetap, gunakan `save_product`.
- Tanpa interval, sumber dibaca saat ada pertanyaan produk yang cocok. Dengan `interval_seconds`, pembacaan berlangsung berkala ketika worker aktif. Tambahkan `live: true` jika juga harus dibaca saat ditanya. `live: false` tanpa interval berarti pembaruan manual. `refresh_products` menyegarkan `product_ids` yang dipilih.
- Isi `primary_sources` dengan pemetaan seperti `{"stock":"gudang"}` jika dua sumber memasok stok. Lihat `source_status`, `provenance` dan `unverified_fields` saat ada konflik atau kegagalan. Stok nol berbeda dari hasil yang belum diketahui.
- [Format berkas, Google Sheets, Drive, Telegram dan tool Hermes](catalog-sources.md) menjelaskan cara menentukan sumber. Tool pencarian memakai argumen tetap milik pemilik. Hasil usang atau parsial ditandai belum terverifikasi. Untuk `checked_at` pada tool Hermes, gunakan detik Unix atau ISO dengan zona waktu. `max_age_seconds` menentukan usia yang diizinkan sebelum awal pencarian, dengan nilai awal nol.
- `description`, `specs`, `quality`, `warranty`, materi iklan dan kesepakatan merupakan data untuk pembeli. Simpan informasi internal dalam kolom privat. Perubahan harga atau stok terlihat oleh semua pembaca produk bersama dengan aturan harga masing-masing. Nilai pesanan yang telah dibuat tetap mengikuti rincian saat pemesanan.

## Pengaturan toko dan pembayaran

`set_store` memperbarui sebagian pengaturan akun dalam objek `store`. Nilai `null` menghapus satu bidang. `store` membaca pengaturan dan `clear_store` menonaktifkan toko serta menghapus pengaturannya. Riwayat pesanan tersimpan terpisah. Bidang untuk menerima pembayaran meliputi `recipient`, `transfer`, `contact`, `instructions` dan `qris` berupa gambar lokal pilihan pemilik. Untuk kode dinamis, `qris_tool` diutamakan. Ganti berkas QR melalui pembaruan pengaturan agar sidik berkas ikut diperbarui.

Kedua cara membaca katalog memakai alur transaksi yang sama. Chatbot meneruskan maksud beli ke Dyra. Sesudah keputusan Dyra, Control mengirim tagihan ke DM pembeli. Pesanan dari grup membutuhkan mention dan dilanjutkan di DM orang yang memesan sesuai izin DM. Rincian pesanan mengikat akun, pembeli, ID pesan, produk, varian, jumlah, harga, waktu, aturan dan rujukan iklan bila ada.

| Sumber | Isi dan penggunaan |
| --- | --- |
| Bukti dan laporan transfer | Dyra memeriksa bukti melalui tugas privat. Jika dipilih, `proof_tool` menerima `mime` dan `data_base64`. Gambar bukti tidak diteruskan ke model percakapan pelanggan. Bukti yang tidak terbaca tetap perlu ditinjau. |
| `proof_ttl_seconds` | Umur maksimum bukti menurut pemilik. Hasil pemeriksaan berisi `matched` atau `review` dan alasan seperti nominal, penerima, waktu, kedaluwarsa atau duplikat. Kecocokan bukti saja tidak mengubah status dana. |
| `payment_tool` | Pencarian transaksi penerima oleh Hermes. Worker memeriksa pesanan yang menunggu saat layanan berjalan. |
| `record_payment` | Pemilik mencatat transaksi masuk yang sudah diperiksa melalui `order_id` dan `receipt` jika tidak ada koneksi otomatis. Gunakan data transaksi penerima. |

Pencarian QR dan status pembayaran mengirim `order_id`, `amount` dalam rupiah utuh, `currency` bernilai `IDR`, dan `recipient`. QR dinamis mengembalikan bidang yang sama dan `image_base64` untuk pembayaran pelanggan. Hasil pembayaran menambahkan `status` bernilai `paid`, `reference` unik dan `paid_at` berupa waktu Unix atau ISO dengan zona waktu. Hasil yang ditandai gagal, parsial, ambigu atau kedaluwarsa tidak melunasi pesanan. Satu referensi hanya dapat melunasi satu pesanan. Jika ada dua pesanan dengan jumlah sama, ID pesanan menentukan tujuan transaksi.

## Pembelian barang digital

Untuk barang milik sendiri, isi `fulfillment` dengan instruksi penyiapan barang oleh Dyra. Hanya hasil pesanan yang sudah lunas diteruskan ke DM pembeli. Model percakapan tidak melihat kode atau berkas produk.

Aktifkan `auto_buy: true` hanya untuk akun yang memakai tool pemasok pilihan pemilik di `supplier_tool`. Produk memerlukan `supplier`, `sku`, `cost` dan varian bila ada. Saldo telah disediakan pemilik di pemasok. Control tidak mengisi saldo, mengganti pemasok, atau mengakses bank untuk memindahkan uang.

Tool pemasok di Hermes menerima `action` dan data tetap `order_id`, `seller`, `sku`, `variant`, `quantity`, `currency` dan `funding` bernilai `prepaid`. Tool mengembalikan identitas pesanan tersebut. Angka stok, saldo dan biaya merupakan bilangan bulat. Gunakan penyedia yang benar-benar menyimpan kunci transaksi dan bisa mencari hasil pembelian kembali.

| Aksi pemasok | Hasil yang dibutuhkan |
| --- | --- |
| `quote` | `status: ready`, `stock`, `balance`, `total` termasuk biaya dan `quote_id`. Total harus sama dengan jumlah unit dikali modal dan biaya per unit saat pemesanan. |
| `purchase` | Control menyertakan `quote_id`, `total` dan `idempotency_key` bernilai ID pesanan. Pemasok mengembalikan `status: purchased`, `total`, `reference` unik, serta `content` atau `file_base64` dan bila perlu `filename`. `remaining_stock` dapat menyatakan sisa aktual. |
| `status` | Cari hasil transaksi dengan ID pesanan dan kunci yang sama. Hasil sukses mengikuti format pembelian. Selama hasil belum pasti, Control mempertahankan status `debit_unknown` dan menahan unit lokal yang bersangkutan. |

Jika stok atau saldo kurang, Control menyimpan status pembayaran dan memberi tahu pemilik serta pembeli. Pembeli tidak menerima informasi saldo. Hasil pembelian disimpan sebelum dikirim. Pembuka pesan berasal dari `delivery_text` pemilik atau kalimat chatbot yang disiapkan saat pemesanan. Isi produk ditambahkan secara langsung setelahnya. Bila pemilik menghapus tool pemasok, pemeriksaan transaksi yang belum pasti menunggu tool semula tersedia lagi.

## Pembaruan setelah penjualan

`on_sale` pada produk mengutamakan aturan produk atas pengaturan toko. Pilih `"manual"` agar penjualan tercatat dan jumlah tetap sampai pemilik memperbaruinya. Perilaku lama menghitung stok lokal sekali saat barang disiapkan, memakai jumlah tersisa dari pemasok bila tersedia. Tidak ada penulisan eksternal tanpa instruksi.

Untuk meminta Dyra memperbarui tujuan lain sesuai peristiwa, gunakan contoh seperti `{"on_sale":{"when":"purchased","reference":"Catatan persediaan utama","instructions":"Catat ID pesanan dan perbarui sisa satu kali. Periksa hasil di catatan."}}`. Waktu yang tersedia adalah `paid`, `purchased`, `accepted` dan `delivered`. Sumber baca dan tujuan tulis boleh berbeda. Akses tersebut mengikuti kemampuan Hermes pada profil ini.

Lihat `update_state` di `orders`. Nilai `manual` atau `local` menjelaskan tindakan lokal. Nilai `pending` menandai tugas yang menunggu, `applied` menandai hasil terverifikasi, `rule_changed` menandai perubahan aturan, dan `unknown` memerlukan pemeriksaan tujuan sebelum mencoba menulis ulang. Pemulihan memakai ID pesanan yang sama tanpa mengulang pembelian. Jika sumber lama belum mengikuti jumlah baru, periksa `stock_not_reconciled` pada `source_status`.

## Memantau dan memulihkan

- `orders` menerima filter `chat`, `order_id` atau `order_state`. Gunakan `process_order` dengan ID pesanan untuk memeriksa kembali pembayaran, status pembelian atau pengiriman. Pemrosesan otomatis memeriksa pesanan secara berkala ketika worker berjalan.
- `awaiting_payment` dan `awaiting_verification` menunjukkan dana belum terverifikasi. `paid` mencatat dana sudah cocok. Baca `issue` untuk kendala. `purchased` menunjukkan hasil sudah disimpan. `delivery_pending` menunggu kepastian pengiriman. `accepted` berarti server WhatsApp mengakui pesan. `delivered` berarti bridge juga menerima tanda sampai ke perangkat.
- Jika pemilik menjawab manual atau menghentikan pembelian otomatis, debit baru dan pengiriman mengikuti jeda serta izin akun. Periksa status transaksi yang telanjur berlangsung sebelum melepas akun. Unlink menghapus data lokal akun termasuk pesanan. Sidik referensi transaksi terpakai tetap mencegah pemakaian ganda.
- SQLite di profil berisi data pesanan, rincian toko dan hasil pembelian yang diperlukan untuk pemulihan. Jaga direktori profil dan cadangannya tetap privat. Tool pemilik menampilkan ringkasan pesanan. Jangan memasukkan token, data pelanggan, bukti asli atau barang digital ke Git.
