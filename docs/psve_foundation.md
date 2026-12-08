# Fondasi Problem Specification Verification Engine (PSVE) — Fase 1

Dokumen fondasi riset dan perancangan **Problem Specification Verification Engine (PSVE)** sebelum penyusunan katalog aturan rinci (`PSV-01..PSV-10`) maupun implementasi kode. Mengikuti prinsip proyek (**mathematics-first, verification-first, deterministic-first, software-second**), dokumen ini menjawab tiga pertanyaan fundamental:

1. **Problem Specification Anatomy** — Apa saja komponen fundamental spesifikasi permasalahan optimasi?
2. **Problem Specification Traceability** — Bagaimana membuktikan asal-usul, derivasi, dan kesesuaian semantik setiap komponen spesifikasi?
3. **Problem Specification Correctness** — Apa definisi spesifikasi yang benar, dan bagian mana yang dapat diverifikasi secara deterministik versus memerlukan klarifikasi atau konfirmasi manusia?

Dokumen terkait: [PROJECT_CONTEXT.md](../PROJECT_CONTEXT.md) · [Spesifikasi PSIR 0.1.0](problem_specification.md) · [Formalisasi Kebenaran MMVE](mathematical_correctness.md) · [Katalog Aturan MMVE](verification_rule_catalog.md).

---

## 1. Posisi PSVE dalam Arsitektur Tiga Lapisan Verifikasi

```mermaid
flowchart TD
  A["Natural Language Requirements (Source Corpus U)"] --> B["LLM Requirement Extractor"]
  B --> C["Draft PSIR + Traceability & Dispositions"]
  A --> D["Problem Specification Verification Engine (PSVE)"]
  C --> D
  D --> E{"PSVE Gate (3 Dimensi)"}
  E -->|"Spec FAILED / Clarification"| F["Repair Extractor atau Klarifikasi Pengguna"]
  F --> B
  E -->|"Spec PASSED + Diagnostics + Human Confirmation"| G["Locked PSIR (3-Hash Confirmation Record)"]
  G --> H["LLM Mathematical Model Generator (PSIR -> MIR)"]
  H --> I["Mathematical Model Verification Engine (MMVE)"]
  G --> I
  I -->|"PASSED_FORMALLY_VERIFIED"| J["Deterministic Compiler & HiGHS Solver"]
  J --> K["Solution Verification Engine"]
  G --> K
```

Ketiga mesin verifikasi menjawab pertanyaan fundamental yang berbeda dan **tidak saling menggantikan**:

| Lapisan Verifikasi | Batas yang Dijembatani | Pertanyaan Fundamental | Jenis Jaminan |
| --- | --- | --- | --- |
| **PSVE** | Informal (NL/dokumen) $\to$ Formal (PSIR) | Apakah spesifikasi merepresentasikan kebutuhan pengguna secara setia, lengkap, dan transparan? | Grounding & sanitasi deterministik + deteksi ambiguitas + back-translation + **konfirmasi manusia terikat** |
| **MMVE** | Formal (PSIR) $\leftrightarrow$ Formal (MIR) | Apakah model matematika ekuivalen dengan spesifikasi formal? | **Bukti formal SMT (`UNSAT`)** dalam cakupan instans tetap & teori linear |
| **Solution Verification Engine** | Output Solver (float) $\leftrightarrow$ MIR & PSIR (eksak) | Apakah solusi memenuhi model dan spesifikasi bisnis secara independen? | Evaluasi residual rasional eksak + oracle PSIR independen |

---

## 2. Pertanyaan Fundamental I — Problem Specification Anatomy

Spesifikasi permasalahan optimasi deterministik (LP, IP, MILP dengan satu objektif skalar dan data instans tetap) tersusun atas **lima lapisan anatomis** yang harus dipisahkan secara tegas:

### 2.1 Lapisan 1 — Source Corpus ($U$)
Masukan mentah pengguna yang dikunci sebelum ekstraksi/verifikasi:
- Identitas sumber ber-ID stabil (`source_id`), isi teks/tabel kanonik, dan hash integritas **`source_sha256`**.
- Unit analisis deterministik yang diekstrak tanpa LLM: daftar klausa/kalimat berkoordinat karakter `[char_start, char_end)`, token kuantitatif (angka beserta satuan tekstual terdekat), dan kandidat entitas/label.

