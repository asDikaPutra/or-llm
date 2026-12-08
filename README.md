# Operations Research + LLM — Mathematical Model Verification Engine (MMVE)

Repositori riset dan perancangan **Mathematical Model Verification Engine (MMVE)**: fondasi untuk menghasilkan dan memverifikasi model optimasi dari kebutuhan pengguna dengan pendekatan **verification-first, mathematics-first, software-second**.

> Solusi optimal dari model yang salah tetap merupakan keputusan yang salah.

Fokus saat ini adalah riset fondasi matematis, representasi perantara (IR), dan spesifikasi verifikasi — bukan integrasi LLM, pemilihan domain produk tertentu, ataupun kode produksi.

---

## Status Proyek & Cakupan

- **Status saat ini:** **Fase 1–8** telah selesai — mulai dari fondasi metamodel, MIR 0.1.0, PSIR, formalisasi kebenaran, metodologi verifikasi, implementasi library **MMVE (`src/mmve/`)**, **evaluasi benchmark 44 kasus** ([docs/evaluation_report.md](docs/evaluation_report.md)), hingga **integrasi LLM berbasis LangChain & LangGraph** (`src/mmve/llm/`, [docs/llm_integration.md](docs/llm_integration.md)). Tahap berikutnya adalah **Fase 9 — Compiler, Solver & Solution Verification**.
- **Belum tersedia:** Compiler deterministik, solver optimasi pasca-gate (kandidat HiGHS/Pyomo), dan *independent solution verifier* (Fase 9).
- **Teknologi MMVE (disetujui hingga Fase 8):** Python 3.12, `jsonschema` (Draft 2020-12), `pydantic` v2, `z3-solver` (subproses OS terisolasi persisten), `langchain-core`, `langgraph`, dan `pytest`.
- **Cakupan matematika awal (disetujui):**
  - Kelas model: **LP**, **IP** (termasuk biner), dan **MILP** deterministik.
  - Satu fungsi objektif skalar (`min` atau `max`).
  - Himpunan indeks berhingga dan data tetap pada setiap instans.
  - Aritmetika rasional eksak untuk koefisien dan evaluasi acuan; variabel kontinu tetap berdomain $\mathbb{R}$.
- **Di luar cakupan awal:** Model nonlinear, optimasi di bawah ketidakpastian (stokastik/robust), multi-objektif, dan simulasi/teori antrean.

---

## Arsitektur Konseptual & Tiga Representasi

MMVE memisahkan secara tegas antara **apa yang harus dipenuhi masalah**, **formulasi kandidat yang diuji**, dan **bagaimana pengujian dilakukan**:

1. **Problem Specification IR (PSIR)** — Mendefinisikan ruang keputusan bisnis, aturan kelayakan, tujuan, asumsi, pertanyaan terbuka, provenans data, dan observasi turunan secara independen dari formulasi kandidat.
2. **Mathematical Model IR (MIR 0.1.0)** — Merepresentasikan satu instans formulasi kandidat LP/IP/MILP berbasis AST JSON yang mempertahankan struktur aljabar berindeks, tabel simbol, domain, batas, dan dimensi satuan, terpisah dari API solver maupun metadata bukti.
3. **Verification Specification** — Menghubungkan PSIR dan MIR melalui pemetaan keputusan, keterlacakan kebutuhan, oracle independen, daftar kasus uji/preferensi, dan mutasi kandidat.

```mermaid
flowchart TD
  A[User requirements] --> B[Validated Problem Specification / PSIR]
  B --> C[Model generation: manual or LLM]
  B --> D[Independent Verification Specification]
  C --> E[Mathematical Model IR / MIR]
  E --> F[Model Verification Engine / MMVE]
  D --> F
  F --> G{Verification gate}
  G -->|Failed| H[Repair or clarification]
  H --> C
  G -->|Inconclusive| I[Review or additional evidence]
  G -->|Passed within scope| J[Deterministic compiler]
  J --> K[OR solver]
  K --> L[Independent solution verifier]
  B --> L
```

---

## Struktur Repositori

