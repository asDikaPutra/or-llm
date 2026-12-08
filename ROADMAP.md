# Research & Development Roadmap — OR + LLM

## Tujuan dan status
Seluruh Fase 1–9 — riset metamodel Fase 1, rancangan MIR 0.1.0, spesifikasi masalah, formalisasi kebenaran Fase 4, metodologi verifikasi Fase 5, implementasi library MMVE Fase 6, evaluasi benchmark Fase 7, integrasi LLM berbasis LangChain & LangGraph Fase 8, serta compiler deterministik, adapter HiGHS (`highspy`), dan *independent solution verifier* Fase 9 — telah selesai dan teruji. Cakupan awal yang disetujui meliputi LP, IP, dan MILP deterministik, satu fungsi objektif skalar, himpunan indeks berhingga, dan data tetap pada setiap instans. Belum ada penetapan domain produk atau estimasi waktu.

## Fase 1 — Mathematical Model Anatomy
- [x] Telaah literatur OR dan mathematical programming.
- [x] Definisikan mathematical core, semantic context, verification metadata.
- [x] Definisikan hubungan antar-komponen dan batas cakupan matematika.
- [x] Uji metamodel secara konseptual dengan contoh kecil dari beberapa domain.

Output: [Metamodel matematis LP, IP, dan MILP](docs/mathematical_model_metamodel.md).

Acceptance gate: setiap komponen memiliki definisi, fungsi, hubungan, contoh dan dasar literatur; cakupan awal disetujui. Belum perlu menulis kode produksi.

## Fase 2 — Mathematical Intermediate Representation
- [x] Definisikan grammar AST, symbol table, tipe, domain, bounds, indeks dan binding.
- [x] Definisikan semantik operator, agregasi, angka eksak, satuan dan linearitas.
- [x] Rancang schema serialisasi, versioning dan contoh valid/invalid.
- [x] Pisahkan MIR dari API solver dan metadata bukti.

Output: [Spesifikasi MIR 0.1.0](docs/mir_specification.md), [skema JSON](schemas/mir/0.1.0.schema.json), dan [manifest fixture](fixtures/mir/expectations.json).

Acceptance gate: model contoh dapat direpresentasikan tanpa kehilangan semantik; ekspresi ambigu atau tidak didukung memiliki aturan penolakan eksplisit.

## Fase 3 — Formal Problem Specification
- [x] Rancang Problem Specification IR yang terpisah dari MIR.
- [x] Definisikan requirement ID, scope, asumsi, data provenance, hard constraints dan tujuan.
- [x] Definisikan mapping keputusan, requirement traceability dan proses konfirmasi pengguna.
- [x] Rancang Verification Specification serta oracle independen.

Output: [Spesifikasi masalah](docs/problem_specification.md), [contoh dan Verification Specification](fixtures/problem_spec/verification.json), [matriks keterlacakan](fixtures/problem_spec/traceability.md), dan [oracle contoh](fixtures/problem_spec/reference_oracles.py).

Acceptance gate: requirement dapat dipetakan ke properti yang dapat diuji; ambiguitas dan asumsi yang belum disetujui terlihat; oracle tidak hanya menyalin kandidat model.

## Fase 4 — Mathematical Model Correctness
- [x] Formalisasikan soundness, completeness dan objective correctness.
- [x] Definisikan proyeksi auxiliary variables, cakupan parameter dan semantik numerik.
- [x] Bedakan kebenaran formulasi, feasibility, boundedness dan optimalitas.
- [x] Tentukan teori logika yang didukung serta kasus yang tidak dapat diputuskan dalam batas sumber daya.

Output: [Formalisasi kebenaran model matematis](docs/mathematical_correctness.md).

Acceptance gate: proof obligations memiliki definisi formal, asumsi, contoh positif/negatif, dan batas jaminan; status UNKNOWN tidak dianggap bukti.

## Fase 5 — Verification Methodology
- [x] Susun katalog aturan structural, mathematical, dimensional, traceability, semantic dan behavioral.
- [x] Rancang counterexample search dan evaluasi backend seperti Z3.
- [x] Rancang report, status per aturan, proof scope, timeout, dan gate policy.
- [x] Siapkan test oracle, benchmark dan mutation operators independen.

Output: [Katalog aturan dan gate](docs/verification_rule_catalog.md), [Protokol verifikasi formal](docs/formal_verification_protocol.md), dan [Strategi pengujian dan mutasi](docs/test_strategy.md).

Acceptance gate: setiap aturan mempunyai ID, prasyarat, algoritma, status, bukti yang diharapkan dan contoh uji; kebijakan gate membedakan formal proof dari testing.

## Fase 6 — MMVE Implementation
- [x] Implementasikan MIR parser, schema dan symbol/type analysis.
- [x] Implementasikan validator deterministik, dimensional dan traceability.
- [x] Implementasikan evaluator AST, behavioral testing dan adapter formal verification.
- [x] Implementasikan report, counterexample validation, resource limits dan gate.
- [x] Uji tanpa LLM menggunakan model yang dibuat manual.

Output: library [mmve](src/mmve/__init__.py), automated tests di [tests/](tests/test_formal_and_gate.py), dan [dokumentasi API](docs/api_reference.md).

Acceptance gate: fixtures valid/invalid menghasilkan status yang diharapkan; unsupported, timeout dan unknown tidak lolos sebagai terbukti benar; counterexample dapat direproduksi. Teknologi dan struktur package ditetapkan setelah desain disetujui.