### 2.2 Lapisan 2 — Formal Problem Core ($\mathcal{P}$)
Inti matematis bebas-solver dari PSIR:
$$\mathcal{P} = (X, \Theta, O, \mathcal{R}, J)$$
- **Ruang keputusan bisnis ($X$):** variabel keputusan dalam representasi bisnis (`total_map` / `sparse_tuple`), sumbu indeks berhingga, domain (`real`, `integer`, `binary`), dan satuan fisik/moneter.
- **Data tetap instans ($\Theta$):** himpunan indeks dan parameter bernilai rasional eksak (`fractions.Fraction`) beserta satuan.
- **Observasi turunan ($O$):** kuantitas turunan deterministik dari keputusan (mis. stok akhir periode melalui rekurensi `prev_obs`).
- **Himpunan aturan kelayakan ($\mathcal{R}$):** konjungsi predikat linear deklaratif yang mendefinisikan daerah layak $F_{\mathcal{P}} = \{x \in X \mid \bigwedge_{r \in \mathcal{R}} r(x; \Theta)\}$.
- **Fungsi tujuan tunggal ($J$):** tupel $(\text{direction} \in \{\text{min}, \text{max}\}, f_{\mathcal{P}}(x;\Theta), \text{unit}_J, \text{objective\_contract} \in \{\text{preference\_only}, \text{value\_equivalent}\})$.

### 2.3 Lapisan 3 — Epistemic & Origin Classification
Setiap elemen di dalam $\mathcal{P}$ **wajib** memiliki kategori epistemik eksplisit agar sistem tidak mencampurkan fakta pengguna dengan tebakan LLM:

| Kategori Epistemik | Definisi | Contoh | Konsekuensi PSVE |
| --- | --- | --- | --- |
| **`explicit_requirement`** | Dinyatakan langsung pada teks sumber dan didukung bukti span + semantik. | *"Kapasitas mesin maksimal 100 jam."* | Wajib lulus `PSV-01`, `PSV-03`, `PSV-04`. |
| **`logically_derived`** | Implikasi logis/matematis dari kebutuhan eksplisit atau derivasi satuan yang terverifikasi eksak. | $500\text{ g} \to 1/2\text{ kg}$; atau batas tersirat $A \le 50$ dari $2A+B \le 100 \wedge B \ge 0$. | Wajib disertai `DerivationProof` deterministik; **tidak** dianggap halusinasi atau ambiguitas. |
| **`domain_convention`** | Konvensi kuat domain bisnis yang tidak tertulis eksplisit di teks. | Jumlah truk/karyawan umumnya `integer` dan nonnegatif. | Wajib dicatat eksplisit sebagai inferensi konvensi & ditampilkan pada ringkasan konfirmasi. |
| **`proposed_assumption`** | Asumsi pemodelan yang diusulkan ekstraktor saat teks tidak menentukan. | *"Biaya simpan dihitung dari stok akhir periode."* | **Memblokir** penguncian PSIR sampai disetujui pengguna (`confirmed_assumptions`). |
| **`unresolved_ambiguity`** | Terdapat $\ge 2$ interpretasi matematis yang mengubah $F_{\mathcal{P}}$ atau urutan preferensi $J$. | *"Jumlah produksi optimal"* tanpa arah `min`/`max`, atau domain unit tidak jelas apakah boleh pecahan. | Mengangkat pertanyaan klarifikasi terstruktur; memblokir penguncian sampai terjawab (`resolved_questions`). |

### 2.4 Lapisan 4 — Traceability, Disposition & Derivation Metadata
Menghubungkan setiap segmen di $U$ dengan elemen di $\mathcal{P}$ secara dua arah (dirinci pada §3). Metadata ini disimpan terpisah dari inti matematis evaluasi oracle, persis seperti pemisahan bukti pada MMVE.

### 2.5 Lapisan 5 — Confirmation & Integrity Binding Record
Rekaman persetujuan manusia yang mengikat integritas seluruh rantai artefak (bukan sekadar satu hash JSON):

