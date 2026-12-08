# Operations Research + LLM — Mathematical Model Verification Engine (MMVE)

Repositori riset dan perancangan **Mathematical Model Verification Engine (MMVE)**: fondasi untuk menghasilkan dan memverifikasi model optimasi dari kebutuhan pengguna dengan pendekatan **verification-first, mathematics-first, software-second**.

> Solusi optimal dari model yang salah tetap merupakan keputusan yang salah.

Fokus saat ini adalah riset fondasi matematis, representasi perantara (IR), dan spesifikasi verifikasi — bukan integrasi LLM, pemilihan domain produk tertentu, ataupun kode produksi.

---

## Status Proyek & Cakupan

- **Status saat ini:** **Fase 1–10** telah selesai — mulai dari fondasi metamodel, MIR 0.1.0, PSIR, formalisasi kebenaran, metodologi verifikasi, library **MMVE (`src/mmve/`)**, benchmark 44 kasus ([docs/evaluation_report.md](docs/evaluation_report.md)), integrasi LLM LangChain & LangGraph ([docs/llm_integration.md](docs/llm_integration.md)), compiler deterministik & HiGHS ([docs/compiler_and_solver.md](docs/compiler_and_solver.md)), hingga **Declarative PSIR Rule Engine, `ModelGenerationEngine`, dan CLI `mmve`** ([docs/model_generation_engine.md](docs/model_generation_engine.md)).
- **Teknologi MMVE (disetujui hingga Fase 10):** Python 3.12, `jsonschema` (Draft 2020-12), `pydantic` v2, `z3-solver` (subproses OS terisolasi persisten), `langchain-core`, `langgraph`, `highspy` (HiGHS langsung), dan `pytest`.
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
├── pyproject.toml                         # Konfigurasi package mmve (core + LangChain/LangGraph + highspy)
├── PROJECT_CONTEXT.md                     # Visi, keputusan, prinsip desain, dan batas jaminan
├── ROADMAP.md                             # Peta jalan riset & pengembangan Fase 1–9
├── src/mmve/                              # MMVE core, mmve.psve (PSVE), mmve.llm, mmve.solver (HiGHS), mmve.api (FastAPI), CLI
├── frontend/                              # Web UI Workbench (Vite + React + TypeScript + Material Design 3 Light: 4-Step Guided Flow, PSVE Studio, Privacy Proxy, Governance SSE)
├── tests/                                 # Suite automated tests (127 uji: fixture, mutasi, formal, adversarial, equivalence, affine, diverse LP/IP/MILP, infeasible/unbounded, numerical precision, timeout/unsupported, scalability, PSVE P01–P20 & Phase 7 pipeline integration, LLM, guardrails, privacy, solver, CLI, API, security/DB)
├── benchmarks/                            # Fase 7–9, Adversarial, Tahap 3–8, Tahap 12 Scalability, Live LLM Stress Test & PSVE P01–P20
│   ├── suite.py                           # 44 kasus (LP, IP biner/umum, MILP, Epigraph, MUT-01..14, kontrol)
│   ├── run_evaluation.py                  # Runner evaluasi MMVE Fase 7
│   ├── run_phase8_llm_eval.py             # Runner evaluasi LLM dengan vs tanpa verifier Fase 8
│   ├── run_phase9_solver_eval.py          # Runner differential testing & E2E solver Fase 9
│   ├── run_adversarial_verification_test.py # Runner pengujian adversarial 20 mutasi (M01–M20)
│   ├── run_advanced_equivalence_test.py   # Runner Tahap 3: Advanced Equivalence & Auxiliary Projection (E01–E18)
│   ├── run_affine_mapping_test.py         # Runner Tahap 4: Affine Decision Mapping & Change-of-Variables (A01–A12)
│   ├── run_diverse_benchmarks.py          # Runner Tahap 5: Diverse LP, IP, & MILP Benchmarks (D01–D08, 16 kasus)
│   ├── run_infeasible_unbounded_test.py   # Runner Tahap 6: Infeasible, Vacuous, Singleton & Unbounded (IU01–IU16)
│   ├── run_numerical_precision_test.py    # Runner Tahap 7: Numerical Precision, Conditioning & Tolerance (N01–N14)
│   ├── run_timeout_unsupported_test.py    # Runner Tahap 8: SMT Timeout, Resource Limits & Unsupported Theory (T01–T15)
│   ├── run_scalability_benchmark.py       # Runner Tahap 12: Scalability & Latency Profiling (S01–S12, hingga 100v LP / 50-bin IP / 24-per MILP)
│   ├── run_live_llm_stress_test.py        # Runner Live End-to-End LLM Stress Test (L01–L06, Google AI Studio Gemini + Privacy Wire-Tap)
│   ├── run_psve_adversarial_test.py       # Runner PSVE Fase 6: Adversarial Specification Verification (P01–P20)
│   ├── run_psve_live_llm_eval.py          # Runner PSVE Fase 8: Live End-to-End LLM Evaluation (PE01–PE06, PSVE + Privacy + MMVE + HiGHS)
│   └── results/                           # Artefak terukur (phase7..9, adversarial, advanced_equivalence, affine, diverse, infeasible_unbounded, numerical_precision, timeout_unsupported, scalability, live_llm_stress, psve_adversarial, psve_live_llm_eval)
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
│   ├── llm_integration.md                 # Fase 8: Arsitektur LangChain/LangGraph & evaluasi LLM
│   ├── compiler_and_solver.md             # Fase 9: Compiler deterministik, HiGHS, & solution verifier
│   ├── model_generation_engine.md         # Fase 10: Declarative PSIR Rule DSL & ModelGenerationEngine
│   ├── api_service.md                     # Layanan FastAPI HTTP/SSE & job asinkron (/api/v1)
│   ├── adversarial_verification_report.md # Laporan pengujian adversarial 20 mutasi (M01–M20)
│   ├── advanced_equivalence_report.md     # Laporan Tahap 3: Advanced Mathematical Equivalence (E01–E18)
│   ├── affine_mapping_report.md           # Laporan Tahap 4: Affine Decision Mapping & Change-of-Variables (A01–A12)
│   ├── diverse_benchmarks_report.md       # Laporan Tahap 5: Diverse LP, IP, & MILP Benchmarks (D01–D08)
│   ├── infeasible_unbounded_report.md     # Laporan Tahap 6: Infeasible, Vacuous, Singleton & Unbounded (IU01–IU16)
│   ├── numerical_precision_report.md      # Laporan Tahap 7: Numerical Precision, Conditioning & Tolerance (N01–N14)
│   ├── timeout_unsupported_report.md      # Laporan Tahap 8: SMT Timeout, Resource Limits & Unsupported Theory (T01–T15)
│   ├── scalability_report.md              # Laporan Tahap 12: Scalability & Latency Profiling (S01–S12)
│   ├── live_llm_stress_report.md          # Laporan End-to-End Live LLM Stress Test (L01–L06, Google AI Studio)
│   ├── psve_foundation.md                 # PSVE Fase 1: Anatomy, Traceability, Correctness, 10 Modul & Gate 3-Dimensi
│   ├── psve_traceability_metamodel.md     # PSVE Fase 2: Requirement Traceability Metamodel (0.1.0)
│   ├── psve_rule_catalog.md               # PSVE Fase 3: Verification Rule Catalog (PSV-01..PSV-10 & MUS)
│   ├── psve_gate_specification.md         # PSVE Fase 4: PSVE Gate 3-Dimensi & Matriks P01–P20
│   ├── psve_adversarial_report.md         # PSVE Fase 5–6: Evaluasi Adversarial Benchmark (P01–P20)
│   └── psve_live_llm_eval_report.md       # PSVE Fase 8: Laporan Evaluasi Live LLM End-to-End (PE01–PE06)
├── schemas/
│   ├── mir/
│   │   └── 0.1.0.schema.json              # JSON Schema Draft 2020-12 untuk MIR 0.1.0
│   └── psve/
│       └── 0.1.0.schema.json              # JSON Schema Draft 2020-12 untuk PSVE Traceability Bundle 0.1.0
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