## Fase 7 — Engine Evaluation
- [x] Bangun benchmark lintas domain dalam cakupan matematika yang dipilih.
- [x] Buat mutasi seperti operator terbalik, constraint hilang, indeks salah, domain salah dan objective terbalik.
- [x] Ukur false acceptance, false rejection, mutation detection rate, inconclusive rate, runtime dan proof coverage.
- [x] Analisis kasus gagal, oracle yang keliru dan keterbatasan backend.

Output: [benchmark suite](benchmarks/suite.py), [runner evaluasi](benchmarks/run_evaluation.py), [hasil terukur](benchmarks/results/phase7_results.json), dan [laporan evaluasi](docs/evaluation_report.md).

Acceptance gate: target metrik ditetapkan sebelum evaluasi; hasil dilaporkan terpisah berdasarkan jenis kesalahan dan cakupan; tidak ada klaim akurasi tanpa data. Mutasi ekuivalen dipisahkan dari kesalahan semantik.

## Fase 8 — LLM Integration
- [x] Bangun ekstraksi requirement dan klarifikasi asumsi.
- [x] Bangun generator MIR dengan output terstruktur.
- [x] Integrasikan verification gate, bounded repair loop dan human review.
- [x] Evaluasi model LLM dengan dan tanpa verifier pada benchmark yang sama.

Output: modul [mmve.llm](src/mmve/llm/__init__.py) (LangChain + LangGraph), [evaluasi Fase 8](benchmarks/run_phase8_llm_eval.py), [hasil terukur](benchmarks/results/phase8_llm_eval.json), dan [dokumentasi integrasi LLM](docs/llm_integration.md).

Acceptance gate: kandidat yang gagal atau inconclusive tidak otomatis diteruskan sebagai model terverifikasi; perubahan requirement membutuhkan konfirmasi; perbaikan model memicu verifikasi ulang.

## Fase 9 — Compiler, Solver & Solution Verification
- [x] Rancang compiler deterministik dari MIR ke backend optimasi.
- [x] Uji preservation of semantics dengan fixture dan differential testing.
- [x] Integrasikan solver dan status feasibility/optimality/gap.
- [x] Implementasikan pemeriksaan solusi independen: domain, constraint, objective, toleransi dan aturan bisnis.

Output: paket [mmve.solver](src/mmve/solver/__init__.py) (compiler deterministik, adapter HiGHS/`highspy`, *independent solution verifier*, pipeline end-to-end), [evaluasi diferensial & end-to-end](benchmarks/run_phase9_solver_eval.py), [hasil terukur](benchmarks/results/phase9_solver_eval.json), dan [dokumentasi Fase 9](docs/compiler_and_solver.md).

Acceptance gate: model yang dikompilasi sesuai dengan MIR dalam cakupan yang diuji; solusi diperiksa ulang; status optimalitas tidak dilebih-lebihkan. Pemilihan domain produk dilakukan secara terpisah.

## Fase 10 — Declarative PSIR Rule Engine & Model Generation Engine
- [x] Rancang dan implementasikan Declarative PSIR Rule DSL (`contract="declarative"`) dengan validator linearitas `PRE-03`, evaluator rasional eksak, dan encoder SMT-LIB 2.x otomatis.
- [x] Uji generalitas tanpa kode oracle Python kustom pada domain baru (0-1 Knapsack IP, 2D Transportation LP, dan Declarative Inventory MILP dengan rekurensi `prev_obs`).
- [x] Bangun pustaka pola formulasi MIR 0.1.0 terverifikasi dan pemilih pola deterministik untuk panduan prompt generasi LLM.
- [x] Bangun `ModelGenerationEngine` (ekstraksi draf deklaratif, alur klarifikasi/konfirmasi, multi-candidate verified generation + bounded repair, dan integrasi CLI/HiGHS).

Output: [`src/mmve/psir/declarative.py`](src/mmve/psir/declarative.py), [`src/mmve/llm/patterns.py`](src/mmve/llm/patterns.py), [`src/mmve/llm/model_gen_engine.py`](src/mmve/llm/model_gen_engine.py), [`src/mmve/cli.py`](src/mmve/cli.py), [`tests/test_declarative_and_model_gen.py`](tests/test_declarative_and_model_gen.py), dan [dokumentasi Fase 10](docs/model_generation_engine.md).

Acceptance gate: sembarang masalah LP/IP/MILP baru dalam cakupan deklaratif terverifikasi formal dan diselesaikan via HiGHS tanpa oracle Python kustom; spesifikasi nonlinear ditolak *fail-safe* (`INCONCLUSIVE`); kandidat yang gagal tidak pernah lolos gate.

## Aturan lintas fase
- Fase dapat diiterasi; perubahan semantik pada fase awal memerlukan peninjauan ulang fase terkait.
- Simpan keputusan desain, referensi, asumsi dan keterbatasan dalam decision log.
- Jangan menganggap lolos schema, lolos testing, atau hasil optimal solver sebagai bukti kebenaran semantik.
- Verifikasi formal berlaku terhadap spesifikasi dan cakupan yang dinyatakan, bukan seluruh maksud pengguna.

## Status pasca Fase 10

Seluruh Fase 1–10 dalam peta jalan riset dan pengembangan MMVE telah selesai dan teruji untuk cakupan awal (LP, IP, dan MILP deterministik, satu fungsi objektif skalar, himpunan indeks berhingga, dan data tetap per instans). Langkah lanjutan di luar inti engine dapat mencakup lapisan layanan HTTP API (mis. FastAPI di atas skema Pydantic v2 yang sudah ada), antarmuka web, evaluasi empiris LLM *live*, atau perluasan cakupan matematika (multi-objektif, ketidakpastian, verifikasi parametrik).
