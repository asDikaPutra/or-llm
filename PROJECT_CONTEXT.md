# Project Context — Operations Research + LLM

## 1. Visi dan tujuan
Membangun sistem yang mampu menghasilkan model optimasi dari kebutuhan pengguna dengan bantuan LLM, tetapi menempatkan kebenaran formulasi sebagai prioritas utama. Solusi optimal dari model yang salah tetap merupakan keputusan yang salah.

Fokus saat ini adalah penelitian dan pengembangan Mathematical Model Verification Engine (MMVE), bukan integrasi LLM atau aplikasi bisnis tertentu. Domain seperti scheduling, routing, inventory, dan allocation belum dipilih.

## 2. Status keputusan
- Arah yang disepakati: verification-first, mathematics-first, software-second.
- Usulan desain: MIR berbasis AST, spesifikasi masalah independen, compiler deterministik, verifier terpisah dari generator.
- Cakupan awal yang disetujui: LP, IP, dan MILP deterministik dengan satu fungsi objektif skalar, himpunan indeks berhingga, dan data tetap pada setiap instans.
- Hasil riset Fase 1 tersedia di [Metamodel matematis LP, IP, dan MILP](docs/mathematical_model_metamodel.md).
- Rancangan Fase 2 tersedia di [Spesifikasi MIR 0.1.0](docs/mir_specification.md), dengan skema JSON dan fixture valid serta invalid.
- Rancangan Fase 3 tersedia di [Spesifikasi masalah dan acuan verifikasi](docs/problem_specification.md), dengan tiga spesifikasi contoh, oracle, dan matriks keterlacakan.
- Rancangan Fase 4 tersedia di [Formalisasi kebenaran model matematis](docs/mathematical_correctness.md), meliputi proof obligations, proyeksi variabel bantu, cakupan parameter, semantik numerik, pemisahan sifat optimasi, dan teori logika SMT-LIB.
- Rancangan Fase 5 tersedia di [Katalog aturan verifikasi](docs/verification_rule_catalog.md), [Protokol verifikasi formal](docs/formal_verification_protocol.md), dan [Strategi pengujian dan mutasi](docs/test_strategy.md).
- Implementasi Fase 6 tersedia pada package [mmve](src/mmve/__init__.py) dengan dokumentasi API di [docs/api_reference.md](docs/api_reference.md) dan automated tests di `tests/`.
- Evaluasi Fase 7 tersedia pada [benchmark suite](benchmarks/suite.py), [artefak hasil](benchmarks/results/phase7_results.json), dan [laporan evaluasi](docs/evaluation_report.md) (44 kasus lintas LP/IP/MILP/Epigraph; `FAR=0%`, `FRR=0%`, `MDR=100%` vs `90,9%` behavioral-only, `Proof Coverage=100%`, median runtime `45,3 ms` dalam cakupan instans tetap yang diuji).
- Integrasi LLM Fase 8 tersedia pada package [mmve.llm](src/mmve/llm/__init__.py) berbasis **LangChain** (`langchain-core`) dan **LangGraph** (`langgraph`) dengan dokumentasi di [docs/llm_integration.md](docs/llm_integration.md) serta evaluasi reproducible di [benchmarks/results/phase8_llm_eval.json](benchmarks/results/phase8_llm_eval.json).
- Compiler deterministik, adapter solver **HiGHS (`highspy`)**, dan *independent solution verifier* Fase 9 tersedia pada package [mmve.solver](src/mmve/solver/__init__.py) dengan dokumentasi di [docs/compiler_and_solver.md](docs/compiler_and_solver.md) serta hasil *differential testing* dan end-to-end di [benchmarks/results/phase9_solver_eval.json](benchmarks/results/phase9_solver_eval.json) (`12/12` deterministik, `575/575` *assignment* ekuivalen, `12/12` paritas `presolve` & Z3 eksak, `11/11` end-to-end, `7/7` audit *fault-injection*, `2/2` *gate-blocked*).
- Declarative PSIR Rule Engine (`contract="declarative"`), pustaka pola MIR 0.1.0, `ModelGenerationEngine` (klarifikasi + *multi-candidate verified generation*), serta CLI `mmve` Fase 10 tersedia pada [declarative.py](src/mmve/psir/declarative.py), [model_gen_engine.py](src/mmve/llm/model_gen_engine.py), [cli.py](src/mmve/cli.py), dan [docs/model_generation_engine.md](docs/model_generation_engine.md).
- Teknologi yang disetujui hingga Fase 10: Python 3.12, `jsonschema` (Draft 2020-12), `pydantic` v2, `z3-solver` (subproses terisolasi persisten), `langchain-core`, `langgraph`, `highspy` (HiGHS langsung), dan `pytest`.
- Lapisan layanan HTTP/SSE opsional berbasis **FastAPI (`mmve[api]`)** tersedia pada [mmve.api](src/mmve/api/__init__.py) ([docs/api_service.md](docs/api_service.md)) untuk frontend, integrasi sistem bisnis (`Idempotency-Key`, webhook, lock `psir_sha256`), dan eksekusi asinkron (`/api/v1/jobs/*` + SSE) sambil menjaga inti MMVE tetap terpisah dari framework web.
- Pemilihan domain produk bisnis tetap terpisah dari inti MMVE.

