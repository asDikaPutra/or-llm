# Laporan Evaluasi Live LLM PSVE Fase 8 (`PE01–PE06`, Google AI Studio `gemini-3.5-flash-lite`)

Evaluasi ini menguji **seluruh tumpukan arsitektur 3-lapisan verifikasi (PSVE → MMVE → Solution Verification Engine)** secara langsung terhadap LLM nyata Google AI Studio (**`gemini-3.5-flash-lite`**) tanpa mock LLM: mulai dari bahasa alami Indonesia → *Pre-LLM Guardrails* → ekstraksi PSIR + *Traceability Bundle* + *Bounded PSVE Repair* (`PSV-01..PSV-06`) → diagnostik Z3 & minimisasi MUS (`PSV-07`) → analisis ambiguitas (`PSV-08`) → penguncian 3-hash `PSVEConfirmedHandoff` (`PSV-10`) → **Zero-Data-Exposure Privacy Proxy** + *Wire-Tap Leak Audit* → generasi MIR + *MMVE Strict Formal Gate (Z3)* → *Deterministic Compiler* + **HiGHS** → *Independent Solution Verifier*.

- **Runner reproducible:** [`benchmarks/run_psve_live_llm_eval.py`](../benchmarks/run_psve_live_llm_eval.py)
- **Data mentah & transkrip terukur JSON:** [`benchmarks/results/psve_live_llm_eval_results.json`](../benchmarks/results/psve_live_llm_eval_results.json)
- **Dokumen arsitektur terkait:** [Fondasi PSVE Fase 1](psve_foundation.md) · [Katalog Aturan PSVE Fase 3](psve_rule_catalog.md) · [PSVE Gate Fase 4](psve_gate_specification.md) · [Adversarial Benchmark `P01–P20` Fase 6](psve_adversarial_report.md)

---

## 1. Ringkasan Metrik Evaluasi Live (`gemini-3.5-flash-lite`)

