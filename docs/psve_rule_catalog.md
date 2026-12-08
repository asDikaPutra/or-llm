# PSVE Fase 3 — Verification Rule Catalog (`PSV-01..PSV-10`)

Katalog ini menetapkan algoritma deterministik, batas kemampuan, tingkat keparahan (*severity*), serta format bukti (*evidence*) untuk seluruh **10 modul Problem Specification Verification Engine (PSVE)**.

Seluruh modul `PSV-01..PSV-10` bersifat **100% deterministik dan independen dari LLM**. Di luar pola deterministik yang didukung, modul **wajib mengembalikan `INCONCLUSIVE`** (fail-safe) daripada meloloskan secara paksa.

Dokumen terkait: [Fondasi PSVE Fase 1](psve_foundation.md) · [Traceability Metamodel Fase 2](psve_traceability_metamodel.md) · [Spesifikasi PSVE Gate Fase 4](psve_gate_specification.md) · [Skema JSON PSVE 0.1.0](../schemas/psve/0.1.0.schema.json).

---

## 1. Status Aturan dan Tingkat Keparahan

- **Status per aturan (`PSVRuleStatus`):** `PASSED`, `FAILED`, `INCONCLUSIVE`, `UNSUPPORTED`, `NOT_APPLICABLE`.
- **Tingkat keparahan (*severity*):**
  - `BLOCKING` — menggagalkan dimensi `specification_validation` (`FAILED` / `UNSUPPORTED`) dan memblokir penguncian PSIR.
  - `CLARIFICATION` — memicu kebutuhan klarifikasi/persetujuan pengguna (`user_confirmation = PENDING`).
  - `DIAGNOSTIC` — melaporkan sifat matematis masalah (`INFEASIBLE`, `UNBOUNDED`, `SINGLETON`) tanpa menganggap PSIR salah.
  - `ADVISORY` — informasi audit non-pemblokir (mis. kendala redundan atau item `IRRELEVANT` yang sudah dijustifikasi).

---

## 2. Katalog Rinci 10 Modul (`PSV-01..PSV-10`)

### `PSV-01` — Source Integrity Validator
- **Severity:** `BLOCKING`
- **Tujuan:** Menjamin keutuhan korpus sumber $U$ dan keabsahan seluruh koordinat `SourceSpan` serta referensi ID.
- **Algoritma deterministik:**
  1. Validasi PSVE Traceability Bundle terhadap [schemas/psve/0.1.0.schema.json](../schemas/psve/0.1.0.schema.json).
  2. Untuk setiap `s` di `sources`: hitung `actual = SHA-256(UTF-8(s.text))`; jika `actual != s.source_sha256` $\to$ `FAILED` (`PSV_SOURCE_HASH_MISMATCH`).
  3. Pastikan semua `source_id`, `span_id`, `item_id`, `derivation_id` unik.
  4. Untuk setiap `sp` di `spans`:
     - Pastikan `sp.source_id` ada di `sources`.
     - Pastikan $0 \le \text{char\_start} < \text{char\_end} \le \text{len}(\text{text})$.
     - Pastikan `source.text[char_start:char_end] == sp.exact_quote`. Jika tidak persis sama $\to$ `FAILED` (`PSV_SPAN_QUOTE_MISMATCH`, menangkap `P09`).
  5. Pastikan semua `source_span_ids` yang dirujuk oleh `requirement_links`, `objective_link`, `decision_field_links`, `dispositions`, dan `derivations` eksis di `spans`.
  6. Pastikan setiap `requirement` dan `objective` yang bertanda `explicit_requirement` memiliki minimal 1 `source_span_id` valid (menangkap `P08`).
- **Batas kemampuan:** Tidak menilai kesesuaian makna antara kutipan dan ekspresi formal (ditangani `PSV-04`).
- **Evidence:** `{corpus_sha256, sources_checked, spans_checked, invalid_spans: [...]}`.

---