## Menjalankan MMVE, Demo CLI, FastAPI Service, Pengujian & Benchmark

### 1. Demo CLI & FastAPI Server

```bash
pip install -e ".[dev,api]"

# Demo end-to-end offline (tanpa API key): LLM fault -> MMVE repair -> HiGHS -> Solution Verifier
mmve demo
mmve demo --scenario knapsack    # Domain baru 0-1 Knapsack (Declarative PSIR, zero custom oracle!)

# Verifikasi atau solve profil bawaan / file sendiri
mmve verify --profile production_fixed
mmve solve --profile inventory_fixed

# Jalankan FastAPI HTTP/SSE server (Swagger UI di /docs, lihat docs/api_service.md)
mmve serve --host 0.0.0.0 --port 8000

# Jalankan dengan provider LLM sungguhan (opsional: pip install 'mmve[gemini]' / 'mmve[openai]')
mmve llm-solve --profile production_fixed --provider gemini
```

### 2. Suite Lengkap Automated Tests (`pytest`)

```bash
pytest -v
```

Detail API library tersedia di [docs/api_reference.md](docs/api_reference.md), layanan HTTP/SSE FastAPI di [docs/api_service.md](docs/api_service.md), integrasi LangChain/LangGraph di [docs/llm_integration.md](docs/llm_integration.md), compiler/solver HiGHS di [docs/compiler_and_solver.md](docs/compiler_and_solver.md), dan Declarative PSIR + Model Generation Engine di [docs/model_generation_engine.md](docs/model_generation_engine.md).

