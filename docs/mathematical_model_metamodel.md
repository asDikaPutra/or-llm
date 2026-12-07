# Metamodel matematis LP, IP, dan MILP

Riset Fase 1 · 7 Desember 2026

## Cakupan dan metode

MMVE memakai satu metamodel aljabar untuk LP, IP, dan MILP deterministik. Pada setiap instans, himpunan indeks berhingga dan seluruh data tetap. Model memiliki satu fungsi objektif skalar. Domain variabel menentukan kelas formulasi dalam cakupan ini.

| Kelas | Domain variabel pada instans |
| --- | --- |
| LP | Seluruh variabel kontinu. |
| IP | Seluruh variabel integer. Biner adalah domain integer khusus dengan nilai 0 dan 1. |
| MILP | Terdapat variabel kontinu dan variabel integer atau biner. |

Telaah menggabungkan literatur pemrograman matematis, bahasa pemodelan aljabar, satuan, dan rekayasa kebutuhan. Hasilnya diuji secara konseptual pada tiga instans buatan. Untuk tiap instans, aturan acuan ditulis langsung dari deskripsi masalah. Keputusan konkret kemudian dinilai memakai aturan acuan dan formulasi kandidat. Cakupan riset ini terbatas pada contoh dan analisis di dokumen ini. Hasilnya belum mencakup evaluasi verifier, benchmark, atau pembuktian kebenaran untuk seluruh instans.

## Temuan literatur