### `PSV-02` — Requirement Coverage Validator
- **Severity:** `BLOCKING` (untuk omisi nyata / `UNMAPPED`) · `ADVISORY` (untuk item `IRRELEVANT` terjustifikasi)
- **Tujuan:** Mendeteksi kebutuhan, klausa kendala, atau data yang hilang diam-diam (*silent omission*, `P02`, `P03`) serta *dead data* yang terekstrak ke PSIR tetapi tidak pernah dipakai.
- **Algoritma deterministik:**
  1. **Deteksi item sumber deterministik pada $U$:** jalankan tokenizer non-LLM untuk mengekstrak:
     - Seluruh token numerik kuantitatif (format Indonesia `Rp40.000`, `40.000`, `0,5`, pecahan `1/2`, dan Inggris `40,000`, `0.5`, dengan normalisasi pemisah ribuan vs desimal berbasis aturan eksplisit).
     - Seluruh segmen klausa normatif yang mengandung penanda kendala/tujuan (`kapasitas`, `maksimal`, `minimal`, `tidak boleh`, `wajib`, `harus`, `tepat`, `maksimum`, `minimum`, `limit`, `at most`, `at least`, `must`, `cannot exceed`).
  2. **Forward coverage check:** setiap token numerik yang diekstrak dari $U$ wajib tercakup oleh minimal satu `DispositionRecord` (berdasarkan irisan rentang karakter `[char_start, char_end)`). Jika ada angka sumber tanpa `DispositionRecord` atau berstatus `UNMAPPED` $\to$ `FAILED` (`PSV_UNMAPPED_SOURCE_NUMBER`, menangkap `P02`, `P03`).
  3. **Clause coverage check:** setiap klausa normatif pada $U$ wajib tertaut ke minimal satu `requirement_link`, `objective_link`, `decision_field_link`, atau `DispositionRecord` berstatus `IRRELEVANT`/`AMBIGUOUS`/`UNSUPPORTED`. Jika ada klausa normatif tanpa tautan $\to$ `FAILED` (`PSV_OMITTED_CLAUSE`) bila mengandung angka kuantitatif, atau `INCONCLUSIVE` (`PSV_UNLINKED_QUALITATIVE_CLAUSE`) bila murni kualitatif.
  4. **Dead-data check pada PSIR:** kumpulkan semua JSON Pointer `/data/*` yang direferensikan di `decision_space.axes`, `requirements[].predicate`, `observations[].definition`, dan `objective.expression`. Setiap kunci tingkat-atas di `/data` yang tidak pernah direferensikan (dan bukan sumbu terpakai) memicu `FAILED` (`PSV_DEAD_DATA_UNUSED`).
- **Batas kemampuan:** Klausa implisit lintas-kalimat yang tidak mengandung kata kunci normatif atau angka mungkin tidak terdeteksi otomatis; tetap diverifikasi manusia lewat `PSV-09`.
- **Evidence:** `{source_numbers_found, unmapped_numbers, omitted_clauses, dead_data_pointers, irrelevant_items}`.

---

### `PSV-03` — Data Grounding Validator
- **Severity:** `BLOCKING`
- **Tujuan:** Menjamin setiap nilai numerik dan entitas di PSIR berakar pada sumber atau `DerivationProof` rasional eksak (menangkap `P04`, `P08`, `P11`, menerima `P12`, `P13`).
- **Algoritma deterministik:**
  1. **Reverse numeric grounding:** kumpulkan seluruh leaf numerik rasional di `psir.data` dan seluruh literal `const` pada `requirements[].predicate`, `observations[].definition`, serta `objective.expression` (kecuali konstanta struktural `{0, 1, -1}` pada cek non-negativitas/biner).
  2. Untuk setiap `(pointer, exact_val)`:
     - Cari `DispositionRecord` yang memuat `pointer` pada `target_pointers`.
     - Jika status `MAPPED`: verifikasi `parse_rational(disp.normalized_rational) == exact_val`. Ketidakcocokan (mis. sumber `100`, PSIR `120`, `P04`) $\to$ `FAILED` (`PSV_VALUE_MISMATCH`).
     - Jika status `DERIVED`: ambil `DerivationProof` sesuai `derivation_id`, verifikasi `raw_values` cocok dengan span sumber, lalu hitung ulang hasil `operation` memakai `fractions.Fraction`. Jika hasil hitung ulang $\neq \text{exact\_val}$ (mis. `500 * 1/100 != 1/2`, `P11`) $\to$ `FAILED` (`PSV_DERIVATION_MISMATCH`).
     - Jika tidak ada `DispositionRecord` sama sekali (dan bukan asumsi eksplisit `proposed_assumption`) $\to$ `FAILED` (`PSV_UNGROUNDED_DATA`, menangkap `P08`).
  3. **Validasi status disposisi:**
     - `IRRELEVANT` wajib punya `justification` non-kosong (`P13` $\to$ `PASSED` + catatan review).
     - `AMBIGUOUS` wajib menunjuk `question_id` yang ada di `psir.open_questions`.
     - `UNSUPPORTED` meneruskan bendera `UNSUPPORTED` ke gate (`P20`).
  4. **Entity grounding:** setiap anggota himpunan indeks di `psir.data` (mis. `"A"`, `"B"`) wajib muncul pada span `entity` yang dirujuk atau tercatat sebagai `domain_convention`.