## 3. Tiga pertanyaan fundamental
### A. Mathematical Model Anatomy
Untuk optimasi, bentuk umum adalah min/max f(x; θ), dengan g_i(x; θ) ≤ 0, h_j(x; θ) = 0, dan x ∈ D.

Mathematical core: sets, indices, parameters, decision variables, domains, bounds, expressions, objective, constraints. Semantic context: definisi entitas, satuan, scope, requirement, asumsi, sumber data. Verification metadata: referensi requirement, properti, test specification, dan bukti verifikasi. Metadata bukti disimpan terpisah dari model yang diuji.

Bentuk ini bukan representasi universal seluruh riset operasi (misalnya simulasi atau teori antrean).

### B. Mathematical Model Representation
Gunakan tiga representasi dengan tanggung jawab berbeda:

1. Problem Specification IR: aturan dan tujuan yang seharusnya dipenuhi, beserta asumsi, domain, data dan definisi keputusan.
2. Mathematical Model IR (MIR): formulasi kandidat yang akan diuji; AST untuk ekspresi, symbol table, indeks, tipe, domain, satuan, objective sense dan constraint.
3. Verification Specification: proof obligations, properti, test oracle, cakupan dan kebijakan verifikasi.

Rancangan MIR 0.1.0 memakai JSON untuk serialisasi AST. Kontraknya mendefinisikan pengikatan indeks, operator, tipe numerik, dan semantik evaluasi. Spesifikasi referensi dan oracle dirumuskan secara independen dari kandidat model.

### C. Mathematical Model Correctness
Misalkan P adalah spesifikasi formal dan M model kandidat pada ruang keputusan yang sama. F_P dan F_M adalah feasible region masing-masing.

- Soundness: F_M ⊆ F_P (tidak menerima keputusan yang dilarang).
- Completeness: F_P ⊆ F_M (tidak menolak keputusan yang diperbolehkan).
- Feasible region equivalence: F_M = F_P.
- Objective correctness: mempertahankan preferensi dan ties antara keputusan feasible, termasuk arah optimasi. Jika nilai objective perlu dilaporkan dalam satuan bisnis, verifikasi kesesuaian nilainya juga.

Proof obligations untuk mencari pelanggaran:
- Soundness: ∃x: M(x) ∧ ¬P(x).
- Completeness: ∃x: P(x) ∧ ¬M(x).
- Objective: cari pasangan keputusan feasible yang memiliki urutan preferensi berbeda antara spesifikasi dan model.

SAT menghasilkan kandidat counterexample yang harus diperiksa; UNSAT membuktikan tidak adanya counterexample dalam semantik dan cakupan yang dienkode; UNKNOWN/timeout berarti inconclusive. Jika ada auxiliary variables y, gunakan proyeksi F_M = {x | ∃y: M(x,y)}; jangan membandingkan ruang yang berbeda secara langsung. Untuk verifikasi parametrik, nyatakan apakah bukti berlaku pada satu instance atau seluruh parameter yang memenuhi asumsi.

Contoh: P(x): 0 ≤ x ≤ 100, M(x): 0 ≤ x ≤ 80. Soundness terpenuhi, completeness gagal dengan x = 81. Jika M membatasi hingga 120, soundness gagal dengan x = 101.

