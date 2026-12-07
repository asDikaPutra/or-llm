# Spesifikasi masalah formal dan acuan verifikasi

Rancangan Fase 3 · 7 Desember 2026

Problem Specification IR (PSIR) mendefinisikan keputusan yang dapat dinilai, aturan kelayakan, tujuan, dan data untuk satu instans. MIR menyimpan formulasi kandidat. Verification Specification merujuk ke kedua artefak, menetapkan pemetaan keputusan, dan menentukan pemeriksaan yang dilakukan. Aturan acuan dirumuskan dari deskripsi kebutuhan dan data sumber sebelum formulasi kandidat dipakai untuk keterlacakan. [Metamodel Fase 1](mathematical_model_metamodel.md) · [MIR 0.1.0](mir_specification.md) · [Van Lamsweerde, §2–4](https://webperso.info.ucl.ac.be/~avl/files/RE01.pdf)

## 1. Kontrak Problem Specification IR 0.1.0

| Medan | Isi dan aturan |
| --- | --- |
| `problem_spec_version`, `problem_id`, `revision` | Versi struktur PSIR, identitas masalah, dan revisi konten. Revisi memakai bilangan bulat positif dan mengikat satu versi isi. |
| `contract` | Identitas kontrak domain yang menentukan struktur data, jenis keputusan, aturan, ukuran objektif, dan observasi. Tiga kontrak awal didefinisikan di bawah. |
| `scope` | `instance_id` unik dalam satu masalah, `mode: "fixed_instance"`, deskripsi entitas serta horizon, dan daftar hal di luar cakupan. |
| `sources` | Daftar sumber ber-ID, dengan jenis sumber, rujukan dokumen dan bagian, serta versi atau tanggal bila sumber berubah. |
| `assumptions` | Asumsi ber-ID, pernyataan, sumber, dan status `proposed` atau `confirmed`. |
| `open_questions` | Pertanyaan ber-ID dengan status `open` atau `resolved`. Pertanyaan yang diselesaikan mencantumkan jawaban serta sumber keputusan. |
| `baseline` | Status `draft` atau `confirmed`, serta otoritas konfirmasi pada baseline yang disetujui. |
| `data`, `data_provenance` | Data tetap sesuai kontrak domain dan asal setiap bagian data yang diperlukan. Provenans memakai `pointer` menuju PSIR, `source_id`, dan transformasi yang diterapkan. |
| `decision_space` | Medan keputusan dalam bentuk bisnis, dengan ID, bentuk serialisasi, tipe nilai, satuan, dan sumbu. |
| `observations` | Kuantitas yang dihitung dari rencana, dengan ID, tipe, satuan, sumbu, dan aturan perhitungan. |
| `requirements` | Aturan wajib ber-ID stabil. Tiap entri memuat pernyataan kebutuhan, sumber, dan ID aturan formal dari kontrak domain. Semua berlaku secara bersama. |
| `objective` | Tujuan tunggal ber-ID dan bersumber, dengan pernyataan, ukuran dari kontrak, satuan, arah `min` atau `max`, dan `require_reported_value` untuk menetapkan pemeriksaan nilai laporan. |

Versi dokumen ini mendefinisikan bentuk logis dan contoh JSON. Kontrak mengharuskan identitas dan referensi yang unik atau dapat diresolusi pada ruang namanya. Semua aturan domain dan ukuran objektif yang dirujuk harus memiliki semantik yang ditentukan. Data wajib lengkap untuk seluruh sumbu kontrak. Sumber dan transformasi harus tersedia untuk setiap medan data yang dipakai. Lokasi seperti `/data/initial_stock_kg` memakai JSON Pointer. [RFC 6901](https://www.rfc-editor.org/rfc/rfc6901)

Tipe numerik menyatakan arti matematis. Pada fixture, nilai numerik diserialisasikan sebagai string rasional eksak. Satuan `one` dipakai untuk status dan bagian penugasan, `kg` untuk kuantitas, serta `idr` untuk biaya. Untuk bentuk `total_map`, setiap label pada satu sumbu muncul tepat sekali. Untuk `sparse_tuple`, rekaman `{key, value}` memuat tupel pada sumbu yang dideklarasikan dan kunci yang absen bernilai nol. Kunci ganda dan label di luar sumbu menandakan input tidak terbentuk. Sebaliknya, nilai bertipe yang melanggar aturan wajib dapat dijadikan contoh keputusan terlarang. Bagian penugasan sebesar $1/2$ adalah contoh yang perlu dapat dinilai.

ID aturan dan ukuran memilih prosedur acuan dari kontrak yang telah ditelaah. Prosedur adalah fungsi deterministik atas data PSIR dan keputusan bisnis, dengan domain dan satuan yang ditetapkan. PSIR menyimpan ID untuk memilih prosedur tersebut. Kontrak baru memerlukan definisi aturan yang dapat ditelaah dan implementasi acuan yang dapat diuji. Kontrak yang belum didukung menghasilkan pemeriksaan yang belum dapat dijalankan.

## 2. Klarifikasi, konfirmasi, dan revisi

1. Catat istilah, ruang lingkup, kebutuhan, tujuan, data, dan sumbernya. Pertahankan ID saat suatu kebutuhan diperjelas dan catat perubahan maknanya pada revisi yang baru.
2. Jadikan keputusan yang belum diketahui sebagai pertanyaan. Misalnya, `INV-Q1` menanyakan apakah pesanan tersedia pada periode pemesanan atau periode berikutnya. Pilihan tersebut mengubah aturan pemenuhan permintaan dan perlu dikonfirmasi.
3. Sajikan interpretasi yang diusulkan, asumsi dan data penting, serta keputusan yang berubah jika jawabannya berbeda. Jika masih ada pertanyaan terbuka, asumsi berstatus `proposed`, atau baseline berstatus `draft`, pemeriksaan yang bergantung pada interpretasi tersebut menghasilkan `INCONCLUSIVE`. Contoh acuan mengembalikan keadaan belum terkonfirmasi sebelum menghitung hasil.
4. Untuk penggunaan riil, rekam pihak yang berwenang, kapan konfirmasi diberikan, revisi yang dikonfirmasi, dan sumber keputusan. Konfirmasi mengikat aturan, lingkup, asumsi, ukuran tujuan, dan data pada revisi itu. Perubahan yang memengaruhi hasil pemeriksaan memerlukan revisi dan konfirmasi baru. Baseline fixture memakai otoritas `fixture_author` yang berlaku untuk contoh sintetis ini.

## 3. Kontrak domain dan oracle independen

Oracle hanya menerima spesifikasi masalah dan keputusan bisnis. Ia mengembalikan kelayakan, ID aturan yang dilanggar, serta skor dan observasi untuk keputusan yang layak. Laporan untuk data atau keputusan yang bentuknya tidak valid dibedakan dari keputusan bertipe yang melanggar kebutuhan. Arah objektif digunakan untuk membandingkan dua keputusan yang layak, termasuk hasil seri. Nilai dan preferensi dapat diperiksa sebagai kewajiban berbeda.

| Kontrak | Data tetap | Keputusan bisnis |
| --- | --- | --- |
| `production` | Daftar produk dan sumber daya, kapasitas jam per sumber daya, penggunaan jam per kg menurut produk dan sumber daya, batas kg per produk, margin per kg. | Kuantitas kg untuk setiap produk. |
| `shift_assignment` | Daftar pekerja dan sif, daftar sif tersedia per pekerja, tarif rupiah untuk setiap pasangan tersedia. | Daftar bagian penugasan atas produk Kartesius pekerja dan sif. Penugasan utuh bernilai satu. |
| `inventory` | Daftar periode dalam urutan kronologis, stok awal, permintaan, kapasitas, biaya tetap, harga beli, dan biaya simpan. Semua nilai fisik dan tarif pada contoh nonnegatif. | Kuantitas pesanan dan status pembukaan slot untuk setiap periode. Stok akhir adalah observasi turunan. |

### Produksi

Untuk `nonnegative_quantity`, periksa kuantitas setiap produk terhadap nol. Untuk `within_product_limit`, periksa batas yang tercantum untuk tiap produk. Untuk `within_resource_capacity`, catat pemakaian setiap sumber daya dengan menambahkan kontribusi masing-masing produk dalam jam. Kapasitas diuji per sumber daya. Ukuran `total_margin` menjumlahkan kontribusi rupiah per produk. [Spesifikasi produksi](../fixtures/problem_spec/production.json)

### Penugasan sif

Untuk `whole_assignment`, setiap bagian penugasan harus berada dalam $\{0,1\}$. Untuk `worker_available`, setiap pasangan dengan nilai bukan nol harus tercantum pada daftar ketersediaan. Untuk `one_worker_per_shift` dan `at_most_one_shift`, hitung total bagian per sif dan per pekerja. Dua pengujian hitungan ini dapat dievaluasi pada keputusan pecahan sebagai diagnostik. Pada rencana yang layak, hitungan bagian sama dengan jumlah penugasan. Ukuran `total_shift_fee` menjumlahkan tarif pasangan bernilai satu. [Spesifikasi penugasan](../fixtures/problem_spec/shift_assignment.json)

### Persediaan

Aturan `nonnegative_order`, `binary_slot`, `closed_slot_has_no_order`, dan `within_order_capacity` memeriksa kuantitas, status slot, larangan pemesanan saat tertutup, dan kapasitas secara terpisah. Untuk `demand_satisfied_on_time`, mulai dari stok awal, terima pesanan periode tersebut, lalu penuhi permintaannya. Jika stok yang tersedia kurang dari permintaan, rencana melanggar aturan. Jika cukup, bawa sisa stok ke periode berikutnya. Sisa tiap periode menjadi observasi `stock_end_kg` melalui aturan `remaining_stock`. Ukuran `total_inventory_cost` menjumlahkan biaya tetap setiap slot yang dibuka, biaya beli, dan biaya simpan berdasarkan stok akhir setiap periode. [Spesifikasi persediaan](../fixtures/problem_spec/inventory.json)

Oracle persediaan melakukan simulasi berurutan memakai data kebutuhan. Jika kandidat, misalnya, menghapus neraca stok periode kedua, oracle tetap menghitung stok yang seharusnya dari rencana. Kesesuaian nilai stok yang dilaporkan dapat diuji terpisah dari kelayakan keputusan pemesanan.

## 4. Pemetaan keputusan dan keterlacakan

| Mode pemetaan | Arti |
| --- | --- |
| `direct` | Kunci bisnis dan koordinat kandidat berkorespondensi satu-satu. Tipe, unit, dan domain yang dapat dibawa perlu diperiksa. |
| `zero_outside_support` | Koordinat pada dukungan kandidat didekode langsung. Koordinat bisnis di luar dukungan didefinisikan nol. Keputusan bisnis dengan nilai bukan nol pada koordinat tersebut tidak punya representasi pada pemetaan ini. Dukungan dibaca dari deklarasi kandidat. Ketersediaan pekerja tetap dinilai dari PSIR. |
| `derived_observation` | Kandidat dapat melaporkan koordinat yang dipetakan ke suatu observasi. Oracle menghitung nilai yang diharapkan secara independen dari keputusan bisnis. Koordinat ini dikeluarkan dari identitas keputusan bisnis untuk perbandingan kelayakan. |

Pemetaan diperiksa terhadap cakupan, kunci, tipe, satuan, dan arti keputusan. Cakupan pemetaan atau asal data yang belum dapat dipastikan menghasilkan `INCONCLUSIVE` untuk pemeriksaan yang memerlukannya. Proyeksi variabel bantu secara umum dan pembuktian keberadaan pelengkap yang layak akan diformalkan pada Fase 4. Untuk fixture persediaan, stok acuan menyediakan satu pelengkapan yang dapat diuji, dan mutasi observasi menyertakan pelengkapan kandidat eksplisit.

Keterlacakan menghubungkan kebutuhan dan tujuan ke aturan acuan, pemeriksaan, dan komponen MIR. Pemetaan boleh satu-ke-banyak atau banyak-ke-satu. Misalnya, aturan slot tertutup dan kapasitas menunjuk keluarga kendala kandidat yang sama dengan kondisi penerapan berbeda. Tabel juga menunjukkan asal data yang mengisi parameter dan komponen turunan yang perlu diperiksa. Hubungan tersebut menjadi dasar pemilihan pemeriksaan. [Matriks keterlacakan](../fixtures/problem_spec/traceability.md)

## 5. Verification Specification 0.1.0

| Medan profil | Isi |
| --- | --- |
| `problem`, `candidate` | Referensi berkas fixture, ID dan revisi PSIR, ID instans, serta identitas dan versi format MIR. Pelaksanaan yang menyimpan bukti perlu mengikat identitas revisi kandidat atau hash isi dalam laporan. |
| `scope` | Satu instans tetap dan metode `explicit_cases`. Cakupan mencatat jumlah kasus dan pembanding yang diuji. |
| `oracle` | ID dan versi oracle yang sesuai dengan kontrak PSIR. Kode acuan fixture tersedia sebagai fungsi yang hanya memakai data PSIR dan keputusan bisnis. |
| `decision_mapping` | Pemetaan dari medan keputusan atau observasi ke variabel kandidat. |
| `checks` | ID, jenis pemeriksaan, dan referensi ke kebutuhan, tujuan, atau observasi. |
| `cases`, `preferences` | Keputusan uji beserta hasil yang diharapkan, dan pasangan keputusan dengan preferensi yang diharapkan. |
| `mutations` | Perubahan pada kandidat, ID kasus atau pasangan, pemeriksaan yang dipakai, dan perbedaan hasil yang diharapkan. |

Jenis pemeriksaan yang digunakan adalah `feasibility`, `objective_order`, `objective_value`, dan `derived_value`. Sebuah kasus kelayakan membandingkan penerimaan kandidat dan acuan pada keputusan yang sama. Jika salah satu menerima dan lainnya menolak, keputusan tersebut menjadi saksi perbedaan untuk instans dan pemetaan terkait. Pemeriksaan preferensi membandingkan dua keputusan yang layak di kedua sisi dan mempertahankan seri. Pemeriksaan nilai objektif serta observasi membandingkan kuantitas pada satuan yang sudah dipetakan. Hasil yang sesuai pada seluruh kasus merupakan bukti pengujian dalam cakupan tersebut. Kesetaraan universal dan status gate dibahas pada fase berikutnya. [Contoh Verification Specification](../fixtures/problem_spec/verification.json)

Dalam fixture, mutasi memakai operasi `add`, `remove`, atau `replace` terhadap lokasi JSON Pointer pada salinan kandidat semula. `add` menyisipkan properti baru, `replace` mengganti properti yang ada, dan `remove` menghapus properti atau elemen array yang ada. Operasi dalam satu mutasi diterapkan sesuai urutan. Perbedaan yang dicatat dapat berupa kandidat menerima keputusan terlarang, menolak keputusan yang diperbolehkan, membalik preferensi, atau melaporkan observasi yang berbeda.

## 6. Pemeriksaan rancangan

Jalankan `python fixtures/problem_spec/reference_oracles.py` dari root proyek untuk menguji oracle dengan keputusan, preferensi, dan contoh pertanyaan terbuka pada fixture. Pemeriksaan tidak memerlukan solver. Implementasi ini melayani kontrak contoh. Integrasi MMVE, format bukti, dan backend formal menjadi pekerjaan fase berikutnya. [Oracle referensi](../fixtures/problem_spec/reference_oracles.py)

Pemeriksaan pada 7 Desember 2026 mencakup 21 keputusan dan empat perbandingan preferensi. Kandidat dasar dan oracle memberi hasil yang sama pada kasus tersebut, termasuk nilai objektif dan observasi yang berlaku. Pemeriksaan kandidat dengan program bantu sementara juga mendeteksi tujuh mutasi MIR. Salah satunya menambah Rp1 pada margin, sehingga pelaporan nilai gagal dan urutan preferensi tetap. Kasus klarifikasi yang terbuka tidak menghasilkan penilaian acuan. Seluruh hasil merujuk pada tiga instans tetap.

Keputusan desain pada rancangan ini adalah memakai kontrak domain dengan prosedur acuan yang ditinjau serta menyimpan pemetaan dan daftar kasus di luar PSIR. Alternatifnya adalah bahasa formal umum untuk seluruh kebutuhan. Bahasa umum dapat dipertimbangkan ketika Fase 4 menetapkan teori logika dan cara menerjemahkan aturan ke proof obligations. Otoritas konfirmasi riil, bentuk identitas revisi menurut backend, dan cakupan pembuktian parametrik tetap terbuka.