- **Evidence:** `{checked_numeric_leaves, verified_derivations, value_mismatches, ungrounded_pointers}`.

---

### `PSV-04` — Semantic Grounding Validator
- **Severity:** `BLOCKING` (bila kontradiksi semantik meyakinkan) · `CLARIFICATION` / `INCONCLUSIVE` (bila struktur linguistik di luar cakupan aturan)
- **Tujuan:** Memverifikasi keselarasan makna matematis (*Semantic Operator Grounding*), bukan sekadar keberadaan kutipan (menangkap `P05`, `P06`, `P07`, `P10`, `P19`).
- **Algoritma deterministik (berbasis jendela klausa & cakupan negasi):**
  1. **Analisis polaritas negasi:** deteksi penanda negasi lokal (`tidak`, `bukan`, `jangan`, `tanpa`, `not`, `no`, `never`) sebelum kata kunci perbandingan:
     - `tidak melebihi` / `tidak lebih dari` $\to$ `le` ($\le$).
     - `tidak kurang dari` / `tidak di bawah` $\to$ `ge` ($\ge$).
     - `tidak boleh negatif` $\to$ `ge 0`.
     - Jika ditemukan $\ge 2$ negasi bersarang atau penanda bertentangan dalam satu span $\to$ **`INCONCLUSIVE`** (`PSV_SEMANTIC_COMPLEX_NEGATION`), jangan menebak!
  2. **Relation operator grounding per `requirement_link` (`explicit_requirement`):**
     - Ekstrak operator formal utama pada `predicate` PSIR (`le`, `ge`, `eq`, `lt`, `gt`).
     - Ekstrak isyarat relasi dari teks span tertaut.
     - Jika span secara tegas menyatakan batas atas (`maksimal`, `kapasitas`, `paling banyak`, `tidak melebihi`, `at most`) namun predikat PSIR memakai `ge` (tanpa pembalikan tanda koefisien negatif) $\to$ **`FAILED`** (`PSV_OPERATOR_POLARITY_MISMATCH`, menangkap `P05`, `P19`).
     - Demikian pula sebaliknya untuk batas bawah (`minimal`, `paling sedikit`, `wajib memenuhi`, `at least` vs `le`) dan kesamaan (`tepat`, `harus sama dengan`, `exactly` vs `le`/`ge`).
     - *Normalisasi bentuk aljabar:* sebelum membandingkan `le` vs `ge`, kanonisasi predikat ke bentuk standar $\sum a_j x_j \;\text{rel}\; b$ dengan konstanta RHS di sisi kanan agar $-2A - B \ge -100$ dikenali ekuivalen dengan $2A + B \le 100$ (nol *false rejection* atas reformulasi tanda!).
  3. **Objective direction grounding (`objective_link`):**
     - Span objektif mengandung `maksimalkan` / `maksimal` (pada klausa tujuan) / `terbesar` / `maximize` $\to$ wajib `direction == "max"`; `minimalkan` / `terkecil` / `biaya terendah` / `minimize` $\to$ wajib `direction == "min"`. Ketidakcocokan $\to$ **`FAILED`** (`PSV_OBJECTIVE_DIRECTION_MISMATCH`, menangkap `P06`).
  4. **Explicit domain grounding (`decision_field_links`):**
     - Jika span menyatakan eksplisit `pecahan` / `kontinu` / `fractional` / `continuous` sementara PSIR menambahkan predikat `is_int` atau `is_binary` $\to$ **`FAILED`** (`PSV_DOMAIN_CONFLICT`, menangkap `P07`).
     - Jika span menyatakan eksplisit `bilangan bulat` / `utuh` / `integer` sementara PSIR tidak memuat `is_int` $\to$ **`FAILED`**.
  5. **Entity–value binding proximity check (`entity_value_bindings`):**
     - Untuk setiap pasangan `(entity_1, val_1)` dan `(entity_2, val_2)` yang muncul dalam kalimat/klausa yang sama, periksa urutan & jarak token antara penyebutan `entity_i` dan angka `val_i` pada teks sumber. Jika angka `val_1` secara tak ambigu terikat ke `entity_2` (dan `val_2` terikat ke `entity_1`) dalam klausa terpisah seperti *"Produk A memberikan keuntungan Rp40.000, sedangkan produk B memberikan keuntungan Rp30.000"* $\to$ **`FAILED`** (`PSV_ENTITY_VALUE_SWAP`, menangkap `P10`).
  6. **Fail-safe boundary:** jika span valid tetapi tidak mengandung isyarat leksikal yang dikenal aturan di atas, kembalikan `INCONCLUSIVE` (`PSV_SEMANTIC_UNVERIFIABLE_PHRASING`) untuk diverifikasi manusia melalui `PSV-09`.