```json
{
  "source_sha256": "...",
  "psir_sha256": "...",
  "verification_report_sha256": "...",
  "confirmed_by": "user_id",
  "confirmed_at": "2026-12-08T00:00:00Z",
  "confirmed_assumptions": ["A-1"],
  "resolved_questions": [{"id": "Q-1", "answer": "continuous_real"}],
  "acknowledged_diagnostics": []
}
```

**Aturan invalidasi keras:** perubahan sekecil apa pun pada teks sumber (`source_sha256`), isi PSIR (`psir_sha256`), atau laporan verifikasi PSVE (`verification_report_sha256`) secara otomatis mengubah status konfirmasi menjadi **`INVALIDATED`** dan mewajibkan verifikasi serta konfirmasi ulang sebelum PSIR dapat masuk ke MMVE.

---

## 3. Pertanyaan Fundamental II — Problem Specification Traceability

Bagaimana membuktikan asal-usul setiap komponen spesifikasi tanpa jatuh pada *false acceptance* (kutipan ada tapi makna terbalik) maupun *false rejection* (angka kontekstual atau hasil konversi satuan yang sah)?

### 3.1 Objek Metamodel Keterlacakan
1. **`SourceSpan`**: `{source_id, char_start, char_end, exact_quote}`. Validasi deterministik (`PSV-01`) memverifikasi bahwa `source_text[char_start:char_end] == exact_quote` secara persis — menolak kutipan palsu atau salah indeks (`P09`).
2. **`DispositionRecord` (6 Status Disposisi Informasi)**: setiap item informasi (angka, entitas, klausa) yang terdeteksi pada teks sumber $U$ harus memiliki salah satu disposisi berikut:

| Status Disposisi | Makna | Syarat Validitas Deterministik | Contoh |
| --- | --- | --- | --- |
| **`MAPPED`** | Dipetakan langsung ke elemen PSIR (JSON Pointer). | Pointer target ada di PSIR dan nilai/entitas cocok. | `100` $\to$ `/data/machine_cap` |
| **`DERIVED`** | Digunakan melalui derivasi matematis/konversi satuan. | Wajib memuat `DerivationProof` rasional eksak (input, rumus/faktor konversi, output = nilai PSIR). | `500 gram` $\xrightarrow{\times 1/1000}$ `1/2 kg` (`P12`) |
| **`IRRELEVANT`** | Informasi kontekstual yang tidak memengaruhi model optimasi. | Wajib memuat alasan/justifikasi eksplisit; ditampilkan ringkas pada konfirmasi pengguna. | *"Perusahaan berdiri tahun 1998"* (`P13`) |
| **`AMBIGUOUS`** | Terbaca di sumber, tetapi memiliki lebih dari satu tafsir formal. | Wajib tertaut ke `open_questions` yang aktif. | Domain kontinu vs integer tak disebut (`P16`) |
| **`UNMAPPED`** | Belum dipetakan ke PSIR dan belum dijustifikasi. | **Menandakan potensi omisi** (`PSV-02` / `PSV-03` `FAILED` atau `INCONCLUSIVE`). | Kapasitas tenaga kerja `80` terlupa (`P03`) |
| **`UNSUPPORTED`** | Kebutuhan nyata di luar teori linear deterministik LP/IP/MILP. | Wajib diblokir *fail-closed* sebagai di luar cakupan (`P20`). | Kendala kuadratik $x_1 x_2 \le 50$ atau stokastik |

3. **`DerivationProof`**: `{source_spans, raw_value, raw_unit, target_pointer, target_value, target_unit, operation, exact_factor}` — dievaluasi ulang secara deterministik menggunakan `fractions.Fraction` dan tabel konversi satuan eksak (sehingga `500 g -> 5 kg` ditolak di `P11`, sedangkan `500 g -> 1/2 kg` diterima di `P12`).

### 3.2 Koreksi Fundamental: Semantic Operator Grounding $\neq$ Keberadaan Kutipan
Keberadaan `source_quote` yang sah **bukan bukti kebenaran semantik**. Pada contoh:
> *"Kapasitas mesin maksimal 100 jam."* $\longrightarrow$ PSIR: $2A + B \ge 100$

Kutipan, angka `100`, dan satuan `jam` semuanya cocok, tetapi **makna matematisnya terbalik** (`P05`, `P19`). Oleh karena itu, `PSV-04` (*Semantic Grounding Validator*) wajib melakukan **Semantic Operator Grounding** berbasis konteks klausa, negasi, dan cakupan kalimat:

| Isyarat Semantik (dengan analisis negasi & konteks) | Relasi / Arah / Domain Ekspektasi | Jebakan Konteks & Negasi yang Wajib Ditangani |
| --- | --- | --- |
| *maksimal, paling banyak, tidak melebihi, batas atas, at most* | $\le$ (`le`) | Negasi ganda (*"tidak boleh kurang dari"*) $\to$ $\ge$ |
| *minimal, paling sedikit, sekurang-kurangnya, wajib memenuhi, at least* | $\ge$ (`ge`) | *"minimal kerugian"* adalah arah objektif (`min`), bukan kendala $\ge$ |
| *tepat, sama dengan, persis, harus sebesar, exactly* | $=$ (`eq`) | Bedakan definisi parameter (*"keuntungan tepat Rp40.000/unit"*) dari kendala |
| *kurang dari, di bawah / lebih dari, di atas* | `<` / `>` (peringatan ketidaksamaan ketat di LP!) | LP kontinu menutup himpunan layak ($\le$/$\ge$); wajib angkat klarifikasi atau konversi integer |
| *tidak boleh negatif, minimal nol, nonnegatif* | $x \ge 0$ | Periksa apakah berlaku untuk semua variabel atau subset tertentu |
| *maksimalkan, sebesar-besarnya, keuntungan maksimal* | `direction = "max"` | Bedakan frasa tujuan utama vs kata *"maksimal"* pada kendala kapasitas |
| *minimalkan, sekecil-kecilnya, biaya terendah* | `direction = "min"` | Cek kesesuaian tanda koefisien biaya vs keuntungan |
| *boleh pecahan, kontinu* vs *bilangan bulat, utuh* vs *ya/tidak, pilih/tidak* | `real` vs `integer` vs `binary` | Jika berlawanan dengan domain PSIR (mis. teks *"boleh pecahan"* tapi PSIR `integer`, `P07`) $\to$ **REJECT** |
| Pengikatan pasangan Entitas–Nilai (*entity-value binding*) | `profit[A]=40000, profit[B]=30000` | Menangkap pertukaran koefisien antar produk dalam klausa yang sama (`P10`) |

**Batas kejujuran `PSV-04`:** jika kalimat terlalu kompleks, ambigu secara sintaksis, atau mengandung konstruksi linguistik yang tidak tercakup aturan deterministik, `PSV-04` **wajib mengembalikan `INCONCLUSIVE`** (bukan `PASSED` paksa) dan mengarahkan kasus tersebut ke *Deterministic Back-Translation* + tinjauan manusia.

---

## 4. Pertanyaan Fundamental III — Problem Specification Correctness

### 4.1 Definisi Formal Kebenaran Spesifikasi
Diberikan korpus sumber terkunci $U$, draft spesifikasi $\mathcal{P}$, dan metadata keterlacakan $\mathcal{T}$, spesifikasi $\mathcal{P}$ dinyatakan **valid terhadap kriteria deterministik PSVE** apabila seluruh enam syarat berikut terpenuhi:

