# Fase 10 — Declarative PSIR Rule Engine & General-Purpose Model Generation Engine

Dokumen ini mendokumentasikan **Fase 10**, yang mengangkat MMVE dari verifikasi kontrak domain terdaftar menjadi **Model Generation Engine generik** untuk sembarang masalah LP, IP, dan MILP deterministik dalam cakupan matematika yang disetujui — tanpa menulis fungsi oracle atau SMT encoder Python manual per domain.

## 1. Masalah yang Diselesaikan di Fase 10

Hingga Fase 9, setiap domain baru membutuhkan pendaftaran oracle prosedural di [`ORACLE_REGISTRY`](../src/mmve/psir/oracles.py) dan encoder SMT di [`PSIR_SMT_ENCODERS`](../src/mmve/formal/smt_encoder.py). Fase 10 menambahkan dua fondasi baru:

1. **Declarative PSIR Rule DSL ([`src/mmve/psir/declarative.py`](../src/mmve/psir/declarative.py)):**
   - Menggunakan `"contract": "declarative"` sehingga aturan bisnis (`requirements[].predicate`), observasi turunan (`observations[].definition`), dan objektif (`objective.expression`) dinyatakan secara deklaratif pada ruang keputusan bisnis.
   - Mempertahankan prinsip *anti-tautology*: PSIR deklaratif mendukung konstruksi logika bisnis tingkat tinggi (`implies`, `is_binary`, `is_int`, `in_allowed`, `abs`, rekurensi `prev_obs`) yang **tidak** tersedia langsung di MIR, sehingga generator tetap harus merumuskan linearisasi MILP/epigraph yang sah di MIR.
   - Dari satu PSIR deklaratif yang tervalidasi, mesin menurunkan secara otomatis dan terpisah:
     - **Static Validator (`validate_declarative_psir`):** dijalankan oleh `PRE-03`; menolak konstruksi nonlinear (`decision * decision`), pembagian oleh variabel, atau operator tidak didukung secara *fail-safe* (`INCONCLUSIVE`).
     - **Exact-Rational Procedural Evaluator (`evaluate_declarative_psir_raw`):** evaluasi eksak dengan `fractions.Fraction` tanpa `exec()`/`eval()`.
     - **SMT-LIB 2.x Encoder (`encode_declarative_psir_smt`):** terdaftar otomatis di `PSIR_SMT_ENCODERS["declarative"]` untuk bukti formal `PO-SOUND`, `PO-COMP`, `PO-OBJ-*`, dan `PO-OBS`.

2. **Enhanced Model Generation Engine ([`src/mmve/llm/model_gen_engine.py`](../src/mmve/llm/model_gen_engine.py) & [`src/mmve/llm/patterns.py`](../src/mmve/llm/patterns.py)):**
   - **Verified MIR Modeling Pattern Library (`PATTERN_LIBRARY`):** 7 pola formulasi MIR 0.1.0 terverifikasi (`LP-RESOURCE-ALLOC`, `IP-BINARY-SPARSE-SUPPORT`, `MILP-BIGM-ACTIVATION`, `MILP-STATE-RECURRENCE`, `LP-TRANSPORTATION-FLOW`, `IP-KNAPSACK-SELECTION`, `LP-EPIGRAPH-ABS`) dengan pemilih deterministik [`select_relevant_patterns`](../src/mmve/llm/patterns.py) yang menyuntikkan panduan pola relevan ke `GENERATION_PROMPT`.
   - **Clarification & Baseline Lock Workflow:** [`ModelGenerationEngine`](../src/mmve/llm/model_gen_engine.py) menyediakan `extract_requirements` (default `contract_hint="declarative"`, selalu memaksa `status="draft"`), `inspect_clarifications`, dan `apply_clarifications_and_confirm` (kunci SHA-256).
   - **Multi-Candidate Verified Generation:** `generate_verified_model(..., num_candidates=k, max_repairs=r)` mencoba beberapa lintasan kandidat + *bounded repair loop* LangGraph, dan **hanya** menerima kandidat pertama yang lulus `GateDecision.PASSED_FORMALLY_VERIFIED`, lalu menyambung langsung ke HiGHS & *Independent Solution Verifier* melalui `generate_verify_and_solve`.