```text
.
├── pyproject.toml                         # Konfigurasi package mmve (core + LangChain/LangGraph + pytest)
├── PROJECT_CONTEXT.md                     # Visi, keputusan, prinsip desain, dan batas jaminan
├── ROADMAP.md                             # Peta jalan riset & pengembangan Fase 1–9
├── src/mmve/                              # Fase 6 & 8: Library MMVE core + mmve.llm (LangChain/LangGraph)
├── tests/                                 # Suite automated tests (51 uji: fixture, mutasi, formal, LLM, benchmark)
├── benchmarks/                            # Fase 7 & 8: Benchmark suite lintas domain, runner, & hasil terukur
│   ├── suite.py                           # 44 kasus (LP, IP biner/umum, MILP, Epigraph, MUT-01..14, kontrol)
│   ├── run_evaluation.py                  # Runner evaluasi MMVE Fase 7
│   ├── run_phase8_llm_eval.py             # Runner evaluasi LLM dengan vs tanpa verifier Fase 8
│   └── results/                           # Artefak hasil terukur (phase7_results.json, phase8_llm_eval.json)
├── docs/
│   ├── mathematical_model_metamodel.md    # Fase 1: Metamodel matematis LP, IP, dan MILP
│   ├── mir_specification.md               # Fase 2: Spesifikasi MIR 0.1.0, AST, satuan, & kode error
│   ├── problem_specification.md           # Fase 3: Kontrak PSIR 0.1.0, oracle, & Verification Spec
│   ├── mathematical_correctness.md        # Fase 4: Proof obligations, proyeksi, & logika SMT-LIB
│   ├── verification_rule_catalog.md       # Fase 5: Katalog aturan 7 modul, report, & kebijakan gate
│   ├── formal_verification_protocol.md    # Fase 5: Protokol SMT-LIB, reduksi saksi, & evaluasi backend
│   ├── test_strategy.md                   # Fase 5: Oracle independen, metamorfik, mutasi, & benchmark
│   ├── api_reference.md                   # Fase 6: Dokumentasi API library mmve
│   ├── evaluation_report.md               # Fase 7: Laporan evaluasi empiris & analisis keterbatasan
│   └── llm_integration.md                 # Fase 8: Arsitektur LangChain/LangGraph & evaluasi LLM
├── schemas/
│   └── mir/
│       └── 0.1.0.schema.json              # JSON Schema Draft 2020-12 untuk MIR 0.1.0
└── fixtures/
    ├── mir/
    │   ├── expectations.json              # Manifest hasil validasi 13 fixture MIR
    │   ├── valid/                         # 4 fixture valid (LP, IP biner, MILP, IP umum + sum kosong)
    │   └── invalid/                       # 9 fixture invalid (1 error skema, 8 error semantik)
    └── problem_spec/
        ├── production.json                # Contoh PSIR: Alokasi produksi (LP)
        ├── shift_assignment.json          # Contoh PSIR: Penugasan sif (IP biner)
        ├── inventory.json                 # Contoh PSIR: Persediaan berbiaya tetap (MILP)
        ├── verification.json              # Contoh Verification Specification (kasus, preferensi, mutasi)
        ├── traceability.md                # Matriks keterlacakan kebutuhan ↔ oracle ↔ MIR
        └── reference_oracles.py           # Oracle referensi eksak berbasis stdlib Python
```

---

## Menjalankan MMVE, Pengujian & Benchmark

### 1. Suite lengkap library `mmve` (Fase 6 & 8)

```bash
pip install -e ".[dev]"
pytest -v
```

Detail API tersedia di [docs/api_reference.md](docs/api_reference.md) dan panduan penyambungan provider LangChain di [docs/llm_integration.md](docs/llm_integration.md).

### 2. Reproduksi Benchmark Evaluasi (Fase 7 & 8)

```bash
python3 benchmarks/run_evaluation.py --output benchmarks/results/phase7_results.json
python3 benchmarks/run_phase8_llm_eval.py --output benchmarks/results/phase8_llm_eval.json
```

Hasil ringkas Fase 7 pada 44 kasus (lihat [docs/evaluation_report.md](docs/evaluation_report.md)): `FAR = 0,0%`, `FRR = 0,0%`, `MDR Full MMVE = 100,0%` vs `MDR Behavioral+Static = 90,9%`, `Inconclusive (didukung) = 0,0%`, `Inconclusive (kontrol) = 100,0%`, `Proof Coverage = 100,0% (168/168)`, median runtime `45,3 ms` (`p95 = 95,4 ms`).

Hasil ringkas Fase 8 pada 15 skenario LangGraph (lihat [docs/llm_integration.md](docs/llm_integration.md)): **0% *false acceptance*** dengan MMVE Gate (vs 11 *false acceptances* tanpa verifier), **8/8** formulasi cacat *recoverable* berhasil diperbaiki dan diverifikasi ulang.

### 3. Pemeriksaan mandiri oracle fixture (Fase 3, tanpa dependensi eksternal)

```bash
python3 fixtures/problem_spec/reference_oracles.py
```

Skrip ini memverifikasi evaluasi eksak (`fractions.Fraction`) terhadap **21 keputusan**, **4 perbandingan preferensi** (termasuk seri), dan **1 kasus klarifikasi terbuka**.

---

## Peta Jalan (Roadmap)

Detail acceptance gate tiap fase tersedia di [ROADMAP.md](ROADMAP.md).

