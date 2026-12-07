# Spesifikasi Mathematical Model IR 0.1.0

Rancangan Fase 2 · 7 Desember 2026

MIR menyimpan satu instans formulasi LP, IP, atau MILP deterministik. Berkas memuat anggota himpunan berhingga, nilai parameter, deklarasi variabel, keluarga kendala, dan satu objektif skalar. Susunan aljabar berindeks dipertahankan sampai instansiasi agar setiap baris dapat ditelusuri ke deklarasinya. [Metamodel Fase 1](mathematical_model_metamodel.md) · [AMPL, Bab 6–8](https://ampl.com/resources/ampl-book/)

## 1. Dokumen dan tabel simbol

| Medan | Makna |
| --- | --- |
| `mir_version` | Versi kontrak. Skema ini menerima tepat `0.1.0`. |
| `model_id` | Identitas instans kandidat dalam pertukaran dengan konsumen MIR. |
| `base_units` | Daftar simbol satuan dasar, misalnya `kg`, `hour`, dan `idr`. |
| `sets` | Deklarasi himpunan atom dan himpunan tupel. |
| `parameters` | Besaran tetap, satuan, indeks, dan tabel nilai eksak. |
| `variables` | Domain, satuan, indeks, dan batas opsional. |
| `constraints` | Kendala skalar atau keluarga kendala. |
| `objective` | Satu ekspresi skalar dan arah `min` atau `max`. |

Skema memakai JSON Schema Draft 2020-12. Seluruh medan pada tabel wajib hadir. Daftar boleh kosong sesuai peran masing-masing. Properti di luar skema, nama anggota objek JSON berulang, dan input yang gagal diparse ditolak. Identitas dan label anggota memakai huruf ASCII sebagai karakter pertama, diikuti huruf ASCII, angka, atau garis bawah. Pencocokan peka terhadap kapitalisasi.

Tabel simbol dibangun dari `id` himpunan, parameter, variabel, kendala, dan objektif. Masing-masing ID unik dalam dokumen. Resolusi menggunakan tabel lengkap sehingga posisi deklarasi dalam berkas tidak menentukan visibilitas. Nama satuan, `model_id`, dan nama indeks lokal berada di ruang nama masing-masing. Referensi AST harus sesuai dengan jenis simbol yang dirujuk. [Skema MIR 0.1.0](../schemas/mir/0.1.0.schema.json) · [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/json-schema-core)

## 2. Himpunan, indeks, dan data

Himpunan atom mempunyai `id` dan `members` berupa daftar label unik, misalnya `periods = [P1, P2]`. Himpunan tupel juga memiliki `axes`. Sumbu merujuk pada himpunan atom, boleh berulang, dan menentukan panjang serta jenis setiap posisi tupel. Anggota harus unik dan setiap label harus menjadi anggota himpunan atom pada posisinya. Sumbu `[periods, periods]` dan anggota `[[P1, P2]]` dapat menyatakan hubungan pendahulu P1 ke P2. Urutan anggota dalam JSON tidak menyatakan relasi waktu.

Pengikat `{"set":"periods","as":["t"]}` menghasilkan satu lingkungan indeks per anggota. Himpunan atom mengikat satu nama. Himpunan tupel mengikat sejumlah nama sesuai sumbunya, dengan urutan yang sama. Setiap nama memperoleh jenis himpunan atom tempat koordinatnya berasal. `for_each` menggabungkan pengikat sebagai produk Kartesius. Posisi kunci mengikuti urutan pengikat dan urutan nama di setiap pengikat. `for_each: []` menghasilkan tepat satu kunci kosong `[]`. Jika salah satu pengikat memakai himpunan kosong, deklarasi menghasilkan nol instans.

Lingkup pengikat deklarasi berlaku pada batas variabel atau kedua ruas kendala di deklarasi itu. Objektif dimulai dengan lingkup kosong. Pengikat lokal `sum` menambah lingkup untuk `where` dan `body`. Nama yang sama dilarang muncul dua kali dalam satu lingkup aktif, termasuk pembayangan indeks luar. Nama dapat digunakan ulang pada lingkup yang telah berakhir.

Referensi parameter atau variabel memuat `indices`. `{"index":"t"}` menunjuk nama lokal yang terikat dengan jenis himpunan atom yang sama dengan posisi referensi. `{"member":"P1"}` menyatakan anggota literal dan jenisnya diperoleh dari posisi referensi. Jumlah posisi dan jenisnya harus sesuai. Kunci hasil resolusi juga harus tercakup dalam kunci deklarasi. Pemeriksaan ini penting untuk himpunan tupel yang hanya memuat sebagian pasangan yang mungkin.

Setiap parameter memiliki tepat satu rekaman `{key, value}` untuk setiap kunci yang dihasilkan `for_each`. Kunci tambahan, duplikat, dan nilai yang hilang ditolak. Parameter skalar memiliki satu entri dengan `key: []`. Parameter dengan domain indeks kosong memiliki `values: []`. Seluruh nilai tetap selama instansiasi. [AMPL, Bab 6–7](https://ampl.com/resources/ampl-book/)

## 3. Bilangan dan satuan

Nilai parameter dan literal memakai string rasional dalam bentuk `numerator` atau `numerator/denominator`, misalnya `"0"`, `"-3"`, dan `"5/2"`. Pembilang bulat memakai bentuk desimal tanpa nol awal. Penyebut adalah bilangan bulat positif. Bentuk seperti `"10/4"` sah dan dinormalisasi menjadi $5/2$ dalam perhitungan. Nilai desimal dikonversi secara eksak sebelum penyusunan MIR, misalnya $2{,}5$ menjadi `"5/2"`. Domain variabel `real` tetap $\mathbb R$ meski koefisiennya rasional.

Satuan dinyatakan sebagai objek eksponen bulat terhadap `base_units`. `{}` adalah satuan netral dan `{"hour":1,"kg":-1}` adalah jam per kilogram. Eksponen nol dihilangkan. Seluruh simbol satuan harus dideklarasikan. Parameter, variabel, dan literal memiliki satuan eksplisit, termasuk literal nol. Penjumlahan, kedua ruas kendala, dan pasangan variabel–batas harus memiliki vektor satuan yang sama. Perkalian menjumlahkan eksponen. Pembagian mengurangkan eksponen. Negasi mempertahankan satuan.

Konsumen membandingkan simbol dan eksponen yang dideklarasikan. Masukan dengan skala berbeda dapat dikonversi ke satuan bersama di luar MIR atau dengan faktor rasional eksplisit dalam AST. Simbol satuan yang terlibat harus dideklarasikan dan ekspresi faktor diberi satuan rasio yang sesuai. Kebenaran angka konversi dan arti besaran berasal dari spesifikasi masalah dan data sumber. [NIST SP 330, §2](https://www.nist.gov/pml/special-publication-330/sp-330-section-2)

## 4. AST ekspresi

Semua ekspresi menghasilkan skalar. Informasi statis yang diturunkan dari setiap simpul adalah satuan dan dependensinya pada variabel keputusan.

| `op` | Medan | Semantik |
| --- | --- | --- |
| `literal` | `value`, `unit` | Nilai rasional dengan satuan eksplisit. |
| `parameter` | `id`, `indices` | Ambil nilai tetap untuk kunci parameter. |
| `variable` | `id`, `indices` | Ambil koordinat keputusan untuk kunci variabel. |
| `add` | `args` | Jumlahkan minimal dua ekspresi bersatuan sama. Pengurangan memakai penjumlahan dan negasi. |
| `neg` | `arg` | Negasikan nilai ekspresi. |
| `mul` | `left`, `right` | Kalikan kedua operand. Maksimal satu operand boleh mengandung referensi variabel. |
| `div` | `left`, `right` | Bagi dengan operand kanan yang bebas dari referensi variabel dan bernilai selain nol pada setiap pengikatan yang dievaluasi. |
| `sum` | `over`, `where` opsional, `body` | Jumlahkan badan ekspresi untuk anggota yang memenuhi filter. |

Filter `where` adalah konjungsi kesetaraan indeks. Setiap pasangan `left` dan `right` memuat term indeks, dengan minimal satu nama terikat untuk menentukan jenisnya. Bila kedua sisi berupa nama indeks, keduanya harus berasal dari himpunan atom yang sama. Bila satu sisi berupa label literal, label itu harus menjadi anggota himpunan atom sisi lainnya. Filter absen atau kosong menerima semua anggota. Filter pada contoh penugasan memilih tupel `(w,s)` yang komponen sifnya sama dengan indeks sif pada keluarga kendala.

Periksa lingkup, jenis, satuan, dan dependensi variabel pada seluruh AST, termasuk badan penjumlahan kosong dan deklarasi tanpa instans. Evaluasi nilai, pencarian kunci konkret, dan pemeriksaan pembagi nol dilakukan pada pengikatan yang benar-benar dikembangkan. Penjumlahan tanpa anggota yang lolos menghasilkan nol eksak dengan satuan badan ekspresinya.

Pemeriksaan linearitas bersifat konservatif. Perkalian dua operand yang sama-sama merujuk variabel ditolak meski satu operand dapat disederhanakan menjadi nol. Pembagi yang merujuk variabel juga ditolak meski bentuk lengkapnya mungkin dapat ditulis ulang menjadi afin. Bentuk yang sudah dinormalisasi dapat diberikan sebagai MIR baru jika transformasinya sah untuk spesifikasi masalah. [AMPL, Bab 8, §8.2](https://ampl.com/wp-content/uploads/Chapter-8-Linear-Programs-Variables-Objectives-and-Constraints-AMPL-Book.pdf)

## 5. Domain, batas, kendala, dan objektif

- `real` menyatakan $\mathbb R$, `integer` menyatakan $\mathbb Z$, dan `binary` menyatakan $\{0,1\}$. Kelas model diturunkan dari koordinat yang terbentuk. Koordinat real saja memberi LP, koordinat integer atau biner saja memberi IP, dan gabungannya memberi MILP. Instans dengan nol koordinat dikelompokkan sebagai LP konstan.
- `lower` dan `upper` inklusif, opsional, bebas dari referensi variabel, dan bersatuan sama dengan variabelnya. Medan yang absen berarti tidak ada pembatas tambahan pada sisi itu. Batas beririsan dengan domain. Dua batas eksplisit terbalik ditolak sebagai deklarasi yang inkonsisten. Irisan kosong akibat domain, misalnya variabel integer berbatas $1/3$ hingga $2/3$, adalah kasus infeasible pada formulasi yang terdefinisi. Batas menyempitkan domain tanpa mengubah klasifikasi yang ditetapkan oleh deklarasi.
- Relasi `le`, `eq`, dan `ge` berlaku pada setiap kunci kendala hasil pengembangan. Kedua ruas berbentuk afin dan bersatuan sama. Baris konstan tetap bermakna. Contoh $0=1$ menghasilkan instans infeasible, sedangkan $0=0$ tidak menambah pembatas.
- Objektif tunggal memuat ekspresi afin dan arah `min` atau `max`. Objektif konstan sah dan memberi nilai sama pada seluruh keputusan yang layak. Satuan objektif diturunkan dari ekspresi untuk interpretasi nilainya.

### Bentuk hasil instansiasi

Setelah pemeriksaan statis dan resolusi data, setiap ekspresi dibentuk menjadi konstanta rasional ditambah peta koefisien rasional per koordinat variabel `(id, key)`. Literal dan parameter menghasilkan konstanta. Referensi variabel menghasilkan koefisien satu. Operasi AST menggabungkan koefisien dan konstanta memakai aritmetika eksak.

Setiap kendala diturunkan menjadi `left − right` dengan relasi semula terhadap nol. Relasi `ge` dapat dinormalisasi menjadi `le` dengan menegasikan seluruh koefisien dan konstanta. Arah objektif, konstanta objektif, domain, batas, dan satuan dipertahankan. Identitas baris menyimpan ID deklarasi dan kunci pengikatan agar baris numerik dapat ditelusuri. Infeasibility dan unboundedness diperiksa terpisah dari keabsahan dokumen MIR. [AMPL, Bab 8, §8.1 dan §8.4](https://ampl.com/wp-content/uploads/Chapter-8-Linear-Programs-Variables-Objectives-and-Constraints-AMPL-Book.pdf)

## 6. Pemeriksaan dan versi kontrak

Parser memeriksa JSON dan menolak nama anggota objek berulang sebelum skema dijalankan. Skema memeriksa struktur, properti wajib, tipe serialisasi, serta varian operator. Pemeriksaan semantik membangun tabel simbol, menurunkan jenis dan satuan, memvalidasi data, lalu mengembangkan pengikatan konkret. Kode berikut menjadi rujukan untuk fixture dan diagnostik. Lokasi dapat dinyatakan sebagai JSON Pointer ke komponen terkait. Satu dokumen dapat memicu beberapa kesalahan. Setiap fixture invalid menargetkan satu penyebab.

| Kode | Kondisi penolakan |
| --- | --- |
| `MIR_SCHEMA` | JSON atau struktur tidak valid, versi tidak didukung, atau operator di luar skema. |
| `MIR_SYMBOL` | ID deklarasi ganda, simbol tak dikenal, atau referensi menunjuk jenis deklarasi yang salah. |
| `MIR_SET_MEMBER` | Tupel anggota memiliki panjang salah atau memuat label di luar sumbu. |
| `MIR_INDEX_ARITY` | Jumlah nama pengikat atau indeks berbeda dari aritas yang diperlukan. |
| `MIR_INDEX_SCOPE` | Nama indeks tidak terikat atau membayangi nama indeks aktif. |
| `MIR_INDEX_TYPE` | Jenis himpunan atom salah, literal di luar sumbunya, atau filter tidak memiliki indeks bertipe. |
| `MIR_INDEX_SUPPORT` | Kunci hasil pengikatan berada di luar kombinasi yang dideklarasikan parameter atau variabel. |
| `MIR_PARAMETER_KEYS` | Tabel parameter memiliki kunci duplikat, tambahan, atau nilai yang hilang. |
| `MIR_UNIT_UNKNOWN` | Ekspresi atau deklarasi memakai simbol satuan yang belum dideklarasikan. |
| `MIR_UNIT_MISMATCH` | Penjumlahan, relasi, atau batas memakai satuan yang tidak kompatibel. |
| `MIR_NON_AFFINE` | Dua operand perkalian mengandung referensi variabel atau pembagi mengandung referensi variabel. |
| `MIR_ZERO_DIVISOR` | Pembagi bernilai nol pada pengikatan yang dievaluasi. |
| `MIR_BOUND_DEPENDENCY` | Ekspresi batas mengandung referensi variabel. |
| `MIR_BOUND_ORDER` | Batas bawah eksplisit lebih besar dari batas atas eksplisit pada koordinat yang sama. |

Skema menilai bentuk, misalnya memastikan AST `mul` memiliki dua operand. Pemeriksaan semantik menentukan apakah kedua operand merujuk variabel. MIR menyimpan kandidat dan data instans. Spesifikasi kebutuhan, asal data, toleransi solver, kebijakan verifikasi, dan bukti hasil pemeriksaan memiliki artefak tersendiri.

Setiap perubahan medan, aturan penerimaan, atau arti matematis memerlukan versi yang dipetakan ke skemanya. Konsumen memilih skema sesuai `mir_version` dan menolak versi yang belum didukung. Migrasi merupakan langkah eksplisit dengan pemeriksaan ulang terhadap instans terkait. Rancangan 0.1.0 dipakai untuk menilai kontrak awal.

## 7. Fixture dan kriteria penerimaan

| Fixture valid | Hal yang dipertahankan |
| --- | --- |
| [Produksi (LP)](../fixtures/mir/valid/production.json) | Dua kapasitas bersatuan jam, batas per produk, dan maksimisasi margin rupiah. |
| [Penugasan sif (IP)](../fixtures/mir/valid/shift_assignment.json) | Empat koordinat biner untuk pasangan yang diizinkan. Filter mengembangkan dua baris cakupan dan tiga baris beban pekerja. |
| [Persediaan (MILP)](../fixtures/mir/valid/inventory.json) | Stok awal 1 kg, dua neraca periode, dua baris aktivasi, dan objektif biaya tetap, beli, serta simpan. |
| [Integer umum dan agregasi kosong](../fixtures/mir/valid/integer_empty_sum.json) | Variabel integer tanpa batas, keluarga kosong, objektif dengan koefisien $1/2$, dan baris konstan $0=1$ yang membuat instans infeasible. |

Hasil yang diharapkan untuk berkas valid dan invalid dicatat dalam [manifest fixture](../fixtures/mir/expectations.json). Contoh invalid meliputi operator di luar skema, indeks bebas, tupel tidak tersedia, perkalian antarvariabel, satuan tidak cocok, pembagi nol, data tidak lengkap, batas yang bergantung pada keputusan, dan batas terbalik.

Pemeriksaan penerimaan membandingkan koefisien, konstanta, domain, batas, dan arah objektif hasil instansiasi dengan formulasi Fase 1. Bentuk numerik yang diharapkan mencakup $2x_A+x_B-8\le0$ untuk kapasitas mesin, $x_{A,\mathrm{pagi}}+x_{B,\mathrm{pagi}}-1=0$ untuk sif pagi, $q_1-s_1-2=0$ untuk neraca awal, dan $q_2-4y_2\le0$ untuk aktivasi periode kedua. Implementasi parser dan validator MMVE dijadwalkan di Fase 6. [Contoh awal](mathematical_model_metamodel.md#pemeriksaan-lintas-domain) · [Roadmap](../ROADMAP.md)

Pemeriksaan rancangan pada 7 Desember 2026 mencocokkan hasil 13 fixture dengan manifest. Satu contoh ditolak oleh skema dan delapan oleh aturan semantik. Keempat fixture valid menghasilkan kelas, domain, batas, baris kendala, dan objektif yang sesuai dengan ekspektasi yang ditulis dari formulasi masing-masing. Pemeriksaan semantik memakai program bantu sementara dengan aritmetika rasional eksak.
