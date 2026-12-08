# Dokumentasi API Library MMVE (`mmve 0.1.0`)

Implementasi Fase 6 · 7 Desember 2026

Library `mmve` mengimplementasikan seluruh jalur verifikasi deterministik, perilaku, dan formal sesuai [katalog aturan Fase 5](verification_rule_catalog.md), [protokol verifikasi formal](formal_verification_protocol.md), dan [strategi pengujian](test_strategy.md) tanpa ketergantungan pada LLM maupun solver optimasi.

---

## 1. Instalasi dan Pengujian

```bash
pip install -e ".[dev]"
pytest -v
```

Dependensi inti: Python $\ge 3.12$, `jsonschema` (Draft 2020-12), `pydantic` v2, dan `z3-solver`.

---

## 2. Fungsi Utama (`mmve`)

### `verify_mir_only(mir, *, is_raw_json=False)`

Menjalankan validasi mandiri MIR (`STR-01..02`, `MATH-01..08`, `DIM-01..02`) dan instansiasi rasional eksak ke `CanonicalInstance`.

- **Parameter:**
  - `mir`: `str | Path | dict` — jalur berkas JSON MIR, string JSON mentah (bila `is_raw_json=True`), atau objek `dict` ter-parse.
- **Keluaran:** `(ParseResult, AnalysisResult | None, list[RuleResult])`.
- **Contoh:**
  ```python
  from mmve import verify_mir_only

  parse_res, analysis_res, rules = verify_mir_only("fixtures/mir/valid/production.json")
  assert parse_res.schema_ok and analysis_res.valid
  print(analysis_res.instance.model_class)  # ModelClass.LP
  ```

### `verify_candidate(*, psir, mir, decision_mapping, ...)`

Menjalankan pipeline 8 tahap penuh (`PRE`, `STR`, `MATH`, `DIM`, `TRC`, `SEM`, `BEH`, `FRM`), menyusun `VerificationReport`, dan mengevaluasi *Verification Gate*.

- **Parameter utama:**
  - `psir`: `str | Path | dict` — dokumen PSIR 0.1.0.
  - `mir`: `str | Path | dict` — dokumen kandidat MIR 0.1.0.
  - `decision_mapping`: `list[dict]` — pemetaan medan PSIR/observasi ke variabel MIR (`direct`, `zero_outside_support`, `derived_observation`, `auxiliary`).
  - `checks`, `cases`, `preferences`: opsional, dari Verification Specification.
  - `objective_unit_scale`: `Fraction = Fraction(1)` — faktor konversi satuan objektif $\kappa > 0$.
  - `objective_regime`: `"deterministic"` (Rezim 1) atau `"epigraph"` (Rezim 2).
  - `policy`: `GatePolicy.STRICT_FORMAL` (default) atau `GatePolicy.BEHAVIORAL_DIAGNOSTIC`.
  - `backend`: `SMTBackend | None` (default `Z3SubprocessBackend()`).
  - `budgets`: `FormalBudgets | None` (batas timeout per kewajiban, memori, `rlimit`, dan *seed*).
- **Keluaran:** `VerificationReport` (model Pydantic v2 yang dapat diserialisasi via `report.model_dump_json()`).
- **Contoh:**
  ```python
  import json
  from mmve import GateDecision, verify_candidate

  spec = json.loads(open("fixtures/problem_spec/verification.json").read())
  prof = spec["profiles"][0]
  report = verify_candidate(
      psir="fixtures/problem_spec/production.json",
      mir=prof["candidate"]["file"],
      decision_mapping=prof["decision_mapping"],
      checks=prof["checks"],
      cases=prof["cases"],
      preferences=prof["preferences"],
  )
  assert report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
  ```

---

## 3. Ekstensi Kontrak Domain & Backend

- `register_oracle(contract, fn)` — mendaftarkan oracle rasional eksak independen untuk kontrak PSIR baru (mengembalikan `(rule_checks, objective, observations)`).
- `register_psir_smt_encoder(contract, fn)` — mendaftarkan encoder SMT-LIB 2.x untuk kontrak PSIR baru (mengembalikan `EncodedPSIR`).
- `SMTBackend` — protokol antarmuka *solver-independent* untuk menambahkan backend lain (seperti cvc5 atau CLI SMT-LIB generik) tanpa mengubah modul verifikasi.
- `apply_json_patch(doc, operations)` — menerapkan mutasi JSON Pointer (`add`, `remove`, `replace`) secara *immutable* pada salinan MIR.

---

## 4. Struktur Package `src/mmve/`

| Modul | Tanggung jawab |
| --- | --- |
| `mmve.types` | Enum status/gate/kelas model, parser JSON ketat (penolakan kunci ganda), `parse_rational` / `format_rational`, hash SHA-256. |
| `mmve.mir.parser` | `STR-01` (parse ketat) dan `STR-02` (JSON Schema Draft 2020-12 & versi MIR). |
| `mmve.mir.units` | Aljabar eksponen satuan (`DIM-01`, `DIM-02`). |
| `mmve.mir.analyzer` | Tabel simbol, himpunan, aritas, lingkup, tipe indeks, parameter, linearitas konservatif, dan instansiasi rasional kanonik (`MATH-01..08`). |
| `mmve.mir.evaluator` | Evaluator rasional eksak atas `CanonicalInstance` (independen dari solver SMT). |
| `mmve.psir.loader` | Validasi prasyarat PSIR (`PRE-01..03`), resolusi JSON Pointer, penjagaan baseline `confirmed`. |
| `mmve.psir.oracles` | Oracle independen (`production`, `shift_assignment`, `inventory`) & pembanding preferensi. |
| `mmve.validators.traceability` | `TRC-01` (kelengkapan `decision_mapping` & klasifikasi `auxiliary`) dan `TRC-02` (cakupan keterlacakan). |
| `mmve.validators.semantic` | `SEM-01` (kompatibilitas sumbu, satuan, $\kappa$) dan `SEM-02`. |
| `mmve.testing.behavioral` | `BEH-01..04` (kasus eksplisit, preferensi/nilai, *seeded property sampling*, relasi metamorfik `MR-1`, `MR-4`). |
| `mmve.testing.mutations` | Utilitas patch JSON Pointer untuk pengujian mutasi. |
| `mmve.formal.witness` | Eliminasi kesetaraan segitiga (`triangular_witness`) & perencanaan reduksi 5 tingkat. |
| `mmve.formal.smt_encoder` | Emitter SMT-LIB 2.6/2.7 kanonik untuk semua *proof obligations* Fase 4 & *vacuity*. |
| `mmve.formal.backend` & `_z3_worker` | Eksekusi Z3 pada subproses terisolasi dengan batas timeout, `rlimit`, memori OS, dan ekstraksi rasional eksak. |
| `mmve.formal.verifier` | Orkestrator `FRM-01..07` beserta re-validasi wajib saksi `SAT` (deteksi `ENCODING_MISMATCH`). |
| `mmve.report` & `mmve.gate` | Skema `VerificationReport` (Pydantic v2) dan kebijakan gate `strict_formal` / `behavioral_diagnostic`. |
| `mmve.engine` | Orkestrator tingkat tinggi `verify_mir_only` dan `verify_candidate`. |
