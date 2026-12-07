# Strategi pengujian, oracle independen, dan katalog mutasi

Rancangan Fase 5 · 7 Desember 2026

Dokumen ini menetapkan strategi pengujian perilaku, desain *test oracle* independen, katalog operator mutasi (termasuk penanganan *equivalent mutants*), serta rancangan awal suite benchmark dan metrik evaluasi untuk persiapan [Fase 6 dan Fase 7](../ROADMAP.md).

---

## 1. Peran pengujian dalam arsitektur MMVE

Dalam MMVE, pengujian perilaku dan verifikasi formal memiliki peran yang saling melengkapi tetapi **tidak saling menggantikan**:

1. **Umpan balik cepat pada kandidat:** Menemukan cacat formulasi dan pelanggaran batas dalam milidetik sebelum atau paralel dengan pemanggilan SMT solver.
2. **Audit atas MMVE itu sendiri (self-verification):** Menguji parser MIR, instansiator, evaluator AST, dan **encoder SMT-LIB** secara diferensial terhadap oracle independen agar bug implementasi MMVE tidak menghasilkan bukti palsu.
3. **Diagnostik saat formal `INCONCLUSIVE`:** Ketika backend formal mencapai *timeout* (mis. pada `LIRA` berkuantifier), hasil pengujian perilaku tetap memberikan informasi diagnostik yang jelas — sambil tetap dilabeli `testing_only`, **bukan** bukti universal `PASSED_FORMALLY_VERIFIED` (lihat [kebijakan gate](verification_rule_catalog.md#5-kebijakan-verification-gate)).

---

## 2. Arsitektur test oracle independen

Sesuai prinsip [Fase 3](problem_specification.md#3-kontrak-domain-dan-oracle-independen), sebuah *test oracle* harus independen dari kandidat MIR yang diuji.

**Empat aturan anti-tautologi oracle:**
1. **Turun langsung dari PSIR:** Oracle hanya menerima data tetap `PSIR.data`, aturan kontrak, dan keputusan bisnis `x` — **tidak pernah** membaca berkas MIR, tidak memanggil evaluator AST MIR, dan tidak memanggil solver optimasi (seperti HiGHS/Pyomo) untuk menentukan kelayakan.
2. **Aritmetika rasional eksak:** Seluruh perhitungan memakai `fractions.Fraction` atas input rasional eksak (`numerator/denominator`) sehingga bebas dari toleransi *floating-point*.
3. **Pemisahan input cacat vs keputusan terlarang:** Input yang tidak sesuai bentuk (`total_map`/`sparse_tuple`, label di luar sumbu, tipe bukan rasional) melempar kesalahan bentuk (*malformed input*), sedangkan keputusan bertipe valid yang melanggar aturan mengembalikan `feasible = false` beserta daftar tepat `requirement_id` yang dilanggar.
4. **Kepatuhan terhadap baseline konfirmasi:** Oracle wajib menolak menilai PSIR yang masih berstatus `draft`, memiliki asumsi `proposed`, atau memiliki `open_questions` berstatus `open` (seperti `UnconfirmedSpecification` pada [reference_oracles.py](../fixtures/problem_spec/reference_oracles.py)).

### Audit diferensial tiga arah

Saat Fase 6 diimplementasikan, setiap kasus uji dievaluasi oleh tiga jalur independen untuk memastikan tidak ada penyimpangan penerjemahan:

$$\text{Oracle PSIR (prosedural)} \;\stackrel{?}{=}\; \text{Evaluator MIR (AST rasional)} \;\stackrel{?}{=}\; \text{Evaluasi pada Enkode SMT-LIB (pada } x \text{ tetap)}.$$

Ketidakcocokan antara Oracle PSIR dan Enkode SMT-LIB pada keputusan yang sama menandakan **bug pada encoder MMVE** (harus diperbaiki sebelum hasil `UNSAT` dapat dipercaya), bukan cacat pada kandidat.

---

## 3. Enam lapisan pengujian

Mengacu pada [PROJECT_CONTEXT.md §5](../PROJECT_CONTEXT.md#5-modul-mmve), pengujian MMVE disusun dalam enam lapisan:

| Lapisan | Target yang diuji | Sumber kasus uji & strategi |
| --- | --- | --- |
| **1. Unit tests** | Parser JSON ketat (kunci ganda), validator skema MIR 0.1.0, aljabar satuan, tabel simbol, resolusi indeks, evaluator AST, dan fungsi aturan individual oracle. | 13 fixture MIR pada [expectations.json](../fixtures/mir/expectations.json) (4 valid + 9 invalid) ditambah uji unit untuk seluruh 14 kode error `MIR_*` dan aturan PSIR individual. |
| **2. Boundary tests** | Titik tepat di batas kendala ($a^\top x = b$ dan $b \pm \delta$), batas domain ($\{0,1\}$, pecahan $1/2$, negatif), himpunan/penjumlahan kosong ([integer_empty_sum.json](../fixtures/mir/valid/integer_empty_sum.json)), instans *infeasible* ($F_P=\emptyset$), singleton ($|F_P|=1$), kasus objektif seri (`tie_A` vs `tie_B`), serta **slot terbuka dengan pesanan nol** *(kasus perilaku yang sebelumnya dicatat belum teruji pada [traceability.md](../fixtures/problem_spec/traceability.md))*. | Instans batas yang dibangun khusus per kontrak agar setiap kendala aktif dan non-aktif teruji di kedua sisi batas. |
| **3. Property-based tests** | Konsistensi menyeluruh antara Oracle PSIR, Evaluator MIR, dan Enkode SMT-LIB pada ruang keputusan. | Generator deterministik (*seeded*) yang membangkitkan kombinasi rasional dan integer: titik interior, titik sudut/batas, pecahan sederhana ($p/q$ dengan $q\in\{2,3,4,5,10\}$), dan pelanggaran acak di luar batas. |
| **4. Integration tests** | Pipeline penuh MMVE (`PRE` $\to$ `STR` $\to$ `MATH` $\to$ `DIM` $\to$ `TRC` $\to$ `SEM` $\to$ `BEH` $\to$ `FRM` $\to$ `Report` + `Gate`). | Verifikasi pemblokiran prasyarat (`blocked_by`), status `INCONCLUSIVE` saat PSIR `draft` atau *timeout* disimulasikan, validasi ulang saksi `SAT`, dan deteksi `ENCODING_MISMATCH`. |
| **5. Metamorphic tests** | Kebenaran evaluator MIR dan invariansi prosedur verifikasi tanpa memerlukan oracle baru [Chen et al., 2018; Segura et al., 2016]. | Enam relasi metamorfik (`MR-1` sampai `MR-6`) di bawah ini. |
| **6. Mutation tests** | Sensitivitas MMVE (baik jalur perilaku maupun jalur formal) terhadap kesalahan pemodelan yang realistis [Jia & Harman, 2011]. | 14 operator mutasi independen (`MUT-01` sampai `MUT-14`) pada Bagian 4. |

### Relasi metamorfik (`MR-1` – `MR-6`)

| ID | Transformasi pada MIR / input | Relasi hasil yang wajib dipertahankan |
| --- | --- | --- |
| `MR-1` | Permutasi urutan anggota `sets.members`, urutan deklarasi `constraints`/`variables`/`parameters`, dan urutan operand `add.args`. | Himpunan layak $F_M$, nilai $f_M$, dan seluruh status verifikasi **identik**. |
| `MR-2` | Penskalaan ekspresi objektif dengan konstanta positif $\alpha > 0$ ($\alpha\neq 1$, satuan tetap atau disesuaikan $\kappa$). | `PO-SOUND`, `PO-COMP`, dan `PO-OBJ-PREF` tetap sama; `PO-OBJ-VAL` (tanpa penyesuaian $\kappa$) berubah menjadi `FAILED` jika $f_P(x)\neq 0$ pada suatu $x\in F$. |
| `MR-3` | Penambahan konstanta aditif $\beta \neq 0$ pada ekspresi objektif. | `PO-OBJ-PREF` tetap sama (urutan & seri terjaga); `PO-OBJ-VAL` berubah menjadi `FAILED`. |
| `MR-4` | Penulisan ulang kendala `L <= R` menjadi `(-L) >= (-R)` (atau memindahkan suku antarruas). | Seluruh kewajiban kelayakan dan objektif **identik** (mutasi ekuivalen terkendali). |
| `MR-5` | Penambahan kendala redundan yang secara logis berimplikasi dari kendala yang sudah ada (mis. $x_A + x_B \le 7$ pada produksi di mana $u_A=3, u_B=4$). | `PO-SOUND` dan `PO-COMP` tetap `PASSED` (tidak boleh memicu *false rejection*). |
| `MR-6` | Pengubahan skala satuan bersama (mis. semua koefisien rupiah dibagi $1000$ ke satuan `k_idr` dengan $\kappa = 1000$ pada pemetaan objektif). | Seluruh kewajiban `FRM-01..FRM-06` **identik**. |

---

## 4. Katalog operator mutasi independen

Operator mutasi dirancang secara sistematis untuk merepresentasikan kesalahan pemodelan OR yang umum dilakukan manusia maupun LLM (selaras dengan target [ROADMAP.md Fase 7](../ROADMAP.md#fase-7--engine-evaluation)). Mutasi diterapkan lewat operasi JSON Pointer (`add`, `remove`, `replace`) pada salinan kandidat yang valid.

| ID | Nama operator | Perubahan pada MIR | Target deteksi utama | Contoh konkret (dari fixture) |
| --- | --- | --- | --- | --- |
| `MUT-01` | *Constraint drop* | Hapus satu keluarga kendala (atau satu baris kendala). | `PO-SOUND` (dan `PO-OBS` jika neraca) | `drop_activation`, `drop_second_balance` pada `inventory.json`. |
| `MUT-02` | *Relation flip* | Balik relasi kendala: `le` $\leftrightarrow$ `ge`, atau ubah `eq` $\to$ `le`/`ge`. | `PO-SOUND` dan/atau `PO-COMP` | `cover_shift`: `eq` $\to$ `ge` (menerima 2 pekerja pada 1 sif) atau `le` (menerima sif kosong). |
| `MUT-03` | *Bound widen / drop* | Perlonggar atau hapus `lower`/`upper` variabel. | `PO-SOUND` | `widen_limit_A` ($u_A: 3\to 4$) pada `production.json`. |
| `MUT-04` | *Bound tighten* | Persempit `lower`/`upper` variabel. | `PO-COMP` | `tighten_limit_A` ($u_A: 3\to 2$) pada `production.json`. |
| `MUT-05` | *Domain relaxation* | Ubah `binary`/`integer` $\to$ `real` (dengan batas `[0,1]` atau tanpa batas). | `PO-SOUND` | `relax_binary_assign` pada `shift_assignment.json`. |
| `MUT-06` | *Domain over-restriction* | Ubah `real` $\to$ `integer` pada variabel kontinu. | `PO-COMP` | Mengubah `production_kg` menjadi `integer` (menolak $(5/2, 5/2)$). |
| `MUT-07` | *Objective sense flip* | Balik `objective.sense`: `min` $\leftrightarrow$ `max`. | `PO-OBJ-PREF` | `reverse_goal` pada `inventory.json`. |
| `MUT-08` | *Objective constant shift* | Tambah konstanta bukan nol pada ekspresi objektif. | `PO-OBJ-VAL` (bukan `PO-OBJ-PREF`) | `shift_reported_margin` ($+1$ Rp) pada `production.json`. |
| `MUT-09` | *Objective term drop / sign flip* | Hapus satu suku biaya/margin atau negasikan tandanya. | `PO-OBJ-PREF`, `PO-OBJ-VAL` | Menghapus suku `holding_cost * stock_kg` pada `inventory.json`. |
| `MUT-10` | *Coefficient / RHS perturbation* | Ubah satu nilai parameter koefisien atau kapasitas (mis. salah tanda, faktor 10, atau tertukar). | `SEM-02`, `PO-SOUND`/`PO-COMP`/`PO-OBJ-*` | Menukar koefisien jam mesin dan jam kerja produk A pada `production.json`. |
| `MUT-11` | *Index / filter swap* | Tukar indeks dalam `sum.where` atau posisi kunci referensi (mis. `usage[i, r]` vs `usage[r, i]`). | `MATH-05`/`MATH-08` (jika beda tipe) atau `PO-SOUND`/`PO-COMP` (jika tipe sama, mis. `precedence[t, prev]` terbalik). | Membalik `(prev, t)` pada `subsequent_balance` di `inventory.json`. |
| `MUT-12` | *Support narrowing / widening* | Hapus atau tambah anggota pada himpunan tupel dukungan variabel (mis. `eligible`). | `PO-COMP` (jika dipersempit) atau `PO-SOUND` (jika diperluas ke pasangan tak tersedia). | Menghapus `["B","morning"]` atau menambah `["C","morning"]` pada `eligible`. |
| `MUT-13` | *Unit / dimensional fault* | Ubah eksponen satuan pada parameter/literal atau campur satuan tak kompatibel. | `DIM-01`, `DIM-02`, `SEM-01` | [unit_mismatch.json](../fixtures/mir/invalid/unit_mismatch.json). |
| `MUT-14` | *Linearity / static structural fault* | Sisipkan perkalian dua variabel, pembagi nol, batas bergantung keputusan, atau operator asing. | `STR-02`, `MATH-07`, `MATH-08` | Fixture di `fixtures/mir/invalid/`. |

### Penanganan *Equivalent Mutants*

Sesuai *acceptance gate* [Fase 7](../ROADMAP.md#fase-7--engine-evaluation), mutasi ekuivalen wajib dipisahkan dari kesalahan semantik agar metrik *Mutation Detection Rate* tidak bias:

- **Definisi:** Mutan $M'$ disebut **ekuivalen terhadap $M$ pada profil verifikasi $\mathcal{V}$** jika dan hanya jika seluruh kewajiban aktif pada $\mathcal{V}$ (`PO-SOUND`, `PO-COMP`, `PO-OBS`, `PO-OBJ-*`) tetap bernilai `UNSAT` secara matematis. Contoh: `MR-4` (membalik `le` menjadi `ge` dengan negasi), menambahkan kendala redundan (`MR-5`), atau memperketat batas atas dari $100$ ke $50$ ketika kendala kapasitas sudah membatasi variabel $\le 8$.
- **Bukan mutan ekuivalen:** Mutan yang hanya kebetulan mempertahankan **solusi optimal yang sama** tetapi mengubah $F_M$ (seperti `widen_limit_A` dan `relax_binary_assign`) **bukan** mutan ekuivalen — mutan tersebut adalah kesalahan semantik sejati (*unsoundness*) dan **wajib terdeteksi** oleh MMVE!
- **Protokol klasifikasi:** Sebelum evaluasi Fase 7, setiap mutan yang digenerasi dilabeli kelas semantiknya (`fault_injected` vs `equivalent_control`). Mutan ekuivalen dipakai untuk mengukur **False Rejection Rate** (MMVE harus meloloskannya), sedangkan mutan cacat non-ekuivalen dipakai sebagai penyebut **Mutation Detection Rate**.

---

## 5. Rancangan awal benchmark dan metrik evaluasi (persiapan Fase 7)

Benchmark lintas domain (tanpa mengunci domain produk) dirancang untuk menguji cakupan matematika yang telah disetujui secara seimbang. Belum ada angka hasil yang dilaporkan pada tahap ini; eksekusi dan pelaporan dilakukan pada Fase 7 setelah implementasi Fase 6 selesai.

### 5.1 Matriks skenario benchmark yang direncanakan

| Kategori instans | Kelas MIR | Fitur yang diuji |
| --- | --- | --- |
| Alokasi produksi & variasi skala | LP (`QF_LRA`) | Batas kontinu, multi-sumber daya, objektif `max`, seri, batas aktif vs non-aktif. |
| Penugasan & pencocokan berhimpunan jarang | IP biner (`QF_LIA`) | `zero_outside_support`, filter `where`, integritas biner vs relaksasi LP TU. |
| Lot-sizing / persediaan multi-periode | MILP (`QF_LIRA`) | Variabel bantu fungsional (`stock_kg`), aktivasi biner-kontinu, kasus **slot terbuka dengan pesanan nol**, horizon lebih panjang (mis. $T=2, 4, 8, 12$). |
| Integer umum & himpunan/agregasi kosong | IP umum (`QF_LIA`) | Variabel integer tak terbatas bawah/atas, agregasi `sum` kosong, baris konstan $0=1$. |
| Instans *infeasible* & *unbounded* (selaras dengan PSIR) | LP / MILP | Deteksi *vacuity* (`DIAG-NONEMPTY`, `DIAG-TWO-POINTS`) tanpa *false rejection* formulasi. |
| Formulasi *epigraph* / variabel bantu non-fungsional | LP / MILP (`LRA`/`LIRA`) | Rezim 2 (`PO-OBJ-EPI-BOUND` + `ATTAIN`), uji batas *timeout* dan transisi aman ke `INCONCLUSIVE`. |
| Spesifikasi belum terkonfirmasi (`draft` / `open_questions`) | Semua kelas | Verifikasi aturan fail-safe `PRE-02` $\to$ `INCONCLUSIVE`. |

### 5.2 Definisi metrik evaluasi Fase 7

Seluruh metrik dilaporkan terpisah menurut **kelas model** (`LP`, `IP`, `MILP`), **jenis kesalahan** (`soundness`, `completeness`, `objective_order`, `objective_value`, `derived_observation`, `static`), dan **lapisan metode** (`behavioral` vs `formal`):

- **False Acceptance Rate (FAR):** Proporsi kandidat/mutan cacat non-ekuivalen yang keliru mendapat keputusan `PASSED_FORMALLY_VERIFIED`. Target desain keamanan: **$0\%$** pada cakupan yang didukung.
- **False Rejection Rate (FRR):** Proporsi kandidat benar dan mutan ekuivalen (`equivalent_control`) yang keliru mendapat keputusan `FAILED`. Target desain: **$0\%$**.
- **Mutation Detection Rate (MDR):** Proporsi mutan cacat non-ekuivalen yang terdeteksi sebagai `FAILED` (dipisahkan dari yang berakhir `INCONCLUSIVE`).
- **Inconclusive Rate:** Proporsi instans/kewajiban yang berakhir `INCONCLUSIVE` (dirinci menurut penyebab: `timeout`, `memout`, `unsupported_logic`, `unconfirmed_spec`, `encoding_mismatch`).
- **Proof Coverage:** Proporsi kewajiban formal yang berhasil diselesaikan (`UNSAT` atau `SAT` tervalidasi) dalam batas sumber daya.
- **Runtime:** Distribusi waktu (median, p95, maksimum) per tahap statis, pengujian perilaku, dan kueri formal.

---

## 6. Catatan keputusan desain, literatur, dan keterbatasan

### 6.1 Dasar literatur

| Sumber | Kontribusi bagi strategi pengujian |
| --- | --- |
| Jia & Harman, *An Analysis and Survey of the Development of Mutation Testing*, IEEE TSE, Vol. 37, No. 5 (2011), hlm. 649–678 ([PDF](https://web.eecs.umich.edu/~weimerw/2022-481F/readings/mutation-testing.pdf)) | Metodologi perancangan operator mutasi, *mutation score*, dan masalah *equivalent mutants*. |
| Chen et al., *Metamorphic Testing: A Review of Challenges and Opportunities*, ACM Computing Surveys, Vol. 51, No. 1 (2018), hlm. 4:1–4:27; Segura et al., *A Survey on Metamorphic Testing*, IEEE TSE (2016) ([PDF](https://eprints.whiterose.ac.uk/id/eprint/110335/1/segura16-tse.pdf)) | Perancangan relasi metamorfik (`MR-1..MR-6`) untuk menguji kebenaran evaluator dan invariansi verifikasi tanpa oracle baru. |

### 6.2 Catatan keputusan desain

| Keputusan | Status, alternatif, dan catatan |
| --- | --- |
| Audit diferensial tiga arah (`Oracle PSIR == Evaluator MIR == Enkode SMT-LIB`) | **Disetujui (Fase 5).** Alternatifnya hanya menguji MIR terhadap oracle, tetapi tidak menangkap bug penerjemahan SMT-LIB. |
| 14 operator mutasi terklasifikasi (`MUT-01..MUT-14`) dengan pemisahan eksplisit *equivalent mutants* | **Disetujui (Fase 5).** Memenuhi *acceptance gate* Fase 7 agar *false rejection* dan *mutation detection* diukur terpisah. |
| Menambahkan skenario wajib **slot terbuka dengan pesanan nol** dan **instans *epigraph*** ke benchmark Fase 7 | **Disetujui (Fase 5).** Menutup celah cakupan perilaku yang sudah diidentifikasi pada [traceability.md](../fixtures/problem_spec/traceability.md) dan menguji Rezim 2 Fase 4. |

### 6.3 Keterbatasan

Pengujian perilaku dan mutasi pada himpunan benchmark berhingga tetap tidak menjamin ketiadaan cacat pada seluruh kemungkinan instans di luar benchmark. Selain itu, kualitas seluruh pengujian tetap bergantung pada kebenaran implementasi oracle independen tiap kontrak domain, sehingga tinjauan kode dan uji unit terhadap oracle sendiri merupakan prasyarat wajib pada Fase 6.