- [x] **Fase 1 — Mathematical Model Anatomy:** Metamodel inti matematika, konteks semantik, metadata verifikasi, dan uji konseptual lintas domain ([docs/mathematical_model_metamodel.md](docs/mathematical_model_metamodel.md)).
- [x] **Fase 2 — Mathematical Intermediate Representation:** Grammar AST, tabel simbol, tipe, domain, satuan, linearitas, skema JSON, dan 13 fixture valid/invalid ([docs/mir_specification.md](docs/mir_specification.md), [schemas/mir/0.1.0.schema.json](schemas/mir/0.1.0.schema.json)).
- [x] **Fase 3 — Formal Problem Specification:** PSIR 0.1.0, alur klarifikasi & konfirmasi, pemetaan keputusan, matriks keterlacakan, Verification Specification, dan oracle independen ([docs/problem_specification.md](docs/problem_specification.md)).
- [x] **Fase 4 — Mathematical Model Correctness:** Formalisasi *soundness*, *completeness*, *objective correctness*, proyeksi variabel bantu, cakupan parameter, semantik numerik, pemisahan sifat optimasi, dan teori logika SMT-LIB ([docs/mathematical_correctness.md](docs/mathematical_correctness.md)).
- [x] **Fase 5 — Verification Methodology:** Katalog aturan 7 modul, protokol verifikasi formal & evaluasi backend (Z3/cvc5/SMT-LIB), strategi pengujian & mutasi, serta kebijakan gate ([docs/verification_rule_catalog.md](docs/verification_rule_catalog.md), [docs/formal_verification_protocol.md](docs/formal_verification_protocol.md), [docs/test_strategy.md](docs/test_strategy.md)).
- [x] **Fase 6 — MMVE Implementation:** Library `mmve`, automated tests, serta [dokumentasi API](docs/api_reference.md).
- [x] **Fase 7 — Engine Evaluation:** Benchmark lintas domain 44 kasus (14 operator mutasi + 6 kontrol ekuivalen + 5 kontrol `INCONCLUSIVE`) dan [laporan evaluasi reproducible](docs/evaluation_report.md).
- [x] **Fase 8 — LLM Integration:** Ekstraksi kebutuhan & konfirmasi PSIR, generator MIR terstruktur berbasis LangChain, *bounded repair loop* & human review berbasis LangGraph, serta evaluasi dengan vs tanpa verifier ([docs/llm_integration.md](docs/llm_integration.md)).
- [ ] **Fase 9 — Compiler, Solver & Solution Verification:** Compiler deterministik, integrasi solver, dan pemeriksaan solusi independen.

---

## Prinsip Desain & Batas Jaminan

- **Independen:** LLM-independent, solver-independent pada level IR, dan domain-independent dalam cakupan matematika yang didukung.
- **Deterministik & berbasis bukti:** Generator tidak boleh menjadi satu-satunya penilai kebenaran model. Kode arbitrer dari LLM tidak dieksekusi; semua formulasi harus melewati IR yang dibatasi dan tervalidasi.
- **Fail-safe:** Status `PASSED`, `FAILED`, `INCONCLUSIVE`, dan `NOT_APPLICABLE` dibedakan secara tegas. Status `UNKNOWN` atau *timeout* tidak pernah diubah menjadi `PASSED`, dan *confidence score* LLM bukan bukti kebenaran.
- **Batas klaim:**
  - Lolos skema, lolos pengujian contoh, keterlacakan kebutuhan, atau solusi optimal solver **bukan** bukti kebenaran semantik formulasi.
  - Verifikasi formal hanya membuktikan kesesuaian terhadap spesifikasi formal pada cakupan dan asumsi yang dinyatakan, bukan keseluruhan maksud pengguna di dunia nyata.

---

## Urutan Baca yang Disarankan

Untuk memahami konteks dan melanjutkan ke compiler & solver (Fase 9), baca dokumen secara berurutan:

1. [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)
2. [ROADMAP.md](ROADMAP.md)
3. [docs/mathematical_model_metamodel.md](docs/mathematical_model_metamodel.md)
4. [docs/mir_specification.md](docs/mir_specification.md)
5. [docs/problem_specification.md](docs/problem_specification.md)
6. [docs/mathematical_correctness.md](docs/mathematical_correctness.md)
7. [docs/verification_rule_catalog.md](docs/verification_rule_catalog.md), [docs/formal_verification_protocol.md](docs/formal_verification_protocol.md), dan [docs/test_strategy.md](docs/test_strategy.md)
8. [docs/api_reference.md](docs/api_reference.md), [docs/evaluation_report.md](docs/evaluation_report.md), dan [docs/llm_integration.md](docs/llm_integration.md)
