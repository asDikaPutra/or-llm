# Katalog aturan verifikasi dan kebijakan gate MMVE

Rancangan Fase 5 · 7 Desember 2026

Dokumen ini mendefinisikan katalog aturan verifikasi untuk ketujuh modul MMVE, skema laporan verifikasi, serta kebijakan *verification gate* yang memisahkan secara tegas bukti formal, hasil pengujian perilaku, dan status `INCONCLUSIVE`. Rancangan ini bertumpu pada [metamodel Fase 1](mathematical_model_metamodel.md), [MIR 0.1.0](mir_specification.md), [PSIR & Verification Specification 0.1.0](problem_specification.md), serta [formalisasi kebenaran Fase 4](mathematical_correctness.md).

---

## 1. Alur eksekusi berjenjang dan aturan prasyarat

Aturan MMVE dijalankan dalam urutan berjenjang agar kegagalan pada tahap awal tidak menghasilkan klaim palsu pada tahap berikutnya:

```mermaid
flowchart LR
  S0[0. Pre-flight PSIR] --> S1[1. Structural]
  S1 --> S2[2. Mathematical]
  S2 --> S3[3. Dimensional]
  S3 --> S4[4. Traceability & Mapping]
  S4 --> S5[5. Semantic Static]
  S5 --> S6[6. Behavioral Testing]
  S5 --> S7[7. Formal Verification]
  S6 --> G[Verification Gate]
  S7 --> G
```

**Aturan ketergantungan (prasyarat keras):**
1. Jika sebuah aturan prasyarat berstatus `FAILED` atau `INCONCLUSIVE`, aturan hilir yang bergantung padanya **tidak boleh** menghasilkan `PASSED`; aturan hilir wajib diberi status `NOT_APPLICABLE` (jika prasyarat `FAILED` membuat objek uji tidak terbentuk) atau `INCONCLUSIVE` (jika prasyarat `INCONCLUSIVE`, misalnya PSIR berstatus `draft`), dengan mencantumkan daftar `blocked_by`.
2. Tahap `Structural`, `Mathematical`, dan `Dimensional` hanya memerlukan dokumen MIR (dapat dijalankan secara mandiri bahkan sebelum PSIR terkonfirmasi, untuk umpan balik cepat).
3. Tahap `Traceability`, `Semantic`, `Behavioral`, dan `Formal` memerlukan PSIR yang valid dan profil verifikasi; khusus `PASSED` pada tahap `Semantic`, `Behavioral`, dan `Formal` mensyaratkan PSIR berstatus `baseline.status = "confirmed"` tanpa `open_questions` terbuka (`PRE-02`).

---

## 2. Kontrak atribut aturan

Setiap aturan dalam katalog memiliki enam atribut wajib:

- **ID:** Pengenal stabil berawalan modul (`PRE`, `STR`, `MATH`, `DIM`, `TRC`, `SEM`, `BEH`, `FRM`).
- **Prasyarat:** Daftar ID aturan yang harus `PASSED` sebelum aturan dijalankan.
- **Algoritma:** Prosedur deterministik atau protokol eksekusi yang menentukan hasil.
- **Status:** Himpunan nilai yang mungkin dari `{PASSED, FAILED, INCONCLUSIVE, NOT_APPLICABLE}`.
- **Bukti yang diharapkan:** Artefak audit yang wajib ditulis ke laporan verifikasi (JSON Pointer, tabel simbol, matriks satuan, saksi rasional eksak, atau jejak `UNSAT`).
- **Contoh uji:** Referensi fixture positif (lulus) dan negatif (gagal atau `INCONCLUSIVE`) pada repositori ini.

---

## 3. Katalog aturan per modul