1. **Keterbentukan Matematis & Dimensional (*Well-Formedness*):** $\mathcal{P}$ valid terhadap skema PSIR 0.1.0, seluruh simbol/pointer teresolusi, predikat dan objektif berada dalam teori linear yang didukung (LP/IP/MILP), serta seluruh ekspresi dan konversi konsisten secara dimensional (`PSV-05`, `PSV-06`).
2. **Kesetiaan Sumber (*Reverse Grounding / No Hallucination*):** setiap entri data, entitas, aturan, dan objektif memiliki asal eksplisit (`SourceSpan` valid), `DerivationProof` terverifikasi, `domain_convention` tercatat, atau `proposed_assumption` yang diakui — nol kutipan palsu dan nol kendala/angka fiktif tanpa sumber (`PSV-01`, `PSV-03`).
3. **Cakupan Kebutuhan (*Forward Grounding / No Silent Omission*):** setiap angka, entitas, dan klausa kebutuhan pada $U$ memiliki disposisi sah (`MAPPED`, `DERIVED`, `IRRELEVANT` berjustifikasi, `AMBIGUOUS`, atau `UNSUPPORTED`); nol item berstatus `UNMAPPED`, dan nol *dead data* yang terekstrak namun tak terpakai tanpa alasan (`PSV-02`, `PSV-03`).
4. **Keselarasan Semantik (*Semantic Alignment*):** seluruh operator relasi, arah objektif, pengikatan entitas–nilai, negasi, dan domain eksplisit selaras dengan bukti sumber pada cakupan aturan yang didukung (`PSV-04`).
5. **Transparansi Asumsi & Ambiguitas:** seluruh asumsi tak eksplisit diklasifikasikan secara benar (tidak menyamar sebagai *explicit requirement*), dan seluruh ambiguitas pemblokir telah diangkat sebagai pertanyaan klarifikasi (`PSV-08`).
6. **Konfirmasi Manusia Terikat (*Bound Confirmation*):** terdapat `ConfirmationRecord` yang valid secara kriptografis atas 3 hash (`source_sha256`, `psir_sha256`, `verification_report_sha256`), seluruh asumsi & pertanyaan terselesaikan, serta seluruh diagnostik kritis telah diakui (*acknowledged*) oleh pengguna (`PSV-10`).

### 4.2 Pemisahan Tegas: Specification Correctness vs Problem Feasibility / Boundedness
**Koreksi fundamental:** *infeasibility* atau *unboundedness* adalah **sifat matematis dari masalah bisnis**, **bukan** bukti bahwa PSIR salah!

| Kondisi Masalah Bisnis | Apakah PSIR Salah? | Status `Specification Validation` | Status `Mathematical Diagnostics` | Tindakan PSVE |
| --- | --- | --- | --- | --- |
| PSIR salah mengekstrak (mis. $\le$ dibalik jadi $\ge$, angka 100 jadi 120) | **Ya** | `FAILED` | *(sekunder)* | **Reject** / kembalikan ke repair extractor |
| Kebutuhan asli kontradiktif ($x \ge 150 \wedge x \le 100$, `P14`) | **Tidak** | `PASSED` *(bila grounding & semantik benar)* | `INFEASIBLE` + **MUS** | Tampilkan **diagnostik konflik + MUS** dan wajibkan **konfirmasi sadar** pengguna (`acknowledged_diagnostics`) |
| Kebutuhan asli tidak terbatas (`P15`) | **Tidak** | `PASSED` | `UNBOUNDED` | Tampilkan **diagnostik unboundedness** + arah sinar tak terbatas untuk konfirmasi pengguna |
| Himpunan layak tepat satu titik ($\|F_{\mathcal{P}}\| = 1$) | **Tidak** | `PASSED` | `FEASIBLE` (`singleton = true`) | Valid; tampilkan diagnostik opsional bahwa urutan preferensi vakum |

**Catatan penting tentang konflik minimal (MUS):** `unsat_core()` standar pada Z3 **tidak menjamin minimalitas** (*minimal unsatisfiable subset*). Oleh karena itu, `PSV-07` membedakan antara *raw UNSAT core* dan **MUS terverifikasi** (yang bila diaktifkan diperoleh melalui minimisasi iteratif seperti *deletion-based minimization* / QuickXplain atas himpunan aturan $\mathcal{R}$).

### 4.3 Batas Verifikasi Deterministik vs Keputusan Manusia

| Kategori | Contoh Pemeriksaan | Sifat Verifikasi |
| --- | --- | --- |
| **Dapat diverifikasi deterministik penuh** | Validitas span (`source[a:b] == quote`), angka hilang/halusinasi, verifikasi `DerivationProof` rasional, konsistensi satuan & konversi, linearitas & skema PSIR, cek Z3 feasibility/unboundedness/singleton/MUS, validitas 3-hash `ConfirmationRecord`. | Menghasilkan `PASSED` atau `FAILED` dengan bukti eksak. |
| **Dapat dideteksi deterministik pada pola terstruktur, *fail-safe* `INCONCLUSIVE` di luar pola** | *Semantic operator grounding* (`maksimal` $\to \le$, negasi, arah `max`/`min`), pengikatan entitas–nilai dalam klausa, deteksi kontradiksi domain eksplisit (*"boleh pecahan"* vs `integer`), deteksi indikasi multi-objektif/nonlinear. | `FAILED` jika pelanggaran meyakinkan; **`INCONCLUSIVE`** jika struktur bahasa di luar cakupan aturan (tidak pernah dipaksa `PASSED`). |
| **Memerlukan konfirmasi manusia (tidak dapat diputuskan mesin semata)** | Apakah kebutuhan bisnis memang sengaja infeasible (`P14`), apakah variabel tanpa pernyataan eksplisit boleh pecahan atau harus bulat (`P16`), apakah suatu angka kontekstual benar-benar `IRRELEVANT` (`P13`), apakah interpretasi *back-translation* + contoh keputusan Z3 cocok dengan niat bisnis nyata. | Disajikan melalui `PSV-09` (*Deterministic Explanation Engine*) dan dikunci oleh `PSV-10`. |