- **Evidence:** `{checked_requirements, checked_objective, checked_domains, checked_bindings, mismatches, inconclusive_items}`.

---

### `PSV-05` — Dimensional Validator
- **Severity:** `BLOCKING` (ketidakcocokan dimensi atau faktor konversi salah) · `INCONCLUSIVE` (jika `data_units` tidak lengkap sehingga dimensi tidak dapat disimpulkan)
- **Tujuan:** Menjamin konsistensi satuan dan validitas konversi eksak langsung pada PSIR sebelum pembuatan MIR (menangkap `P11`, menerima `P12`).
- **Algoritma deterministik:**
  1. **Validasi tabel konversi pada `derivations` (`operation == "unit_conversion"`):**
     - Cocokkan pasangan `(raw_unit, target_unit)` pada tabel konversi kanonik eksak (`g -> kg: 1/1000`, `kg -> g: 1000`, `mg -> g: 1/1000`, `kg -> ton: 1/1000`, `menit -> jam: 1/60`, `jam -> menit: 60`, `detik -> jam: 1/3600`, `cm -> m: 1/100`, `ribu_idr -> idr: 1000`, `juta_idr -> idr: 1000000`, dll.).
     - Jika `exact_factor` berbeda dari tabel kanonik (mis. `g -> kg` memakai `1/100`, `P11`) $\to$ **`FAILED`** (`PSV_UNIT_CONVERSION_ERROR`).
     - Jika pasangan satuan tidak ada di tabel kanonik $\to$ **`INCONCLUSIVE`** (`PSV_UNKNOWN_UNIT_CONVERSION`), wajib tinjauan manusia.
  2. **Aljabar dimensi pada ekspresi deklaratif PSIR:**
     - Setiap variabel keputusan mewarisi satuan dari `decision_space[].unit`; setiap `/data/*` mengambil eksponen satuan dari `data_units`.
     - Aturan inferensi identik dengan `DIM-01..02` MMVE: penjumlahan/pengurangan dan kedua sisi relasi (`le`/`ge`/`eq`) wajib berdimensi sama; perkalian menjumlahkan vektor eksponen; pembagian mengurangkan vektor eksponen; hasil `objective.expression` wajib cocok dengan `objective.unit`.
- **Evidence:** `{verified_conversions, expression_checks, dimensional_errors}`.

---