## 2. Ringkasan Grammar Declarative PSIR DSL

| Kategori | Operator yang Didukung |
|---|---|
| **Numeric (`expr`)** | `const`, `data` (JSON pointer + keys), `decision` (field + keys), `obs` (id + keys), `prev_obs`, `add`, `sub`, `neg`, `mul` (wajib linear), `div` (pembagi konstan tak-nol), `abs`, `sum` (`for_each` + opsional `where`) |
| **Predicate (`predicate`)** | `forall` (`for_each` + opsional `where`), `and`, `or`, `not`, `implies`, `le`, `ge`, `eq`, `lt`, `gt`, `is_binary`, `is_int`, `in_allowed` |
| **Data Filter (`where`)** | `in_allowed`, `not`, `and`, `or`, `eq_str` |
| **Observation (`definition`)** | Non-rekursif (`for_each` + `expr`) atau rekurensi berurutan (`for_each` + `initial` + `recurrence` memakai `prev_obs`) |

## 3. Verifikasi & Domain Baru Tanpa Kode Oracle Kustom

Teruji di [`tests/test_declarative_and_model_gen.py`](../tests/test_declarative_and_model_gen.py) dan demo CLI `mmve demo --scenario knapsack`:

- **0-1 Knapsack (IP, domain baru):** `contract="declarative"`, lulus verifikasi formal -> HiGHS optimal `90` (`I1=1, I2=1, I3=0`) -> lulus *Independent Solution Verifier*; mutasi relaksasi biner & pembalikan tanda kapasitas tertangkap formal dan diblokir sebelum solver.
- **2D Transportation Network (LP `sparse_tuple`, domain baru):** `contract="declarative"`, lulus verifikasi formal -> HiGHS optimal `74` -> lulus *Independent Solution Verifier*; mutasi pembalikan kendala permintaan tertangkap formal.
- **Declarative Inventory MILP (`implies` + rekurensi `prev_obs`):** mereproduksi verifikasi formal penuh atas fixture [`inventory.json`](../fixtures/mir/valid/inventory.json), optimal eksak `23000`, serta verifikasi observasi turunan `stock_end_kg = {P1: 0, P2: 0}`.
- **Fail-safe Nonlinear Control:** ekspresi `decision * decision` ditolak di `PRE-03` (`DECL_NONLINEAR`) -> gate `INCONCLUSIVE`.
- **Multi-Candidate `ModelGenerationEngine`:** ekstraksi draf -> deteksi & resolusi `open_questions` + `assumptions` -> seleksi pola otomatis `IP-KNAPSACK-SELECTION` -> Kandidat #1 gagal repair, Kandidat #2 lulus MMVE Gate -> HiGHS optimal `90` terverifikasi.

## 4. Enterprise LLM Guardrails ([`src/mmve/llm/guardrails.py`](../src/mmve/llm/guardrails.py))

Seluruh alur ekstraksi, brainstorming, dan *repair loop* LLM dilindungi guardrail deterministik berlapis:
- **OR Topic & Scope Gate (`classify_or_intent`):** hanya mengizinkan `OPTIMIZATION_PROBLEM` (LP/IP/MILP) dan `PROBLEM_BRAINSTORMING` (brainstorming perumusan masalah OR/operasional). Menolak *off-topic* (termasuk brainstorming non-OR seperti resep/novel/konten) dengan `GUARDRAIL_OFF_TOPIC` serta kelas matematika di luar cakupan (nonlinear/stokastik/simulasi) dengan `GUARDRAIL_OUT_OF_SCOPE_MATH`.
- **Keamanan Input:** memblokir kebocoran API key/token/private key (`GUARDRAIL_SECRET_DETECTED`) dan *prompt injection* (`GUARDRAIL_PROMPT_INJECTION`) sebelum memanggil LLM; menyensor PII (email, telepon, NIK 16 digit, kartu) secara otomatis; membungkus input dengan tag `<untrusted_user_requirements>`.
- **Anti-Halusinasi & Kontrol Biaya:** audit *numeric grounding* (`audit_psir_numeric_grounding`) untuk menandai angka yang tidak berasal dari teks user, batas ukuran input/output, *duplicate-MIR early-stop* saat repair terjebak, serta batas token `max_total_tokens`.