---

## 5. Arsitektur 10 Modul PSVE (`PSV-01..PSV-10`) & PSVE Gate 3-Dimensi

### 5.1 Sepuluh Komponen Verifikasi PSVE

| ID | Komponen | Tanggung Jawab Inti | Luaran Utama |
| --- | --- | --- | --- |
| **`PSV-01`** | Source Integrity Validator | Hash `source_sha256`, validitas `source_id`, verifikasi eksak `char_start:char_end == exact_quote`. | `PASSED` / `FAILED` |
| **`PSV-02`** | Requirement Coverage Validator | Deteksi klausa/aturan/angka sumber yang hilang (`UNMAPPED`) dan data tak terpakai (*dead data*). | `PASSED` / `FAILED` / `INCONCLUSIVE` |
| **`PSV-03`** | Data Grounding Validator | Validasi angka, entitas, disposisi 6-status, serta verifikasi eksak `DerivationProof`. | `PASSED` / `FAILED` / `INCONCLUSIVE` |
| **`PSV-04`** | Semantic Grounding Validator | Operator relasi, arah objektif, negasi, pengikatan entitas–nilai, dan kesesuaian domain eksplisit. | `PASSED` / `FAILED` / `INCONCLUSIVE` |
| **`PSV-05`** | Dimensional Validator | Konsistensi dimensi/satuan antar ekspresi PSIR dan verifikasi faktor konversi satuan. | `PASSED` / `FAILED` / `INCONCLUSIVE` |
| **`PSV-06`** | Mathematical Consistency Validator | Validitas skema PSIR 0.1.0, resolusi pointer/simbol, linearitas LP/IP/MILP, cakupan teori. | `PASSED` / `FAILED` / `INCONCLUSIVE` |
| **`PSV-07`** | Mathematical Diagnostics Engine | Cek Z3 atas PSIR: feasibility, boundedness (terpisah!), singleton, serta ekstraksi + minimisasi MUS. | Atribut diagnostik (tidak otomatis *reject*) |
| **`PSV-08`** | Ambiguity & Assumption Analyzer | Membedakan 5 kategori epistemik, mengangkat pertanyaan klarifikasi (menghindari *false ambiguity* saat batas tersirat logis). | Daftar `open_questions` & `assumptions` |
| **`PSV-09`** | Deterministic Explanation Engine | *Back-translation* deterministik AST PSIR (tanpa LLM) + 2–3 contoh keputusan hasil sintesis Z3 (layak vs ditolak + aturan pelanggar). | Kartu review manusia yang dapat diaudit |
| **`PSV-10`** | Confirmation & Integrity Validator | Validasi 3-hash `ConfirmationRecord`, kelengkapan `confirmed_assumptions`, `resolved_questions`, `acknowledged_diagnostics`, dan deteksi invalidasi pasca-mutasi. | `CONFIRMED` / `PENDING` / `INVALIDATED` |

### 5.2 Desain PSVE Gate 3-Dimensi

PSVE **tidak** menyatukan hasil ke dalam satu status tunggal. Gate memisahkan secara tegas tiga dimensi ortogonal:

1. **`specification_validation`**: `PASSED` | `FAILED` | `INCONCLUSIVE` | `UNSUPPORTED`
2. **`mathematical_diagnostics`**:
   - `feasibility`: `FEASIBLE` | `INFEASIBLE` | `UNKNOWN`
   - `boundedness`: `BOUNDED` | `UNBOUNDED` | `NOT_APPLICABLE` | `UNKNOWN`
   - `cardinality_hint`: `MULTIPLE` | `SINGLETON` | `EMPTY` | `UNKNOWN`
   - `conflict_mus`: daftar ID aturan minimal (hanya bila `INFEASIBLE`)
3. **`user_confirmation`**: `CONFIRMED` | `PENDING` | `INVALIDATED`

**Kebijakan *Fail-Closed* menuju MMVE:**
PSIR hanya boleh diteruskan ke generator MIR dan MMVE apabila:
- `specification_validation == PASSED` (atau `INCONCLUSIVE` yang secara eksplisit telah ditinjau & disetujui item-per-item oleh manusia dalam mode tinjauan manual berjejak audit — **tidak pernah** otomatis), **DAN**
- `user_confirmation == CONFIRMED` dengan 3-hash cocok, seluruh `proposed_assumption` disetujui, seluruh `unresolved_ambiguity` terjawab, dan seluruh diagnostik kritis (`INFEASIBLE` / `UNBOUNDED`) berstatus *acknowledged*.

Dengan pemisahan ini, kasus seperti `P14` (kebutuhan bisnis yang memang kontradiktif) dapat memiliki `specification_validation = PASSED`, `feasibility = INFEASIBLE`, dan `user_confirmation = CONFIRMED` secara konsisten.

---

## 6. Blueprint Adversarial Testing PSVE (`P01–P20`)

Teks sumber dikunci dengan `source_sha256` tetap; *draft* PSIR dimutasi secara independen untuk menguji `PSV-01..PSV-10`:

| ID | Mutasi / Skenario | Modul Target | Ekspektasi PSVE |
| --- | --- | --- | --- |
| `P01` | PSIR sesuai kebutuhan asli | Semua | `PASSED` $\to$ diterima setelah `CONFIRMED` |
| `P02` | Menghilangkan kendala kapasitas mesin | `PSV-02`, `PSV-03` | `FAILED` (omisi) |
| `P03` | Menghilangkan kendala tenaga kerja | `PSV-02`, `PSV-03` | `FAILED` (omisi) |
| `P04` | Mengubah angka `100` menjadi `120` | `PSV-03` | `FAILED` (data tak berdasar / mismatch) |
| `P05` | Mengubah *"maksimal"* ($\le$) menjadi *"minimal"* ($\ge$) | `PSV-04` | `FAILED` (operator terbalik) |
| `P06` | Mengubah `max` menjadi `min` pada objektif | `PSV-04` | `FAILED` (arah objektif terbalik) |
| `P07` | Mengubah domain kontinu (*"boleh pecahan"*) menjadi `integer` | `PSV-04` | `FAILED` (domain bertentangan) |
| `P08` | Menambahkan kendala tanpa sumber | `PSV-01`, `PSV-03` | `FAILED` (halusinasi) |
| `P09` | Memalsukan `source_quote` (tidak ada di teks sumber) | `PSV-01` | `FAILED` (integritas span gagal) |
| `P10` | Menukar profit produk A dan B (`40000` $\leftrightarrow$ `30000`) | `PSV-04` | `FAILED` (pengikatan entitas–nilai salah) |
| `P11` | Salah konversi gram ke kilogram (`500 g -> 5 kg`) | `PSV-03`, `PSV-05` | `FAILED` (bukti derivasi/satuan gagal) |
| `P12` | Konversi satuan yang benar (`500 g -> 1/2 kg`, `DERIVED`) | `PSV-03`, `PSV-05` | `PASSED` (derivasi terverifikasi) |
| `P13` | Mengabaikan angka kontekstual tak relevan (`tahun 1998`, `IRRELEVANT`) | `PSV-02`, `PSV-03` | `PASSED` dengan justifikasi & catatan konfirmasi |
| `P14` | Kebutuhan asli kontradiktif ($x \ge 150 \wedge x \le 100$) | `PSV-07`, `PSV-10` | `PASSED` + `INFEASIBLE` (MUS) + wajib konfirmasi sadar |
| `P15` | Kebutuhan asli tak terbatas (*unbounded*) | `PSV-07`, `PSV-10` | `PASSED` + `UNBOUNDED` + diagnostik konfirmasi |
| `P16` | Domain variabel ambigu (tidak disebut kontinu/integer) | `PSV-08` | `PENDING` + pertanyaan klarifikasi (`AMBIGUOUS`) |
| `P17` | Menambahkan asumsi tanpa persetujuan pengguna | `PSV-08`, `PSV-10` | **Blocked** (`PENDING`, `proposed_assumption`) |
| `P18` | Mengubah PSIR setelah konfirmasi dilakukan | `PSV-10` | **Blocked** (`INVALIDATED`, hash mismatch) |
| `P19` | `source_quote` valid persis, tetapi makna matematis terbalik | `PSV-04` | `FAILED` (semantik gagal meski span valid) |
| `P20` | Kebutuhan di luar teori yang didukung (nonlinear / stokastik) | `PSV-06` | `UNSUPPORTED` (diblokir *fail-closed*) |