### 3.1 Tahap 0 — Prasyarat Spesifikasi (`PRE`)

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `PRE-01` | — | Parse JSON PSIR & profil verifikasi (tolak kunci duplikat), periksa medan wajib, JSON Pointer provenans data, kelengkapan sumbu data, dan keunikan ID aturan/sumber/asumsi. | `PASSED`, `FAILED` | Hash SHA-256 PSIR & profil, ringkasan `problem_id@revision` dan `instance_id`, atau daftar pointer error. | **Positif:** [production.json](../fixtures/problem_spec/production.json), [inventory.json](../fixtures/problem_spec/inventory.json). **Negatif:** PSIR dengan kunci sumbu data hilang atau pointer provenans rusak. |
| `PRE-02` | `PRE-01` | Periksa `baseline.status == "confirmed"`, seluruh `assumptions[].status == "confirmed"`, dan tidak ada `open_questions[]` berstatus `"open"`. | `PASSED`, `INCONCLUSIVE` | Otoritas konfirmasi, revisi terkonfirmasi, daftar ID asumsi; atau daftar ID pertanyaan/asumsi yang masih terbuka. | **Positif:** `production.json` (`confirmed`). **Inconclusive:** Kasus `INV-Q1` terbuka pada [reference_oracles.py](../fixtures/problem_spec/reference_oracles.py). |
| `PRE-03` | `PRE-01` | Verifikasi bahwa `contract` PSIR dan `oracle.id@version` terdaftar pada registri kontrak yang didukung MMVE. | `PASSED`, `INCONCLUSIVE` | Identitas kontrak dan versi oracle yang diresolusi; atau pesan kontrak belum didukung. | **Positif:** `production`, `shift_assignment`, `inventory`. **Inconclusive:** PSIR dengan kontrak baru yang belum memiliki oracle/encoder. |

### 3.2 Tahap 1 — Structural Validator (`STR`)

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `STR-01` | — | Parse berkas MIR sebagai JSON ketat dengan penolakan nama anggota objek berulang (*duplicate keys*) sebelum validasi skema. | `PASSED`, `FAILED` | Hash SHA-256 berkas MIR, atau posisi baris/kolom error parse (`MIR_SCHEMA`). | **Positif:** Keempat fixture di `fixtures/mir/valid/`. **Negatif:** JSON terpotong atau objek dengan kunci ganda. |
| `STR-02` | `STR-01` | Periksa `mir_version` terhadap daftar versi yang didukung (`0.1.0`), lalu validasi dokumen terhadap [0.1.0.schema.json](../schemas/mir/0.1.0.schema.json) (JSON Schema Draft 2020-12: medan wajib, pola identifier ASCII, format string rasional, varian `op`, `additionalProperties: false`). | `PASSED`, `FAILED`, `INCONCLUSIVE` *(jika versi tak dikenal dan ditandai unsupported)* | Versi MIR, ID skema, atau daftar JSON Pointer pelanggaran (`MIR_SCHEMA`). | **Positif:** [production.json](../fixtures/mir/valid/production.json). **Negatif:** [unknown_operator.json](../fixtures/mir/invalid/unknown_operator.json) (`MIR_SCHEMA`). |

### 3.3 Tahap 2 — Mathematical Validator (`MATH`)