## 4. Arsitektur konseptual
```mermaid
flowchart TD
 A[User requirements] --> B[Validated problem specification]
 B --> C[Model generation: manual or LLM]
 B --> D[Independent verification specification]
 C --> E[Mathematical Model IR]
 E --> F[Model Verification Engine]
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

## 5. Modul MMVE
| Modul | Tanggung jawab |
|---|---|
| Structural validator | Schema dan komponen wajib |
| Mathematical validator | Referensi simbol, indeks, tipe, domain, bounds, operator dan linearitas |
| Dimensional validator | Konsistensi satuan dan dimensi |
| Traceability validator | Pemetaan requirement ke komponen model dan sebaliknya |
| Semantic validator | Pemeriksaan makna terhadap spesifikasi formal |
| Behavioral testing | Unit, boundary, property-based, integration, metamorphic dan mutation tests |
| Formal verification | Proof obligations dan pencarian counterexample |

Traceability tidak membuktikan kesesuaian semantik. Testing tidak otomatis membuktikan properti universal. Feasibility dan boundedness adalah diagnosis model, bukan bukti bahwa model benar atau salah: spesifikasi yang benar pun dapat infeasible.

## 6. Verification report dan gate
Laporan memuat versi model/spesifikasi, cakupan, asumsi, rule ID, lokasi temuan, hasil, metode, counterexample atau bukti, toleransi, dan keterbatasan. Bedakan PASSED (kriteria yang diwajibkan terpenuhi dalam cakupan), FAILED (pelanggaran ditemukan), INCONCLUSIVE (bukti belum cukup), serta NOT_APPLICABLE untuk aturan individual yang tidak relevan. Bedakan bukti formal dari hasil testing dan review. Jangan mengubah UNKNOWN menjadi PASSED atau memakai confidence score LLM sebagai bukti.

## 7. Prinsip desain
- LLM-independent, solver-independent pada level IR, domain-independent dalam cakupan matematika yang didukung.
- Deterministic-first, evidence-based, extensible, fail-safe.
- Generator bukan satu-satunya pihak yang menilai kebenaran model.
- Compiler tidak boleh mengubah semantik model; lakukan pengujian kesetaraan dan validasi solusi independen.
- Jangan mengeksekusi kode arbitrer yang dihasilkan LLM; gunakan IR yang dibatasi dan tervalidasi.

## 8. Batas jaminan
Formal verification membuktikan kesesuaian terhadap spesifikasi formal, bukan bahwa spesifikasi menangkap seluruh maksud manusia atau realitas bisnis. Kebutuhan ambigu, asumsi dan data perlu divalidasi. Optimalitas solver juga berbeda dari kebenaran formulasi. Toleransi floating-point pada solver harus dibedakan dari semantik eksak verifier.

## 9. Pertanyaan penelitian terbuka
- Cakupan matematika awal dan batas ukuran model.
- Cara membangun spesifikasi formal yang independen dan dapat dikonfirmasi pengguna.
- Grammar MIR, type system, indeks, satuan dan semantik angka.
- Penanganan auxiliary variables, parameter, dan objective equivalence.
- Pemilihan backend formal, strategi proof obligations, timeout dan bukti yang dapat diaudit.
- Benchmark, oracle independen dan kriteria evaluasi.

## 10. Literatur awal

Bagian dan sumber yang ditelaah pada Fase 1 dicatat di [hasil riset metamodel](docs/mathematical_model_metamodel.md).

- Hillier & Lieberman, Introduction to Operations Research.
- H. Paul Williams, Model Building in Mathematical Programming.
- Josef Kallrath (ed.), Modeling Languages in Mathematical Optimization.
- Huth & Ryan, Logic in Computer Science.
- Aho et al., Compilers: Principles, Techniques, and Tools.
- Axel van Lamsweerde, Requirements Engineering.

## 11. Instruksi untuk kelanjutan di Codex
Baca dokumen ini, [roadmap](ROADMAP.md), dan [hasil riset metamodel](docs/mathematical_model_metamodel.md) sebelum melanjutkan desain. Bedakan keputusan yang disetujui dari usulan dan catat alternatif, dasar literatur, asumsi, serta keterbatasan. Jangan mengklaim model benar tanpa menyatakan cakupan dan bukti. Jangan mengarang hasil penelitian, benchmark atau sitasi. Ajukan keputusan desain yang belum disepakati sebelum mengunci kontrak utama.