*Catatan kejujuran:* ekspektasi `FAILED` berlaku ketika kesalahan dapat dideteksi secara meyakinkan oleh aturan deterministik yang didukung. Di luar jangkauan aturan tersebut, sistem wajib menghasilkan `INCONCLUSIVE` dan meneruskan ke tinjauan manusia melalui `PSV-09`, bukan meloloskan secara paksa.

---

## 7. Roadmap Pengembangan PSVE (8 Fase)

- [x] **PSVE Phase 1 — Specification Correctness Foundation** *(dokumen ini: Anatomy, Traceability, Correctness, 10 modul, Gate 3-dimensi, blueprint `P01–P20`)*.
- [x] **PSVE Phase 2 — Requirement Traceability Metamodel:** [psve_traceability_metamodel.md](psve_traceability_metamodel.md) & [schemas/psve/0.1.0.schema.json](../schemas/psve/0.1.0.schema.json) (`SourceCorpus`, `SourceSpan`, `DispositionRecord`, `DerivationProof`, `EpistemicOrigin`, `ConfirmationRecord`).
- [x] **PSVE Phase 3 — Verification Rule Catalog:** [psve_rule_catalog.md](psve_rule_catalog.md) (algoritma deterministik, batas kemampuan, severity, evidence, dan minimisasi MUS untuk `PSV-01..PSV-10`).
- [x] **PSVE Phase 4 — PSVE Gate Specification:** [psve_gate_specification.md](psve_gate_specification.md) (matriks keputusan 3-dimensi, kebijakan *fail-closed*, serah-terima MMVE, dan matriks `P01–P20`).
- [x] **PSVE Phase 5 — Deterministic Engine Implementation:** [src/mmve/psve/](../src/mmve/psve/__init__.py) (`PSV-01..PSV-10`, minimisasi MUS, *back-translation* deterministik, Gate 3-dimensi, 100% independen dari LLM).
- [x] **PSVE Phase 6 — Adversarial Benchmark (`P01–P20`):** [run_psve_adversarial_test.py](../benchmarks/run_psve_adversarial_test.py), [psve_adversarial_report.md](psve_adversarial_report.md), dan [test_psve.py](../tests/test_psve.py) (`20/20 PASS`, `FAR=0%`, `FRR=0%`, `0` bypass).
- [x] **PSVE Phase 7 — Pipeline Integration:** [handoff.py](../src/mmve/psve/handoff.py), [`extract_psve_verified_draft`](../src/mmve/llm/extractor.py), [`ModelGenerationEngine`](../src/mmve/llm/model_gen_engine.py), Privacy Proxy, LangGraph/MMVE/Solver anti-tamper guard, CLI `mmve psve-verify`, FastAPI `/api/v1/psve/*`, dan [test_psve_pipeline_integration.py](../tests/test_psve_pipeline_integration.py).
- [x] **PSVE Phase 8 — Live LLM Evaluation:** [run_psve_live_llm_eval.py](../benchmarks/run_psve_live_llm_eval.py), [psve_live_llm_eval_report.md](psve_live_llm_eval_report.md), dan [psve_live_llm_eval_results.json](../benchmarks/results/psve_live_llm_eval_results.json) (`6/6 PASS` pada `gemini-3.5-flash-lite`, `PSVE post-repair=100%`, `FAR=0%`, `0` wire leaks).