### 3. Reproduksi Benchmark Evaluasi (Fase 7–9)

```bash
python3 benchmarks/run_evaluation.py --output benchmarks/results/phase7_results.json
python3 benchmarks/run_phase8_llm_eval.py --output benchmarks/results/phase8_llm_eval.json
python3 benchmarks/run_phase9_solver_eval.py
```

Hasil ringkas Fase 7 pada 44 kasus (lihat [docs/evaluation_report.md](docs/evaluation_report.md)): `FAR = 0,0%`, `FRR = 0,0%`, `MDR Full MMVE = 100,0%` vs `MDR Behavioral+Static = 90,9%`, `Inconclusive (didukung) = 0,0%`, `Inconclusive (kontrol) = 100,0%`, `Proof Coverage = 100,0% (168/168)`, median runtime `45,3 ms` (`p95 = 95,4 ms`).

Hasil ringkas Fase 8 pada 15 skenario LangGraph (lihat [docs/llm_integration.md](docs/llm_integration.md)): **0% *false acceptance*** dengan MMVE Gate (vs 11 *false acceptances* tanpa verifier), **8/8** formulasi cacat *recoverable* berhasil diperbaiki dan diverifikasi ulang.

Hasil ringkas Fase 9 pada 12 model lintas domain (lihat [docs/compiler_and_solver.md](docs/compiler_and_solver.md)): **12/12** kompilasi deterministik, **575/575** *assignment* ekuivalen MIR vs Compiled (`0` mismatch), **12/12** paritas HiGHS `presolve` on/off, **12/12** kesesuaian lintas-cek HiGHS vs Z3 `Optimize()` eksak, **11/11** pipeline end-to-end lolos verifikasi solusi independen, **2/2** kontrol gate diblokir, dan **7/7** audit *fault-injection* terdeteksi.

### 4. Pemeriksaan mandiri oracle fixture (Fase 3, tanpa dependensi eksternal)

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
- [x] **Fase 9 — Compiler, Solver & Solution Verification:** Compiler deterministik, adapter HiGHS (`highspy`), pemeriksaan solusi independen, *differential testing*, dan pipeline end-to-end ([docs/compiler_and_solver.md](docs/compiler_and_solver.md)).
- [x] **Fase 10 — Declarative PSIR Rule Engine & Model Generation Engine:** Declarative PSIR DSL (`contract="declarative"`), pustaka pola MIR 0.1.0, `ModelGenerationEngine` (*clarification* + *multi-candidate verified generation*), dan CLI `mmve` ([docs/model_generation_engine.md](docs/model_generation_engine.md)).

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

Untuk memahami keseluruhan arsitektur MMVE dari fondasi hingga eksekusi solver dan model generation engine, baca dokumen secara berurutan:

1. [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)
2. [ROADMAP.md](ROADMAP.md)
3. [docs/mathematical_model_metamodel.md](docs/mathematical_model_metamodel.md)
4. [docs/mir_specification.md](docs/mir_specification.md)
5. [docs/problem_specification.md](docs/problem_specification.md)
6. [docs/mathematical_correctness.md](docs/mathematical_correctness.md)
7. [docs/verification_rule_catalog.md](docs/verification_rule_catalog.md), [docs/formal_verification_protocol.md](docs/formal_verification_protocol.md), dan [docs/test_strategy.md](docs/test_strategy.md)
8. [docs/api_reference.md](docs/api_reference.md), [docs/evaluation_report.md](docs/evaluation_report.md), [docs/llm_integration.md](docs/llm_integration.md), [docs/compiler_and_solver.md](docs/compiler_and_solver.md), dan [docs/model_generation_engine.md](docs/model_generation_engine.md)