| Sumber yang ditelaah | Implikasi untuk MMVE |
| --- | --- |
| Hillier dan Lieberman, *Introduction to Operations Research*, edisi ke-11 (2021). Daftar isi penerbit, Bab 2–3 dan 9. | Alur kerja membedakan pendefinisian masalah, pengumpulan data, formulasi, penyelesaian, dan pengujian model. Daftar isi dipakai untuk konteks proses, sedangkan definisi teknis di bawah bertumpu pada sumber dengan isi yang tersedia. [Pratinjau McGraw Hill](https://info.mheducation.com/rs/128-SJW-347/images/Preface_Hillier_Intro_Operations_Research_11e.pdf#page=7) |
| Williams, *Model Building in Mathematical Programming*, edisi ke-5 (2013). Deskripsi dan daftar isi penerbit, khususnya Bab 3, 4, 6, dan 8–10. | Formulasi objektif dan kendala, struktur lintas periode, validasi, dan konstruksi model integer merupakan pokok telaah yang berbeda. Informasi penerbit dipakai untuk memetakan topik. [Wiley](https://www.wiley.com/en-us/model-building-in-mathematical-programming-5th-edition-p-9781118443330) |
| Fourer, Gay, dan Kernighan, *AMPL: A Modeling Language for Mathematical Programming*, edisi kedua (2003). Bab 1, 3, 5–8, dan 20. | Parameter dan himpunan memberi data serta struktur indeks pada model. Deklarasi berindeks mewakili keluarga komponen. Batas variabel dapat dinyatakan sebagai kendala ekuivalen. Variabel biner dan batas berbasis kapasitas dapat menyatakan aturan aktivasi serta biaya tetap dalam formulasi linear. [Bab 1–8 dan 20](https://ampl.com/resources/ampl-book/) · [Bab 8, §8.1–8.4](https://ampl.com/wp-content/uploads/Chapter-8-Linear-Programs-Variables-Objectives-and-Constraints-AMPL-Book.pdf) · [Bab 20, §20.1–20.2](https://ampl.com/wp-content/uploads/Chapter-20-Integer-Linear-Programs-AMPL-Book.pdf) |
| Kallrath (ed.), *Modeling Languages in Mathematical Optimization* (2004). Abstrak bab Kallrath, Schichl, serta Fourer, Gay, dan Kernighan. | Variabel, kendala, dan objektif merupakan entitas inti. Bahasa aljabar menyediakan deklarasi tingkat tinggi untuk entitas tersebut. Bentuk aljabarnya dapat dipertahankan untuk pembacaan model sebelum instans dinyatakan dalam bentuk numerik. [Entitas optimasi](https://link.springer.com/chapter/10.1007/978-1-4613-0215-5_1) · [Desain bahasa pemodelan](https://link.springer.com/chapter/10.1007/978-1-4613-0215-5_4) · [Prinsip desain AMPL](https://link.springer.com/chapter/10.1007/978-1-4613-0215-5_7) |
| Van Lamsweerde, *Goal-Oriented Requirements Engineering: A Guided Tour* (2001), §2–4. | Tujuan, asumsi, dan hubungan antarartefak kebutuhan perlu dinyatakan agar alasan di balik formulasi dapat ditelusuri. Pemisahan spesifikasi dan kandidat dalam MMVE adalah keputusan desain proyek. [Naskah penulis](https://webperso.info.ucl.ac.be/~avl/files/RE01.pdf) |
| NIST SP 330 (2019), §2.1 dan §2.3.3. | Nilai numerik memperoleh makna dari besaran dan satuannya. Deskripsi besaran tetap diperlukan untuk kuantitas berdimensi satu, termasuk hitungan. Satuan bisnis seperti rupiah dan label jenis barang ditetapkan oleh konteks masalah. [NIST SP 330, §2](https://www.nist.gov/pml/special-publication-330/sp-330-section-2) |

## Inti matematika

Setelah himpunan, parameter, dan indeks diikat pada satu instans, bentuk umumnya adalah

$$
\begin{aligned}
\operatorname{opt}_{\sigma,x}\quad & c^\top x + c_0\\
\text{dengan}\quad & a_k^\top x+b_k\ \bowtie_k\ 0
  && (k\in K),\\
& x_j\in D_j,\qquad \ell_j\le x_j\le u_j
  && (j\in J).
\end{aligned}
$$

$J$ adalah indeks koordinat keputusan dan $K$ adalah indeks baris kendala setelah pengembangan keluarga komponen. Arah $\sigma$ adalah minimisasi atau maksimisasi. Relasi $\bowtie_k$ dapat berupa $\le$, $=$, atau $\ge$. Koefisien dan konstanta ditentukan oleh data instans. $D_j$ adalah $\mathbb R$, $\mathbb Z$, atau $\{0,1\}$. Setiap batas bawah dan atas dapat dinyatakan secara independen. Batas yang absen berarti sisi tersebut bebas di luar pembatasan domain dan kendala lain. Batas eksplisit bersifat inklusif dan dapat mematok variabel jika kedua nilainya sama.

| Komponen | Definisi dan hubungan | Contoh |
| --- | --- | --- |
| Himpunan | Koleksi berhingga anggota atau tupel untuk menentukan instans parameter, variabel, atau kendala. Keanggotaan dapat membatasi pasangan yang sah. | $E\subseteq W\times S$ berisi pasangan pekerja dan sif yang diizinkan. |
| Indeks dan pengikatan | Simbol lokal yang mengambil nilai dari himpunan dalam lingkup deklarasi, kendala, atau agregasi. Referensi harus menunjuk ke anggota atau tupel yang sah. | Pada $\sum_{w:(w,s)\in E}x_{ws}$, $s$ berasal dari keluarga kendala dan $w$ terikat dalam penjumlahan. |
| Parameter | Data skalar atau keluarga nilai tetap yang diakses dari ekspresi, batas, dan definisi instans. Nilai parameter dapat berubah antarinstans. | $C_t$ menyatakan kapasitas pemesanan pada periode $t$. |
| Variabel keputusan | Kuantitas yang nilainya dipilih atau ditentukan oleh formulasi. Setiap instans variabel memiliki identitas, domain, dan batas yang terkait. | $x_{ws}$ menyatakan pilihan menempatkan pekerja $w$ pada sif $s$. |
| Domain | Himpunan nilai dasar yang dapat diambil koordinat keputusan. | $x_{ws}\in\{0,1\}$, sedangkan kuantitas pesanan $q_t$ kontinu. |
| Batas | Pembatas bawah atau atas pada satu variabel, dengan nilai tetap dalam instans. | $0\le x_A\le 3$ membatasi produksi A. |
| Ekspresi | Bentuk skalar dari literal, referensi parameter dan variabel, operasi aritmetika, serta agregasi berhingga. Ekspresi menjadi bagian dari objektif atau kendala. | $2x_A+x_B$ menyatakan waktu pemakaian sumber daya. |
| Fungsi objektif | Ekspresi skalar beserta arah optimasi. Kombinasi keduanya menentukan urutan preferensi dan keputusan yang setara nilainya. | Maksimalkan $4x_A+3x_B$. |
| Kendala | Relasi antara dua ekspresi yang harus dipenuhi untuk setiap pengikatan indeksnya. Irisannya dengan domain dan batas membentuk himpunan layak. | $s_{t-1}+q_t-d_t=s_t$ untuk setiap periode $t$. |

### Instansiasi dan linearitas

Deklarasi berindeks mempertahankan identitas variabel dan keluarga kendala pada tingkat formulasi. Instansiasi menetapkan anggota himpunan serta nilai parameter, lalu mengikat setiap indeks sesuai lingkupnya. Bentuk baris numerik diperoleh dengan mengevaluasi bagian yang hanya bergantung pada data dan membuka agregasi berhingga. Parameter yang dirujuk harus memiliki nilai untuk tupel yang sah. Untuk indeks waktu, hubungan periode sebelumnya perlu dinyatakan, misalnya melalui urutan atau tabel pendahulu. Urutan pembacaan data saja belum menetapkan hubungan tersebut. [AMPL, Bab 5](https://book.ampl.com/notebooks/05/05.html) · [Bab 6](https://book.ampl.com/notebooks/06/06.html) · [Bab 7, §7.1–7.2](https://ampl.com/wp-content/uploads/Chapter-7-Parameters-and-Expressions-AMPL-Book.pdf)

Objektif dan selisih kedua ruas kendala harus berbentuk afin terhadap variabel setelah data instans ditetapkan. Konstanta diperbolehkan dalam bentuk afin. Perkalian $C_t y_t$ memenuhi syarat karena $C_t$ adalah data. Perkalian $q_t y_t$ secara langsung membentuk suku bilinear, meski $y_t$ biner. Jika aturan bisnis memerlukan produk tersebut, reformulasi ekuivalen membutuhkan asumsi yang sesuai dan analisis tersendiri. Cakupan ini memakai relasi tertutup dan formulasi afin. Model nonlinear, optimasi di bawah ketidakpastian, dan beberapa objektif berada di luar cakupan awal. [AMPL, Bab 8, §8.2–8.4](https://ampl.com/wp-content/uploads/Chapter-8-Linear-Programs-Variables-Objectives-and-Constraints-AMPL-Book.pdf) · [AMPL, Bab 20](https://ampl.com/wp-content/uploads/Chapter-20-Integer-Linear-Programs-AMPL-Book.pdf)

## Konteks semantik dan metadata verifikasi

| Komponen | Definisi dan hubungan | Contoh |
| --- | --- | --- |
| Entitas dan pemetaan keputusan | Nama dan arti setiap entitas serta hubungan keputusan masalah dengan koordinat model. Pemetaan menentukan cara membaca sebuah penugasan nilai kandidat. | Pekerja B ditempatkan pada sif pagi jika $x_{B,\mathrm{pagi}}=1$. |
| Besaran, dimensi, dan satuan | Interpretasi kuantitas yang melekat pada simbol dan ekspresi. Penjumlahan serta perbandingan memerlukan besaran yang kompatibel pada skala yang konsisten. | jam/kg dikalikan kg menghasilkan jam, lalu dibandingkan dengan kapasitas dalam jam. |
| Cakupan masalah | Batas entitas, periode, asumsi data, dan keputusan yang dinilai. | Satu barang, dua periode, permintaan tetap, tanpa pemenuhan tertunda. |
| Kebutuhan dan tujuan | Aturan wajib menentukan keputusan yang diperbolehkan. Tujuan menentukan preferensi di antara keputusan yang layak dan satuan pelaporan jika nilainya dibutuhkan. | Setiap sif harus terisi tepat satu orang. Biaya total yang lebih kecil lebih disukai. |
| Asumsi | Kondisi yang mendasari spesifikasi atau penafsiran data dan formulasi. | Pesanan tiba sebelum permintaan periode yang sama dipenuhi. |
| Asal dan versi data | Referensi ke asal nilai, versi instans, dan transformasi yang diperlukan. Informasi ini mengikat interpretasi parameter pada data tertentu. | Stok awal 1 kg berasal dari data contoh dua periode dan dipakai sebagai $s_0$. |
| Keterlacakan | Tautan antara kebutuhan dan satu atau lebih komponen model, termasuk batas, domain, ukuran objektif, atau keluarga kendala. | Kebutuhan larangan memesan saat slot tutup ditautkan ke keluarga $q_t\le C_t y_t$. |
| Properti, cakupan, dan acuan verifikasi | Spesifikasi tentang apa yang diperiksa, instans dan asumsi yang berlaku, serta cara menentukan hasil yang diharapkan dari aturan masalah. | Dengan slot tutup dan pesanan positif pada periode 2, acuan menolak rencana berdasarkan status slot. |
| Bukti dan hasil pemeriksaan | Rekaman terpisah yang menautkan versi kandidat, versi spesifikasi dan instans, properti, metode, hasil, serta bukti atau contoh penyangkal. | Setelah kendala aktivasi periode 2 dihapus, satu rencana diterima kandidat dan ditolak acuan. |

Spesifikasi masalah mendefinisikan aturan, tujuan, dan arti keputusan. MIR akan membawa formulasi kandidat beserta referensi semantik yang diperlukan untuk membacanya. Spesifikasi verifikasi merujuk pada keduanya dan menentukan pemeriksaan. Laporan menyimpan hasil pemeriksaan. Satu tautan keterlacakan hanya menyatakan hubungan, sehingga pemeriksaan terpisah tetap diperlukan untuk memastikan kendala mengimplementasikan aturan yang dirujuk. Rujukan bagi pemisahan tujuan dan asumsi serta bagi interpretasi satuan tersedia di [Van Lamsweerde, §2–4](https://webperso.info.ucl.ac.be/~avl/files/RE01.pdf) dan [NIST SP 330, §2](https://www.nist.gov/pml/special-publication-330/sp-330-section-2).

## Pemeriksaan lintas domain

### Alokasi produksi (LP)

**Aturan acuan.** Satu periode produksi mencakup produk A dan B yang dapat dibagi dalam kg. Jam mesin dan jam kerja masing-masing tersedia 8 jam. Tiap kg A memakai 2 jam mesin dan 1 jam kerja. Tiap kg B memakai 1 jam mesin dan 2 jam kerja. Produksi A dan B masing-masing paling banyak 3 dan 4 kg. Margin per kg masing-masing Rp4.000 dan Rp3.000. Rencana layak jika kuantitasnya nonnegatif, memenuhi batas tiap produk, dan total pemakaian tiap sumber daya masih dalam kapasitas. Di antara rencana layak, margin total lebih tinggi lebih disukai. Pola formulasi produksi berasal dari [AMPL, Bab 1](https://ampl.com/wp-content/uploads/Chapter-1-Production-Models-AMPL-Book.pdf).

**Formulasi kandidat.** Himpunan produk $P=\{A,B\}$ dan himpunan sumber daya $R=\{\mathrm{mesin},\mathrm{kerja}\}$ mengindeks parameter kebutuhan $a_{ri}$, kapasitas $H_r$, batas $u_i$, dan margin $m_i$. Variabel $x_i\in\mathbb R$ menyatakan kg produk $i$. Kandidat memaksimalkan $\sum_{i\in P}m_i x_i$ dengan $0\le x_i\le u_i$ untuk setiap produk dan $\sum_{i\in P}a_{ri}x_i\le H_r$ untuk setiap sumber daya.

| Keputusan $(x_A,x_B)$ | Hasil acuan dan kandidat |
| --- | --- |
| $(5/2,5/2)$ | Layak. Masing-masing sumber daya terpakai $15/2$ jam. Margin Rp17.500. |
| $(2,3)$ | Layak tepat di batas 8 jam kerja. Margin Rp17.000. |
| $(4,0)$ | Melebihi batas produk A, meski penggunaan mesin 8 jam dan tenaga kerja 4 jam. Kandidat menerima rencana ini jika batas atas A dihapus. |
| $(3,0)$ dan $(0,4)$ | Keduanya layak dengan margin Rp12.000. Kandidat mempertahankan nilai yang sama pada pasangan ini. |

### Penugasan sif (IP biner)

**Aturan acuan.** Setiap sif diisi tepat satu pekerja, setiap pekerja mendapat paling banyak satu sif, dan setiap penugasan harus sesuai ketersediaan. Rencana berupa daftar penugasan utuh. Biaya dihitung dengan menjumlahkan tarif dari setiap penugasan dalam daftar. Biaya total yang lebih kecil lebih disukai. Contoh buatan ini memakai pola penugasan dan himpunan pasangan yang dibahas dalam [AMPL, Bab 3, §3.3](https://ampl.com/wp-content/uploads/Chapter-3-Transportation-and-Assignment-Models-AMPL-Book.pdf) dan [Bab 6](https://book.ampl.com/notebooks/06/06.html).

| Pekerja | Pagi (ribu Rp) | Sore (ribu Rp) |
| --- | ---: | ---: |
| A | 3 | 1 |
| B | 2 | Tidak tersedia |
| C | Tidak tersedia | 4 |

**Formulasi kandidat.** $W=\{A,B,C\}$, $S=\{\mathrm{pagi},\mathrm{sore}\}$, dan $E\subseteq W\times S$ berisi empat pasangan yang memiliki tarif $c_{ws}$. Deklarasikan $x_{ws}\in\{0,1\}$ untuk $(w,s)\in E$. Minimalkan $\sum_{(w,s)\in E}c_{ws}x_{ws}$ dengan kendala

$$
\sum_{w:(w,s)\in E}x_{ws}=1 \quad (s\in S),\qquad
\sum_{s:(w,s)\in E}x_{ws}\le1 \quad (w\in W).
$$

| Keputusan | Hasil acuan dan kandidat |
| --- | --- |
| B pagi, A sore | Layak dengan biaya Rp3.000. |
| A pagi, C sore | Layak dengan biaya Rp7.000. Rencana sebelumnya lebih disukai. |
| C pagi, B sore | Kedua penugasan melanggar ketersediaan. Koordinat terkait berada di luar $E$. |
| A pagi, A sore | Kedua sif terisi dan setiap pasang tersedia. Rencana melanggar batas satu sif untuk A. |
| Keempat $x_{ws}$ bernilai $1/2$ | Semua baris penugasan terpenuhi. Acuan menolak penugasan pecahan dan kandidat menolaknya karena domain biner. Relaksasi menjadi $0\le x_{ws}\le1$ menerima rencana ini. |

### Persediaan dengan biaya tetap (MILP)

**Aturan acuan.** Stok awal satu barang adalah 1 kg. Pesanan langsung tiba sebelum permintaan periode yang sama. Permintaan harus dipenuhi pada periodenya. Bila slot pemesanan tertutup, kuantitas pesanan harus nol. Bila slot dibuka, kapasitas periode membatasi pesanan dan biaya tetap dibebankan, termasuk bila kuantitasnya nol. Sisa barang menjadi stok periode berikutnya. Stok akhir horizon boleh positif dan tetap dikenai biaya simpan. Rencana dengan biaya total lebih kecil lebih disukai.

| Periode $t$ | Permintaan $d_t$ (kg) | Kapasitas $C_t$ (kg) | Biaya tetap $f_t$ (ribu Rp) | Biaya beli $p_t$ (ribu Rp/kg) | Biaya simpan stok akhir $h_t$ (ribu Rp/kg) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | 5 | 5 | 2 | 1 |
| 2 | 4 | 4 | 6 | 2 | 1 |

**Formulasi kandidat.** Pada $T=\{1,2\}$, $q_t$ dan $s_t$ menyatakan jumlah pesanan dan stok akhir periode dalam kg. $y_t$ menyatakan pembukaan slot pesanan. Kandidat memakai $s_0=1$ sebagai parameter dan mendeklarasikan $q_t,s_t\in\mathbb R_{\ge0}$ serta $y_t\in\{0,1\}$. Rumus di bawah memakai pola lot-sizing berkapasitas. Nilai data, interpretasi slot, dan aturan biaya contoh ditetapkan untuk pemeriksaan ini. [Branda, *Introduction to Integer Linear Programming*, slide 8](https://www.karlin.mff.cuni.cz/~branda/download/04_Branda_ILP_2018.pdf#page=8)

$$
\begin{aligned}
\min\quad & \sum_{t\in T}(p_t q_t+f_t y_t+h_t s_t)\\
\text{dengan}\quad & s_{t-1}+q_t-d_t=s_t && (t\in T),\\
& q_t\le C_t y_t && (t\in T).
\end{aligned}
$$

| Rencana $(q,y,s)$ | Hasil acuan dan kandidat |
| --- | --- |
| $((4,2),(1,1),(2,0))$ | Layak. Setelah permintaan dipenuhi tersisa 2 kg di periode 1 dan 0 kg di periode 2. Biaya Rp25.000. |
| $((2,4),(1,1),(0,0))$ | Layak. Pada awal periode 1, stok awal 1 kg dan pesanan 2 kg tepat memenuhi permintaan. Periode 2 memakai kapasitas penuh. Biaya Rp23.000. Mengubah minimisasi menjadi maksimisasi membalik preferensi terhadap rencana pertama. |
| $((2,4),(1,0),(0,0))$ | Neraca stok terpenuhi, tetapi pesanan 4 kg melanggar aturan slot periode 2 yang tertutup. Kandidat menerima rencana ini jika baris aktivasi periode 2 dihapus. |

Pada contoh ini, acuan menghitung stok berurutan dari rencana pesanan dan memeriksanya terhadap nilai yang dilaporkan kandidat. Aturan penggunaan slot dinilai dari status slot dan kuantitas yang dipesan. Bukti pada formulasi dengan variabel internal yang tidak dipetakan langsung ke pilihan pengguna memerlukan analisis proyeksi di Fase 4.

### Cakupan pemeriksaan aritmetis

Pemeriksaan dengan aritmetika rasional eksak menghasilkan klasifikasi kelayakan yang sama antara aturan acuan dan kandidat pada 1.809 penetapan nilai. Untuk LP, pemeriksaan mencakup 225 pasangan kuantitas dari −1 sampai 6 kg dengan langkah ½ kg. Untuk IP, pemeriksaan mencakup seluruh 16 kombinasi keempat koordinat biner. Untuk MILP, pemeriksaan mencakup 1.568 rencana dengan kuantitas pesanan dari −½ sampai 6 kg dengan langkah ½ kg, empat kombinasi status slot, dan dua set nilai stok yang dilaporkan untuk tiap rencana. Kedua set tersebut memakai stok hasil neraca dan sebuah variasi yang menambah stok periode 2 sebesar ½ kg. Nilai objektif dan contoh penyangkal pada tabel diperiksa secara terpisah. Hasil ini berlaku pada data dan nilai yang diperiksa.

## Catatan keputusan desain

| Keputusan | Status dan dasar |
| --- | --- |
| LP, IP, dan MILP deterministik, satu objektif, himpunan indeks berhingga, serta data tetap untuk satu instans | **Disetujui.** Tiga contoh menunjukkan penggunaan inti aljabar yang sama dengan domain keputusan berbeda. Klaim lintas parameter memerlukan analisis tersendiri. |
| Pertahankan formulasi aljabar berindeks dan turunkan bentuk baris untuk instans | **Usulan Fase 2.** Format matriks langsung cukup untuk menyimpan koefisien instans, tetapi perlu pemetaan tambahan agar identitas parameter, konteks indeks, dan asal kendala tetap terbaca. Deklarasi berindeks memelihara hubungan tersebut lebih dekat ke formulasi. Perlu ditentukan cara mengikat indeks dan operator secara konsisten. |
| Representasikan variabel biner sebagai domain khusus pada metamodel | **Usulan Fase 2.** Menyatakan integer dengan batas $[0,1]$ memberi himpunan nilai yang sama. Deklarasi biner membuat arti pilihan langsung terbaca. Bentuk serialisasi kedua pilihan masih perlu ditetapkan. |
| Gunakan koefisien rasional eksak untuk verifikasi awal, dengan variabel kontinu berdomain real | **Usulan Fase 2.** Rasional eksak memungkinkan perbandingan yang konsisten untuk bilangan desimal yang dinyatakan secara eksak. Domain variabel tetap ditentukan oleh masalah. Toleransi solver perlu ditetapkan terpisah ketika solver diintegrasikan. |
| Bedakan kesetaraan preferensi dan kesetaraan nilai objektif | **Usulan Fase 4.** Misalnya, menambah konstanta pada objektif mempertahankan urutan dan kesetaraan preferensi, sekaligus mengubah nilai yang dilaporkan. Kebutuhan pelaporan menentukan apakah kedua properti diperiksa. |

Tiga contoh mencakup domain real dan biner, relasi kesetaraan dan pertidaksamaan, indeks tunggal dan berpasangan, neraca lintas periode, satuan, serta pemeriksaan preferensi. IP integer umum, variabel bebas, himpunan kosong, dan model infeasible tetap perlu diwakili pada fixture MIR. Fase 2 juga perlu menetapkan grammar, aturan agregasi pada himpunan kosong, ketelitian angka, aturan konversi satuan, serta cara menangani ekspresi atau indeks di luar cakupan.