## 5. Zero-Data-Exposure Privacy Proxy ([`src/mmve/llm/privacy.py`](../src/mmve/llm/privacy.py))

Agar perusahaan dapat memakai LLM cloud (Gemini, OpenAI, Anthropic) untuk sintesis dan *repair* formulasi MIR **tanpa pernah mengirim nama entitas rahasia, metadata pengenal, maupun angka bisnis sensitif** keluar infrastruktur perusahaan:
- **Anonimisasi PSIR Reversibel & Bebas Kolisi (`anonymize_psir`):** memilih prefiks pseudonim bebas kolisi (`ENT_` atau *fallback* `PRIV_ENT_`) dan placeholder rasional unik yang *rank-preserving* serta dijamin **disjoint** dari seluruh angka asli di `psir["data"]`; menyensor seluruh teks prosa, literal AST (`requirements`, `observations`, `objective`), dan metadata pengenal (`problem_id`, `scope.instance_id`, `baseline.authority`, `sources[].document`, `open_questions`).
- **Disiplin Prompt Privacy Mode (`PRIVACY_MODE_GUIDANCE`):** secara otomatis disuntikkan ke prompt generasi dan *repair* agar LLM memperlakukan placeholder secara simbolik (tidak mengarang konstanta *Big-M* manual atau menjatuhkan kendala dari nilai placeholder).
- **Re-hidrasi Lokal & Audit Pasca-Rehidrasi (`rehydrate_mir`, `rehydrate_decision_mapping`, `audit_rehydrated_bundle`):** memulihkan MIR dan `decision_mapping` secara lokal dalam *vault* per-eksekusi yang *thread-safe*; menangkap pseudonim halusinasi (`PRIVACY_UNRESOLVED_PSEUDONYM`) sebelum Z3, serta melampirkan diagnostik `PRIVACY_DERIVED_CONSTANT` bila Z3 mendeteksi kegagalan akibat konstanta *hardcoded*.
- **Scrubbing Umpan Balik Repair (`anonymize_repair_feedback`):** menyamarkan nama entitas, metadata, dan angka *counterexample* Z3 maupun *behavioral failures* (`[REDACTED_COUNTEREXAMPLE_NUM]`) sebelum dikirim ulang ke LLM.
- **Egress Leak Barrier (`assert_no_secret_leak`):** penghalang keras sebelum `chat_model.invoke(...)` (termasuk `strategy_hint`) yang membatalkan permintaan secara *fail-closed* (`PrivacyLeakError` -> eskalasi `NEEDS_HUMAN_REVIEW`) bila terdeteksi kebocoran.

## 6. Layanan API FastAPI

Seluruh kontrak MMVE (`VerificationReport`, `PipelineResult`, `EndToEndSolveResult`, `MultiCandidateGenerationResult`, `ClarificationReport`, `PrivacyConfig`) berbentuk **Pydantic v2** dan telah dibungkus sebagai **thin HTTP/SSE service layer** di [`src/mmve/api/app.py`](../src/mmve/api/app.py) (lihat [docs/api_service.md](api_service.md)), termasuk endpoint pratinjau `POST /api/v1/privacy/preview` serta parameter `privacy_config` pada `/api/v1/generate-and-solve`. Inti `mmve` tetap terpisah dari framework web agar pengujian matematis, CLI, dan library Python tetap ringan dan deterministik.