### `PSV-06` — Mathematical Consistency Validator
- **Severity:** `BLOCKING`
- **Tujuan:** Memvalidasi keterbentukan formal PSIR dan menegakkan batas teori yang didukung (LP, IP, MILP deterministik skalar tunggal).
- **Algoritma deterministik:**
  1. Jalankan validasi struktural & deklaratif existing (`validate_psir`: `PRE-01` dan `PRE-03` tanpa mensyaratkan konfirmasi `PRE-02`, karena konfirmasi ditangani `PSV-10`).
  2. Cek kontrak: jika kontrak tidak terdaftar atau mengandung operator/teori di luar LP/IP/MILP (`DECL_NONLINEAR`, `DECL_UNSUPPORTED_OP`, multi-objektif, atau penanda stokastik/ketidakpastian eksplisit pada `dispositions` berstatus `UNSUPPORTED`) $\to$ **`UNSUPPORTED`** (`P20`).
  3. Pastikan himpunan indeks berhingga dan tidak kosong secara tak sengaja, seluruh JSON Pointer dan referensi observasi/variabel teresolusi, serta seluruh angka adalah rasional eksak terhingga.
- **Evidence:** `{psir_schema_ok, contract, linearity_ok, unsupported_features}`.

---

### `PSV-07` — Mathematical Diagnostics Engine (Z3 atas PSIR + Minimisasi MUS)
- **Severity:** `DIAGNOSTIC` (**tidak pernah** otomatis menghasilkan `specification_validation = FAILED`!)
- **Tujuan:** Mendiagnosis sifat matematis intrinsik dari $\mathcal{P}$ secara independen dari MIR: kelayakan (*feasibility*), keterbatasan (*boundedness*), kardinalitas (*singleton*), batas tersirat per variabel, dan **Minimal Unsatisfiable Subset (MUS)** bila infeasible (`P14`, `P15`).
- **Algoritma deterministik (menggunakan `Z3SubprocessBackend` terisolasi dengan batas waktu ketat):**
  1. **Encode $\mathcal{P}$ langsung ke SMT-LIB 2.x** memakai encoder deklaratif `PSIR_SMT_ENCODERS["declarative"]`, memberi label pelacakan unik `(:named r_id)` pada setiap aturan $r \in \mathcal{R}$.
  2. **Uji Kelayakan (`feasibility`):**
     - `SAT` $\to$ `FEASIBLE` (simpan saksi layak $x^{(0)}$ untuk `PSV-09`).
     - `UNSAT` $\to$ `INFEASIBLE`.
     - `UNKNOWN`/`TIMEOUT` $\to$ `UNKNOWN`.
  3. **Algoritma Minimisasi MUS (hanya saat `INFEASIBLE`):**
     - **Tahap A (Raw Core):** panggil `(get-unsat-core)` pada Z3 untuk memperoleh himpunan awal $C_0 \subseteq \mathcal{R}$ yang masih `UNSAT`. *(Catatan: $C_0$ belum dijamin minimal.)*
     - **Tahap B (Deletion-Based Minimization):** inisialisasi $M \leftarrow C_0$ (diurutkan deterministik menurut ID aturan) dan `mus_verified = True`. Untuk setiap aturan $r \in C_0$:
       - Uji kelayakan $M \setminus \{r\}$ dengan anggaran waktu `mus_step_timeout_ms`.
       - Jika `UNSAT`: hapus $r$ dari $M$ ($r$ redundan terhadap konflik).
       - Jika `SAT`: pertahankan $r$ di $M$ ($r$ esensial bagi konflik).
       - Jika `UNKNOWN`/`TIMEOUT`: pertahankan $r$ di $M$ secara konservatif dan tandai `mus_verified = False` (jujur melaporkan bahwa minimalitas tidak sepenuhnya terbukti).
     - Hasil akhir: `conflict_mus = sorted(M)` dan `mus_minimality_verified: bool`.
  4. **Uji Keterbatasan (`boundedness`, terpisah dari kelayakan!):**
     - Hanya dijalankan bila `feasibility == FEASIBLE` (jika `INFEASIBLE`, set `boundedness = NOT_APPLICABLE`).
     - Jalankan Z3 `Optimize()` (subproses terisolasi) atas $\mathcal{P}$ dengan target `maximize(J)` / `minimize(J)`:
       - Jika batas atas/bawah optimal tak hingga (`oo` / `-oo`) $\to$ `UNBOUNDED` (`P15`), dan sintesis sinar peningkatan $d$ (`f(x^{(0)} + t d) -> +oo` / `-oo`) bila LP.
       - Jika optimal terhingga $\to$ `BOUNDED`.
       - Jika timeout/unknown $\to$ `UNKNOWN`.
  5. **Uji Kardinalitas (`cardinality_hint`) & Batas Tersirat (`implied_bounds`):**
     - Jika `FEASIBLE`: jalankan kueri dua titik berbeda $\exists x_1, x_2 \in F_{\mathcal{P}}: x_1 \neq x_2$. `UNSAT` $\to$ `SINGLETON`; `SAT` $\to$ `MULTIPLE`.
     - Untuk setiap koordinat $x_j$ (selama $|X| \le 50$): periksa apakah $\min_{x \in F_{\mathcal{P}}} x_j$ dan $\max_{x \in F_{\mathcal{P}}} x_j$ terhingga; simpan `has_implied_finite_bounds[j]` untuk mencegah *false ambiguity* pada `PSV-08`.