Memetakan seluruh aturan semantik non-dimensional dari [MIR 0.1.0 §2–§6](mir_specification.md#6-pemeriksaan-dan-versi-kontrak):

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `MATH-01` | `STR-02` | Bangun tabel simbol lengkap (`sets`, `parameters`, `variables`, `constraints`, `objective`); tolak ID ganda, simbol tak dikenal, dan referensi AST ke jenis simbol yang salah. | `PASSED`, `FAILED` | Tabel simbol lengkap beserta jumlah deklarasi per kategori, atau pointer pelanggaran (`MIR_SYMBOL`). | **Positif:** `fixtures/mir/valid/*.json`. **Negatif:** Ekspresi `variable` merujuk ID parameter (`MIR_SYMBOL`). |
| `MATH-02` | `MATH-01` | Validasi himpunan atom (anggota unik) dan himpunan tupel (`axes` merujuk himpunan atom, panjang tupel sama dengan panjang `axes`, setiap elemen anggota sumbu terkait, tupel unik). | `PASSED`, `FAILED` | Kardinalitas tiap himpunan dan definisi sumbu, atau pointer tupel tidak sah (`MIR_SET_MEMBER`). | **Positif:** `eligible` pada [shift_assignment.json](../fixtures/mir/valid/shift_assignment.json). **Negatif:** Tupel dengan label di luar sumbu (`MIR_SET_MEMBER`). |
| `MATH-03` | `MATH-02` | Periksa aritas pengikat (`for_each`, `sum.over`) dan aritas daftar `indices` pada setiap referensi parameter/variabel. | `PASSED`, `FAILED` | Ringkasan aritas tervalidasi, atau pointer ketidaksesuaian aritas (`MIR_INDEX_ARITY`). | **Positif:** `precedence` (aritas 2) pada [inventory.json](../fixtures/mir/valid/inventory.json). **Negatif:** Referensi `assign` dengan 1 indeks (`MIR_INDEX_ARITY`). |
| `MATH-04` | `MATH-03` | Telusuri lingkup pengikat AST (deklarasi -> batas/kendala -> `sum` lokal); tolak indeks tak terikat dan pembayangan (*shadowing*) nama indeks aktif. | `PASSED`, `FAILED` | Peta lingkup tervalidasi, atau pointer indeks bebas/bayangan (`MIR_INDEX_SCOPE`). | **Positif:** `sum` pada `shift_assignment.json`. **Negatif:** [unbound_index.json](../fixtures/mir/invalid/unbound_index.json) (`MIR_INDEX_SCOPE`). |
| `MATH-05` | `MATH-04` | Periksa jenis himpunan atom setiap term indeks, literal anggota, serta filter `where` (minimal satu nama terikat, kedua sisi bertipe sama). | `PASSED`, `FAILED` | Bukti pengetikan indeks, atau pointer ketidakcocokan tipe (`MIR_INDEX_TYPE`). | **Positif:** Filter `where` pada `shift_assignment.json`. **Negatif:** Membandingkan indeks `workers` dengan `shifts` (`MIR_INDEX_TYPE`). |
| `MATH-06` | `MATH-05` | Bangun domain kunci setiap parameter dari produk Kartesius `for_each`; pastikan tabel `values` membentuk bijeksi tepat satu nilai rasional per kunci (tanpa duplikat, tambahan, atau nilai hilang). | `PASSED`, `FAILED` | Jumlah kunci per parameter terkonfirmasi, atau daftar kunci hilang/ganda (`MIR_PARAMETER_KEYS`). | **Positif:** `inventory.json`. **Negatif:** [missing_parameter_key.json](../fixtures/mir/invalid/missing_parameter_key.json) (`MIR_PARAMETER_KEYS`). |
| `MATH-07` | `MATH-05` | Analisis statis dependensi variabel pada seluruh AST (termasuk badan `sum` kosong): tolak `mul` bila kedua operand bergantung pada variabel, tolak `div` bila penyebut bergantung pada variabel, dan tolak ekspresi batas (`lower`/`upper`) yang bergantung pada variabel. | `PASSED`, `FAILED` | Klasifikasi afin seluruh kendala dan objektif, atau pointer pelanggaran (`MIR_NON_AFFINE`, `MIR_BOUND_DEPENDENCY`). | **Positif:** `production.json`, [integer_empty_sum.json](../fixtures/mir/valid/integer_empty_sum.json). **Negatif:** [non_affine_product.json](../fixtures/mir/invalid/non_affine_product.json) (`MIR_NON_AFFINE`), [decision_bound.json](../fixtures/mir/invalid/decision_bound.json) (`MIR_BOUND_DEPENDENCY`). |
| `MATH-08` | `MATH-06`, `MATH-07` | Instansiasi pengikatan konkret dengan aritmetika rasional eksak (`Fraction`): periksa dukungan kunci (`MIR_INDEX_SUPPORT`), pembagi bukan nol (`MIR_ZERO_DIVISOR`), urutan batas eksplisit `lower <= upper` (`MIR_BOUND_ORDER`), dan turunkan kelas model (`LP`/`IP`/`MILP`) beserta sistem baris afin kanonik. | `PASSED`, `FAILED` | Bentuk kanonik instans (jumlah koordinat, kelas model, daftar baris afin eksak), atau pointer & kunci gagal. | **Positif:** 4 fixture valid termasuk `integer_empty_sum.json` (`LP`/`IP`/`MILP`). **Negatif:** [absent_tuple.json](../fixtures/mir/invalid/absent_tuple.json) (`MIR_INDEX_SUPPORT`), [zero_divisor.json](../fixtures/mir/invalid/zero_divisor.json) (`MIR_ZERO_DIVISOR`), [reversed_bounds.json](../fixtures/mir/invalid/reversed_bounds.json) (`MIR_BOUND_ORDER`). |

### 3.4 Tahap 3 — Dimensional Validator (`DIM`)

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `DIM-01` | `MATH-01` | Periksa bahwa seluruh simbol satuan pada `parameters`, `variables`, dan `literal` tercantum pada `base_units` dengan eksponen bilangan bulat bukan nol. | `PASSED`, `FAILED` | Daftar `base_units` dan jumlah vektor satuan tervalidasi, atau pointer simbol tak dikenal (`MIR_UNIT_UNKNOWN`). | **Positif:** `production.json` (`kg`, `hour`, `idr`). **Negatif:** Literal memakai `ton` yang tidak ada di `base_units`. |
| `DIM-02` | `DIM-01`, `MATH-07` | Inferensi vektor eksponen satuan secara *bottom-up* pada seluruh AST (termasuk badan `sum` kosong): `add` dan relasi kendala mewajibkan vektor satuan identik; `mul` menjumlahkan eksponen; `div` mengurangkan eksponen; `neg` mempertahankan satuan; `lower`/`upper` harus bersatuan sama dengan variabelnya. | `PASSED`, `FAILED` | Satuan turunan objektif dan tiap keluarga kendala, atau pointer beserta dua vektor satuan yang bertabrakan (`MIR_UNIT_MISMATCH`). | **Positif:** `production.json` (objektif `{"idr":1}`, kapasitas `{"hour":1}`). **Negatif:** [unit_mismatch.json](../fixtures/mir/invalid/unit_mismatch.json) (`MIR_UNIT_MISMATCH`). |

### 3.5 Tahap 4 — Traceability & Mapping Validator (`TRC`)

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `TRC-01` | `PRE-01`, `MATH-08` | Periksa kelengkapan `decision_mapping`: setiap medan pada `PSIR.decision_space` dipetakan tepat sekali (`direct` atau `zero_outside_support`); setiap koordinat variabel MIR yang tersisa diklasifikasikan secara eksplisit sebagai `derived_observation` (merujuk `PSIR.observations`) atau `auxiliary` (internal). | `PASSED`, `FAILED`, `INCONCLUSIVE` *(bila ada variabel MIR tak terklasifikasi)* | Tabel pemetaan lengkap `PSIR field <-> MIR variable` beserta mode dan klasifikasi variabel bantu. | **Positif:** 3 profil di [verification.json](../fixtures/problem_spec/verification.json). **Inconclusive:** Kandidat menambahkan variabel baru tanpa entri pemetaan/klasifikasi `auxiliary`. |
| `TRC-02` | `TRC-01` | Periksa matriks keterlacakan: setiap `requirement_id` dan `objective.id` pada PSIR terhubung ke minimal satu komponen MIR atau pemeriksaan aktif, dan setiap keluarga kendala/batas MIR tertaut ke kebutuhan, asumsi, atau peran bantu yang dinyatakan. | `PASSED`, `FAILED` *(tautan menunjuk ID tak ada)*, `INCONCLUSIVE` *(ada kebutuhan atau kendala yatim/orphan)* | Matriks keterlacakan dua arah (`requirement -> MIR` dan `MIR -> requirement/auxiliary`). | **Positif:** [traceability.md](../fixtures/problem_spec/traceability.md). **Inconclusive:** Kendala MIR tambahan tanpa tautan kebutuhan atau penjelasan. |

*Catatan:* Sesuai [PROJECT_CONTEXT.md §5](../PROJECT_CONTEXT.md#5-modul-mmve), `TRC-02` `PASSED` hanya membuktikan adanya tautan dokumentatif, **bukan** kebenaran semantik kendala tersebut.

### 3.6 Tahap 5 — Semantic Static Validator (`SEM`)

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `SEM-01` | `PRE-02`, `TRC-01`, `DIM-02` | Verifikasi kompatibilitas pemetaan pada setiap pasangan `(field, variable)`: kesesuaian himpunan sumbu dan label anggota, kompatibilitas dimensi satuan (atau faktor konversi rasional eksak $\kappa > 0$ untuk satuan objektif/keputusan), dan kompatibilitas domain (mis. `zero_outside_support` tidak membuang kunci yang diperlukan di luar aturan kontrak). | `PASSED`, `FAILED`, `INCONCLUSIVE` *(jika konversi satuan tak terdefinisi)* | Ringkasan kesesuaian sumbu, tipe, dan faktor konversi $\kappa$ tiap pemetaan. | **Positif:** `production_fixed`, `shift_assignment_fixed`, `inventory_fixed`. **Negatif:** `production_kg` bersatuan `hour` dipetakan ke `quantity_kg` bersatuan `kg`. |
| `SEM-02` | `PRE-02`, `PRE-03`, `SEM-01` | Bandingkan data tetap pada `PSIR.data` terhadap nilai `MIR.parameters` dan `MIR.sets` sesuai transformasi yang tercatat di `data_provenance` (mis. pengalian $1000$ untuk ribuan rupiah atau transposisi kunci `usage[resource,product]`). | `PASSED`, `FAILED`, `INCONCLUSIVE` *(jika transformasi belum dinyatakan mesin-terbaca)* | Daftar parameter teraudit dengan perbandingan rasional eksak `PSIR == MIR`, atau daftar selisih parameter. | **Positif:** Parameter `production.json` cocok dengan `fixtures/problem_spec/production.json`. **Negatif:** Mutasi `widen_limit_A` (`limit[A]=4` vs `max_output_kg[A]=3`) terdeteksi dini juga pada level data jika diaudit langsung. |

### 3.7 Tahap 6 — Behavioral Testing Validator (`BEH`)

Detail metode generasi kasus dan mutasi diuraikan pada [strategi pengujian](test_strategy.md).

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `BEH-01` | `PRE-02`, `PRE-03`, `SEM-01` | Evaluasi seluruh `cases` eksplisit pada profil verifikasi menggunakan oracle PSIR dan evaluator MIR eksak (dengan pelengkapan variabel bantu bila relevan); periksa kesamaan kelayakan (`feasible`) dan nilai observasi turunan (`derived_value`). | `PASSED`, `FAILED`, `NOT_APPLICABLE` *(bila `cases` kosong)* | Jumlah kasus lulus/gagal, serta saksi rasional eksak untuk setiap ketidakcocokan. | **Positif:** 21 kasus pada [verification.json](../fixtures/problem_spec/verification.json). **Negatif:** Mutasi `widen_limit_A` (kasus `above_product_limit`), `tighten_limit_A` (`fractional`), `drop_activation` (`closed_slot`), `drop_second_balance` (`no_carry`). |
| `BEH-02` | `PRE-02`, `PRE-03`, `SEM-01` | Evaluasi seluruh `preferences` (urutan ketat dan seri) serta nilai objektif terlapor (`objective_value`, saat `require_reported_value = true`) pada kasus yang layak di kedua sisi. | `PASSED`, `FAILED`, `NOT_APPLICABLE` | Jumlah pasangan preferensi dan nilai objektif yang cocok, atau pasangan saksi penyangkal. | **Positif:** 4 perbandingan preferensi di `verification.json`. **Negatif:** `reverse_goal` (`inventory_cost_order`), `shift_reported_margin` (`fractional`). |
| `BEH-03` | `PRE-02`, `PRE-03`, `SEM-01` | Jalankan pengujian batas (*boundary*) dan *property-based* dengan generator deterministik (*seeded*) di sekitar batas variabel dan kendala; bandingkan oracle PSIR vs evaluator MIR. | `PASSED`, `FAILED`, `NOT_APPLICABLE` | *Seed* deterministik, jumlah sampel dievaluasi, distribusi layak/tak layak, atau saksi penyangkal pertama. | **Positif:** 1.809 titik grid rasional pada analisis Fase 1. **Negatif:** Mutasi `relax_binary_assign` tertangkap oleh sampel pecahan $1/2$. |
| `BEH-04` | `MATH-08`, `SEM-01` | Jalankan pengujian metamorfik (mis. permutasi urutan kendala/anggota, penskalaan objektif $\alpha>0$, penulisan ulang `le` <-> `ge`) untuk memastikan konsistensi evaluator MIR dan invarian verifikasi. | `PASSED`, `FAILED`, `NOT_APPLICABLE` | Daftar relasi metamorfik (`MR-1..MR-6`) yang diuji dan status kesetaraannya. | **Positif:** Permutasi kendala `inventory.json` mempertahankan hasil evaluasi. **Negatif:** Bug parser yang peka urutan deklarasi gagal `MR-1`. |

### 3.8 Tahap 7 — Formal Verification (`FRM`)

Protokol pengkodean SMT-LIB, reduksi saksi fungsional, dan re-validasi rasional diatur rinci di [protokol verifikasi formal](formal_verification_protocol.md).

| ID | Prasyarat | Algoritma | Status | Bukti yang diharapkan | Contoh uji |
| --- | --- | --- | --- | --- | --- |
| `FRM-01` (`PO-SOUND`) | `PRE-02`, `PRE-03`, `SEM-01` | Jalankan $\Phi_{\text{sound}}(\theta)$ pada logika `QF_LRA`/`QF_LIA`/`QF_LIRA` dengan batas sumber daya. Jika `SAT`, wajib re-validasi saksi rasional terhadap oracle PSIR & evaluator MIR. | `PASSED`, `FAILED`, `INCONCLUSIVE` | Logika, hash skrip `.smt2`, versi solver, durasi, hasil `UNSAT` atau saksi `SAT` tervalidasi. | **Positif:** 3 baseline valid (`UNSAT`). **Negatif:** `widen_limit_A`, `relax_binary_assign`, `drop_activation`, `drop_second_balance` (`SAT`). |
| `FRM-02` (`PO-COMP`) | `PRE-02`, `PRE-03`, `SEM-01` | Prioritaskan reduksi bebas kuantifier ($Y=\emptyset$ atau saksi fungsional $y=g(x)$); jika tidak tersedia, gunakan ekspansi domain hingga kecil atau logika berkuantifier (`LRA`/`LIA`/`LIRA`) dalam batas sumber daya. Re-validasi jika `SAT`. | `PASSED`, `FAILED`, `INCONCLUSIVE` | Strategi reduksi (`direct_qf`, `functional_witness`, `finite_expansion`, `quantified_qe`), logika, status `UNSAT`/saksi `SAT` tervalidasi, atau alasan `UNKNOWN`. | **Positif:** 3 baseline valid (`UNSAT`). **Negatif:** `tighten_limit_A` (`SAT` pada $(5/2, 5/2)$). |
| `FRM-03` (`PO-OBS`) | `PRE-02`, `PRE-03`, `SEM-01` | Jika terdapat `derived_observation`, jalankan $\Phi_{\text{obs}}(\theta)$; re-validasi jika `SAT`. | `PASSED`, `FAILED`, `INCONCLUSIVE`, `NOT_APPLICABLE` | Hasil `UNSAT` atau saksi $(x, y)$ dengan $y_o \neq o_P(x)$ tervalidasi. | **Positif:** `inventory.json` (`UNSAT`). **N/A:** `production.json`, `shift_assignment.json`. **Negatif:** `drop_second_balance` (`SAT` pada `no_carry`, $s_2=1\neq 0$). |
| `FRM-04` (`PO-OBJ-DET`) | `PRE-02`, `PRE-03`, `SEM-01` | Jika $y$ muncul pada $f_M$ dan profil memakai Rezim 1 (deterministik), jalankan $\Phi_{\text{obj-det}}(\theta)$. | `PASSED`, `FAILED`, `INCONCLUSIVE`, `NOT_APPLICABLE` | Hasil `UNSAT` atau saksi $(x, y_1, y_2)$ tervalidasi dengan $f_M(x,y_1)\neq f_M(x,y_2)$. | **Positif:** `inventory.json` (`UNSAT`). **N/A:** `production.json` ($Y=\emptyset$) atau Rezim 2 (*epigraph*). **Negatif:** `drop_second_balance` (`SAT`: $s_2=0$ vs $s_2=1$). |
| `FRM-05` (`PO-OBJ-PREF`) | `PRE-02`, `PRE-03`, `SEM-01` | Jalankan $\Phi_{\text{pref}}(\theta)$ pada Rezim 1 (atau `PO-OBJ-EPI-BOUND` + `ATTAIN` pada Rezim 2); re-validasi pasangan saksi jika `SAT`. | `PASSED`, `FAILED`, `INCONCLUSIVE`, `NOT_APPLICABLE` | Rezim objektif, hasil `UNSAT` atau pasangan saksi $(x_1, x_2)$ dengan urutan/seri berbeda. | **Positif:** 3 baseline valid dan `shift_reported_margin` (`UNSAT`). **Negatif:** `reverse_goal` (`SAT` pada `no_carry` vs `carry`). |
| `FRM-06` (`PO-OBJ-VAL`) | `PRE-02`, `PRE-03`, `SEM-01` | Jika `PSIR.objective.require_reported_value == true`, jalankan $\Phi_{\text{val}}(\theta)$ dengan faktor satuan $\kappa > 0$. | `PASSED`, `FAILED`, `INCONCLUSIVE`, `NOT_APPLICABLE` | Nilai $\kappa$, hasil `UNSAT` atau saksi $x$ dengan $\kappa f_M(x,y)\neq f_P(x)$. | **Positif:** 3 baseline valid (`UNSAT`). **Negatif:** `shift_reported_margin` (`SAT`: $17\,501\neq 17\,500$). |
| `FRM-07` (`DIAG-VAC`) | `PRE-02`, `PRE-03`, `SEM-01` | Jalankan `DIAG-NONEMPTY` ($F_P\cap F_M\neq\emptyset$) dan `DIAG-TWO-POINTS` ($|F_P\cap F_M|\ge 2$). Ini adalah aturan **diagnostik**, bukan kegagalan formulasi. | `PASSED` *(non-vakum)*, `INCONCLUSIVE` *(timeout/unknown)*, atau `PASSED` dengan bendera `vacuous_feasibility` / `vacuous_preference` | Saksi titik layak (1 atau 2 titik berbeda) atau catatan bahwa $F_P\cap F_M=\emptyset$ / singleton. | **Non-vakum:** 3 baseline valid. **Vakum:** Spesifikasi *infeasible* ($d_1=10, s_0=1, C_1=5$) dengan kandidat setara. |

---

## 4. Struktur Verification Report

Setiap eksekusi MMVE menghasilkan satu dokumen laporan JSON terstruktur yang tidak tercampur dengan dokumen MIR kandidat.

| Medan laporan | Isi wajib |
| --- | --- |
| `report_version` | Versi format laporan (usulan `0.1.0`). |
| `artifacts` | Identitas, versi, revisi, dan hash SHA-256 untuk PSIR, MIR, Verification Specification, serta versi MMVE. |
| `scope` | `mode` (`fixed_instance`), `instance_id`, daftar ID asumsi terkonfirmasi, dan pernyataan hal di luar cakupan. |
| `gate` | Keputusan akhir (`PASSED_FORMALLY_VERIFIED`, `FAILED`, `INCONCLUSIVE`), kebijakan gate yang dipakai (`strict_formal` atau `behavioral_diagnostic`), dan ringkasan alasan. |
| `evidence_summary` | Pemisahan eksplisit antara bukti statis (`static_deterministic`), pengujian perilaku (`behavioral_test`), bukti formal (`formal_smt`), dan tinjauan manusia (`human_review`). |
| `vacuity` | Bendera `feasible_region_empty` dan `preference_vacuous` dari `FRM-07`. |
| `rules[]` | Array hasil per aturan: `rule_id`, `module`, `method`, `status`, `blocked_by[]`, `location` (JSON Pointer), `evidence` (bukti `UNSAT`, saksi rasional eksak, atau diagnostik), `tolerance` (`exact_rational`), `elapsed_ms`, dan `backend_meta` (bila formal). |
| `limitations[]` | Daftar keterbatasan eksplisit (instans tetap, ketergantungan pada kesahihan PSIR, belum mencakup toleransi *floating-point* solver). |

---

## 5. Kebijakan Verification Gate

Kebijakan gate MMVE membedakan secara keras antara **bukti formal** dan **pengujian perilaku**:

| Keputusan Gate | Kriteria wajib | Boleh lanjut ke compiler/solver otomatis? |
| --- | --- | --- |
| `PASSED_FORMALLY_VERIFIED` | Seluruh aturan prasyarat & statis (`PRE-*`, `STR-*`, `MATH-*`, `DIM-*`, `TRC-*`, `SEM-*`) berstatus `PASSED`, **tidak ada** aturan `FAILED`, dan seluruh aturan formal yang berlaku (`FRM-01..FRM-06`) berstatus `PASSED` (`UNSAT`). Jika `vacuity.feasible_region_empty == true` atau `preference_vacuous == true`, wajib memunculkan peringatan eksplisit agar spesifikasi ditinjau. | **Ya, dalam cakupan `fixed_instance` yang dinyatakan** (tetap melalui validasi solusi pasca-solver di Fase 9). |
| `FAILED` | Minimal satu aturan wajib pada tahap mana pun berstatus `FAILED` (termasuk saksi `SAT` yang terkonfirmasi oleh evaluasi rasional eksak, atau kegagalan kasus perilaku `BEH-*`). | **Tidak.** Masuk jalur *repair* kandidat atau klarifikasi kebutuhan. |
| `INCONCLUSIVE` | Tidak ada `FAILED`, tetapi minimal satu kondisi berikut terjadi: (a) `PRE-02` / `PRE-03` `INCONCLUSIVE` (PSIR `draft`/pertanyaan terbuka/kontrak tak didukung), (b) `TRC-*`/`SEM-*` `INCONCLUSIVE`, (c) minimal satu `FRM-01..FRM-06` berstatus `INCONCLUSIVE` (`UNKNOWN`, *timeout*, *memout*, atau *encoding mismatch*) **meskipun seluruh `BEH-01..BEH-04` berstatus `PASSED`**. | **Tidak untuk jalur otomatis terverifikasi.** Memerlukan tinjauan manusia, penyederhanaan saksi, atau penambahan anggaran sumber daya. |

**Aturan anti-eskalasi palsu:**
1. Profil `behavioral_diagnostic` boleh digunakan selama pengembangan untuk melihat apakah seluruh `BEH-*` lulus, tetapi keluarannya di laporan **wajib** diberi label `evidence_level: "testing_only"` dan **tidak pernah** boleh meloloskan *gate* produksi `PASSED_FORMALLY_VERIFIED`.
2. Status `UNKNOWN` dari SMT solver tidak pernah dipromosikan menjadi `PASSED`.
3. *Confidence score* LLM atau status `OPTIMAL` dari solver optimasi **tidak** menjadi masukan bagi kebijakan gate.

---

## 6. Catatan keputusan desain dan keterbatasan

| Keputusan | Status, alternatif, dan catatan |
| --- | --- |
| Pemisahan ketat 8 awalan aturan (`PRE`, `STR`, `MATH`, `DIM`, `TRC`, `SEM`, `BEH`, `FRM`) dengan aturan *blocking* prasyarat | **Disetujui (Fase 5).** Alternatifnya menjalankan semua pemeriksaan secara datar, tetapi itu rawan menimbulkan error turunan yang membingungkan atau `PASSED` semu saat struktur rusak. |
| Kebijakan gate default `strict_formal` (pengujian lulus tanpa bukti formal tetap menghasilkan `INCONCLUSIVE`) | **Disetujui (Fase 5)** (selaras dengan prinsip *fail-safe* [PROJECT_CONTEXT.md](../PROJECT_CONTEXT.md)). Alternatifnya meloloskan kandidat berbasis pengujian saja, tetapi itu menyamarkan tidak adanya bukti universal. |
| Memisahkan `FRM-07` (`DIAG-VAC`) sebagai bendera *vacuity* alih-alih `FAILED` | **Disetujui (Fase 5).** Model yang setara dengan spesifikasi *infeasible* secara teknis tidak salah formulasi, tetapi tetap tidak boleh lolos diam-diam tanpa peringatan. |
| Mewajibkan hash SHA-256 isi artefak di setiap laporan | **Disetujui (Fase 5).** Menjamin bahwa bukti terikat secara kriptografis ke revisi tepat dari PSIR dan MIR, bukan hanya nama berkas. |

**Keterbatasan:** Katalog ini mengasumsikan cakupan Tingkat 1 (`fixed_instance`) yang disetujui pada Fase 1 dan 4. Ekstensi ke verifikasi parametrik simbolik atau multi-objektif memerlukan penambahan kelompok aturan dan kebijakan gate tersendiri.