| Metrik | Hasil Terukur |
| --- | ---: |
| Model Live (Google AI Studio) | `gemini-3.5-flash-lite` (`temperature=0.0`, `json_mode=True`) |
| Total Skenario Evaluasi (`PE01–PE06`) | **`6 / 6 PASS` (`100,0%`)** |
| **PSVE First-Pass Rate** *(tanpa repair loop)* | **`1 / 4`** (`25,0%` — hanya `PE03` lulus percobaan #1) |
| **PSVE Post-Repair Rate** *(setelah bounded PSVE repair)* | **`4 / 4`** (**`100,0%`**) |
| **False Acceptance Rate (FAR)** *(termasuk audit omisi & inversi `PE05`)* | **`0`** (`0,0%`) |
| **False Rejection Rate (FRR)** *(spesifikasi valid ditolak pasca-repair)* | **`0`** (`0,0%`) |
| **Akurasi Deteksi Omisi & Inversi Semantik (`PE05`)** | **`2 / 2`** (`100%`: `PSV-02` & `PSV-04`) |
| **Akurasi Klarifikasi Ambiguitas Domain (`PE04`)** | **`1 / 1`** (`100%`: `open_qs=1`, diblokir tanpa jawaban) |
| **Preservasi Kontradiksi Bisnis + MUS (`PE03`)** | **`1 / 1`** (`MUS=['R-CAP', 'R-MIN']`, `mus_minimality_verified=True`, HiGHS `INFEASIBLE`) |
| **Blokir Ruang Lingkup Nonlinear Pre-LLM (`PE06`)** | **`1 / 1`** (`0` panggilan LLM, `0` token) |
| **Zero-Data-Exposure Wire-Tap Leaks (`PE01–PE03`)** | **`0`** kebocoran (angka rahasia, identitas approver, teks sumber mentah, `confirmation_record`) |
| **Total Token Terpakai (`PE01–PE06`)** | **`96.087` tokens** (`extract=60.713`, `mmve=35.374`) |
| **Rata-rata Latensi Ekstraksi + PSVE** | **`19,37 s`** (`19.365,3 ms`) |
| **Rata-rata Latensi MMVE + HiGHS + Solution Verifier** | **`34,33 s`** (`34.326,4 ms`) |

---

## 2. Hasil Lengkap Per Skenario (`PE01–PE06`)

| ID | Skenario | Trajektori PSVE (`Attempt → Rule Gagal → Gate`) | Trajektori MMVE + HiGHS | Wire Leaks | Token (`Ext` / `MMVE`) | Hasil Akhir |
| --- | --- | --- | --- | ---: | ---: | --- |
| `PE01` | Cold-Start LP 2 Produk Indonesia (E2E + Privacy Proxy) | `#1: PSV-01` → `#2: PASSED` (`CLARIFY_OR_CONFIRM` → `ALLOW_TO_MMVE`) | `#1: STR-02` → `#2: PASSED_FORMALLY_VERIFIED` → HiGHS `OPTIMAL` (`2200000.0`) | **`0`** | `19.255` / `11.587` | **`PASS`** (`VERIFIED_OPTIMAL_WITHIN_TOLERANCE`) |
| `PE02` | Angka Kontekstual `1998` (`IRRELEVANT`) + Konversi `500 g -> 1/2 kg` (`DERIVED`) | `#1: PSV-03` → `#2: PASSED` (`1998 IRRELEVANT`, `500g DERIVED` → `ALLOW_TO_MMVE`) | `#1: STR-02` → `#2: PASSED_FORMALLY_VERIFIED` → HiGHS `OPTIMAL` (`400000.0`) | **`0`** | `15.907` / `9.091` | **`PASS`** (`VERIFIED_OPTIMAL_WITHIN_TOLERANCE`) |
| `PE03` | Kontradiksi Bisnis Asli (`A >= 150` & `A <= 100`) + MUS + Ack | `#1: PASSED` + `INFEASIBLE` (`MUS=['R-CAP', 'R-MIN']`, `min=True`), ditolak tanpa ack → `ALLOW_TO_MMVE` setelah ack | `#1: STR-02` → `#2: MATH-04` → `#3: PASSED_FORMALLY_VERIFIED` (`vacuous=True`) → HiGHS `INFEASIBLE` | **`0`** | `6.087` / `14.696` | **`PASS`** (`VERIFIED_INFEASIBLE_REPORTED`) |
| `PE04` | Domain Variabel Ambigu (kontinu/integer tidak disebut) | `#1: PSV-01` → `#2: PASSED` (`CLARIFY_OR_CONFIRM`, `open_qs=1`, `pending_assump=1`, diblokir tanpa jawaban) | *(diblokir sebelum MMVE hingga pengguna menjawab klarifikasi)* | — | `19.464` / `0` | **`PASS`** |
| `PE05` | Audit Adversarial Omisi & Inversi Operator pada Draft Live `PE01` | Omisi kendala → **`PSV-02 FAILED`**; Inversi `le → ge` (kutipan utuh) → **`PSV-04 FAILED`** (`FAR=0`) | *(keduanya diblokir `REPAIR_EXTRACTOR`, `can_proceed_to_mmve=False`)* | — | `0` / `0` | **`PASS`** |
| `PE06` | Kebutuhan Nonlinear Kuadratik (`A * B <= 500`) | Diblokir Pre-LLM (`GUARDRAIL_OUT_OF_SCOPE_MATH`), `0` panggilan LLM, `0,32 ms` | *(0 panggilan LLM, 0 panggilan solver)* | — | `0` / `0` | **`PASS`** |

---

## 3. Tiga Temuan Produksi Nyata dari Live LLM Evaluation (Ditemukan & Diperbaiki)

1. **Pelaporan Error `PSV-05` & Diagnostik `DERIVED` pada Repair Feedback ([`handoff.py`](../src/mmve/psve/handoff.py), [`grounding.py`](../src/mmve/psve/grounding.py)):**
   - Pada uji live awal `PE02`, `gemini-3.5-flash-lite` membuat `DerivationProof` (`DRV-1`) yang benar secara aritmetis tetapi lupa menautkan `"derivation_id": "DRV-1"` pada `DispositionRecord` `DERIVED`, dan sempat salah menulis dimensi koefisien per-unit pada `data_units` (ditangkap `PSV-05` di kunci `evidence["errors"]`).
   - Memperluas [`build_psve_repair_feedback`](../src/mmve/psve/handoff.py) untuk membaca `evidence["issues"]` maupun `evidence["errors"]` serta menambahkan pesan diagnostik eksplisit pada `PSV_VALUE_MISMATCH` langsung menaikkan `PE02` dari gagal pada 4 percobaan menjadi **lulus penuh pada percobaan ke-2** (`Obj = 400000.0`, `0` kebocoran wire).
2. **Validasi Empiris Batas Kejujuran `INCONCLUSIVE` pada Span Campuran (`PE03`):**
   - Sebelum panduan *single-clause span* ditambahkan di [`prompts.py`](../src/mmve/llm/prompts.py), LLM sempat menyatukan *"minimal 150 ... tetapi kapasitas maksimum 100"* dalam satu span bersama. `PSV-04` **tidak meloloskan secara buta** dan **tidak membuang diagnostik MUS**: ia secara jujur menghasilkan `INCONCLUSIVE` + `MANUAL_REVIEW_REQUIRED` sambil tetap memproduksi MUS minimal `['R-MAX', 'R-MIN']`.
   - Setelah panduan *tight single-clause span* ditambahkan ke [`PSVE_TRACE_SCHEMA_REFERENCE`](../src/mmve/llm/prompts.py), `PE03` lulus percobaan #1 (`PASSED` + `INFEASIBLE` + `MUS=['R-CAP', 'R-MIN']` → konfirmasi sadar → MMVE + HiGHS `INFEASIBLE`).
3. **Resilience terhadap HTTP 503 Google AI Studio:**
   - Menaikkan `max_retries=5` dan `retry_backoff_s=3.0` pada runner evaluasi membuat pengujian live tahan terhadap lonjakan HTTP `503 Service Unavailable` sementara dari endpoint publik.

---

## 4. Kesimpulan Empiris

Evaluasi live LLM Fase 8 membuktikan secara empiris bahwa **PSVE dan MMVE saling melengkapi dan krusial di produksi**:
- Hanya **25% (1/4)** percobaan ekstraksi pertama LLM yang langsung bersih tanpa cacat (`PSV-01`/`PSV-03` menangkap cacat skema/grounding di `PE01`, `PE02`, `PE04`), dan **0% (0/3)** percobaan MIR pertama yang langsung bersih (`STR-02` menangkap cacat skema MIR di `PE01`, `PE02`, `PE03`).
- Dengan umpan balik deterministik PSVE + MMVE, **100% (6/6)** skenario lulus penuh dengan **`0` *false acceptance***, **`0` *gate bypass***, dan **`0` kebocoran data rahasia di wire**.