- **Evidence:** `{feasibility, boundedness, cardinality_hint, conflict_mus, mus_minimality_verified, implied_finite_bounds, diagnostic_runtime_ms}`.

---

### `PSV-08` — Ambiguity & Assumption Analyzer
- **Severity:** `CLARIFICATION`
- **Tujuan:** Membedakan 5 kategori epistemik secara disiplin dan hanya mengangkat klarifikasi yang benar-benar diperlukan (menghindari *false ambiguity* ketika batas sudah tersirat secara logis).
- **Algoritma deterministik:**
  1. **Cek asumsi belum disetujui:** setiap entri pada `psir.assumptions` berstatus `"proposed"` atau link ber-`epistemic_origin == "proposed_assumption"` tanpa persetujuan di `ConfirmationRecord` dicatat sebagai `pending_assumptions` (memblokir penguncian pada `P17`).
  2. **Cek pertanyaan terbuka:** setiap entri pada `psir.open_questions` berstatus `"open"` dicatat sebagai `unresolved_questions`.
  3. **Deteksi ambiguitas domain (`P16`):** untuk setiap medan pada `decision_space`:
     - Jika `domain_origin == "unresolved_ambiguity"` ATAU teks sumber tidak memuat isyarat domain eksplisit (`kontinu`/`pecahan`/`bulat`/`integer`/`biner`) dan tidak ada `domain_convention` yang dikonfirmasi $\to$ otomatis angkat pertanyaan klarifikasi terstruktur (`"Apakah variabel <field> boleh bernilai pecahan atau harus bilangan bulat?"`).
  4. **Deteksi batas atas *tidak* memicu *false ambiguity*:** jika sebuah variabel tidak punya batas atas eksplisit, periksa `PSV-07.implied_finite_bounds`. Apabila sudah memiliki batas atas terhingga yang tersirat dari kendala kapasitas (mis. $2A + B \le 100 \wedge B \ge 0 \implies A \le 50$), tandai sebagai `logically_derived` — **bukan** ambiguitas!
  5. **Deteksi ketidaksamaan ketat & multi-objektif:** frasa `"kurang dari"`/`"lebih dari"` pada variabel kontinu mengangkat pertanyaan klarifikasi inklusivitas ($\le$ vs ketat); frasa dua tujuan berlawanan mengangkat status `UNSUPPORTED` atau klarifikasi prioritas.
- **Evidence:** `{epistemic_breakdown, pending_assumptions, unresolved_questions, auto_generated_clarifications}`.

---

### `PSV-09` — Deterministic Explanation Engine
- **Severity:** `ADVISORY` (wajib dieksekusi untuk menghasilkan artefak konfirmasi manusia)
- **Tujuan:** Menerjemahkan PSIR formal ke bentuk yang dapat diaudit oleh pengguna bisnis **secara 100% deterministik tanpa LLM** (nol halusinasi *back-translation*).
- **Algoritma deterministik:**
  1. **Back-translation aljabar terstruktur:** render setiap variabel keputusan (beserta domain, satuan, dan kategori epistemik), setiap aturan kelayakan (persamaan linear + kutipan sumber `exact_quote` berdampingan), objektif (arah + rumus + satuan + kontrak `preference_only`/`value_equivalent`), daftar derivasi (`DERIVED`), dan daftar item diabaikan (`IRRELEVANT` + justifikasi).
  2. **Sintesis 2–3 skenario keputusan konkret berbasis Z3:**
     - Jika `feasibility == FEASIBLE`:
       - **Contoh 1 (Layak):** tampilkan saksi layak $x^{(0)}$ dari `PSV-07` beserta evaluasi eksak `evaluate_psir_decision` (nilai objektif & pemakaian sumber daya).
       - **Contoh 2 (Ditolak):** untuk satu aturan $r \in \mathcal{R}$, cari saksi $x^{\text{bad}}$ via Z3 yang melanggar $r$ sambil memenuhi batas non-negatif; tampilkan dengan pesan persis aturan mana yang dilanggar.
       - **Contoh 3 (Preferensi, bila `MULTIPLE`):** tampilkan dua titik layak berbeda $x^{(0)}, x^{(1)}$ dan mana yang lebih disukai PSIR.
     - Jika `feasibility == INFEASIBLE`: tampilkan penjelasan setiap aturan di dalam `conflict_mus` berdampingan dengan kutipan teks sumbernya.
     - Jika `boundedness == UNBOUNDED`: tampilkan titik awal $x^{(0)}$ beserta arah peningkatan yang membuat nilai tujuan tak terbatas.
- **Evidence:** `{rendered_spec_markdown, concrete_examples, explanation_sha256}`.

---

### `PSV-10` — Confirmation & Integrity Validator
- **Severity:** `BLOCKING` (untuk dimensi `user_confirmation`)
- **Tujuan:** Memastikan persetujuan pengguna sah, lengkap, dan masih berlaku terhadap versi spesifikasi terkini (menangkap `P17`, `P18`).
- **Algoritma deterministik:**
  1. Hitung tiga hash aktual:
     - `actual_source_sha256` (hash kanonik `SourceCorpus`),
     - `actual_psir_sha256 = sha256_canonical_json(psir)`,
     - `actual_report_sha256 = sha256_canonical_json(psve_report_without_confirmation)`.
  2. Jika `confirmation_record` adalah `None` $\to$ `user_confirmation = PENDING`.
  3. Bandingkan ketiganya terhadap `confirmation_record.{source_sha256, psir_sha256, verification_report_sha256}`:
     - Jika salah satu tidak cocok (mis. PSIR diubah pasca-konfirmasi, `P18`) $\to$ **`user_confirmation = INVALIDATED`** (`PSV_CONFIRMATION_HASH_MISMATCH`).
  4. Periksa kelengkapan persetujuan:
     - Seluruh ID di `PSV-08.pending_assumptions` harus tercantum pada `confirmed_assumptions` (jika tidak $\to$ `PENDING`, menangkap `P17`).
     - Seluruh ID di `PSV-08.unresolved_questions` harus tercantum pada `resolved_questions`.
     - Jika `PSV-07.feasibility == INFEASIBLE`, `acknowledged_diagnostics` wajib memuat `INFEASIBLE` (`P14`).
     - Jika `PSV-07.boundedness == UNBOUNDED`, `acknowledged_diagnostics` wajib memuat `UNBOUNDED` (`P15`).
     - Jika ada item `INCONCLUSIVE` pada `PSV-01..PSV-06`, setiap item wajib memiliki entri `manual_review_overrides` berstatus `accepted_after_review` dengan justifikasi non-kosong.
  5. Jika seluruh syarat terpenuhi $\to$ **`user_confirmation = CONFIRMED`**.
- **Evidence:** `{confirmation_status, hash_checks, missing_assumptions, missing_questions, missing_diagnostic_acks}`.
