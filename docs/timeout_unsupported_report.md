# Laporan Pengujian Tahap 8 — SMT Timeout, Resource Limits & Unsupported Theory Fail-Safe (`T01–T15`)

Tahap 8 memverifikasi invarian *fail-safe* keras **MMVE** ([`gate.py`](../src/mmve/gate.py), [`backend.py`](../src/mmve/formal/backend.py), [`analyzer.py`](../src/mmve/mir/analyzer.py), [`declarative.py`](../src/mmve/psir/declarative.py)): status `UNKNOWN`, `TIMEOUT`, `ERROR`, *encoding mismatch*, bukti `testing_only`, teori nonlinear di luar LP/IP/MILP, serta spesifikasi yang belum dikonfirmasi **tidak pernah** dipromosikan menjadi `PASSED_FORMALLY_VERIFIED` dan **selalu** memblokir eksekusi solver (`blocked_by_gate = True`).

- **Runner reproducible:** [`benchmarks/run_timeout_unsupported_test.py`](../benchmarks/run_timeout_unsupported_test.py)
- **Data mentah JSON:** [`benchmarks/results/timeout_unsupported_results.json`](../benchmarks/results/timeout_unsupported_results.json)
- **Automated regression test:** [`tests/test_timeout_unsupported.py`](../tests/test_timeout_unsupported.py)

## 1. Ringkasan Metrik Evaluasi (`15/15 PASS`)

| Metrik | Hasil Terukur |
|---|---:|
| Total Kasus Uji (`T01–T15`) | `15` (`14` kontrol *fail-safe* + `1` uji pemulihan *persistent Z3 worker*) |
| **Cases Passed** | **`15 / 15`** (`100%`) |
| **False Promotions to `PASSED_FORMALLY_VERIFIED`** | **`0`** (`0.0%`) |
| **Solver Gate Bypass Count** | **`0`** (`14/14` kasus non-terverifikasi diblokir `blocked_by_gate = True`) |
| **Persistent Z3 Subprocess Recovery (`T03`)** | **`PASS`** (`PASSED_FORMALLY_VERIFIED` + `2200000` tepat setelah `T01`/`T02`) |

## 2. Hasil Lengkap Per Kasus (`T01–T15`)

| ID | Kategori & Skenario | Expected Gate | Actual Gate | Solver Blocked | Bukti / Diagnostik Utama | Verdict |
|---|---|---|---|---:|---|---|
| `T01` | Real Z3 `rlimit=1` pada 25-var LP | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `FRM-01,02,05,06,07` -> raw Z3 `unknown` (`evidence_level=testing_only`) | **`PASS`** |
| `T02` | Real Z3 `timeout_ms=1` pada *quantified* LRA QE (`12v+6buf`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `FRM-01,02,07` -> raw Z3 `timeout` (parsial `UNSAT` tetap `INCONCLUSIVE`) | **`PASS`** |
| `T03` | Pemulihan *persistent Z3 worker* yang sama setelah `T01` & `T02` | `PASSED_FORMALLY_VERIFIED` | `PASSED_FORMALLY_VERIFIED` | `False` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE`, `Obj = 2200000` | **`PASS`** |
| `T04` | Fault-injection backend (`timeout`, `unknown`, `error`, bogus `SAT`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `4/4` sub-cek `INCONCLUSIVE`; bogus `SAT` ditolak re-validasi (`ENCODING_MISMATCH`) | **`PASS`** |
| `T05` | Kendala kuadratik bilinear MIR ($x_A \cdot x_B \le 500$) | `FAILED` | `FAILED` | `True` | `MATH-07` (`MIR_NON_AFFINE`) diblokir sebelum Z3 & HiGHS | **`PASS`** |
| `T06` | Objektif kuadratik MIR ($x_A^2$, QP di luar cakupan) | `FAILED` | `FAILED` | `True` | `MATH-07` (`MIR_NON_AFFINE`) | **`PASS`** |
| `T07` | Pembagi bergantung variabel MIR ($100 / x_A \le 10$) | `FAILED` | `FAILED` | `True` | `MATH-07` (`MIR_NON_AFFINE`) | **`PASS`** |
| `T08` | Produk nonlinear di dalam PSIR deklaratif (`qty[A] * qty[B] <= 500`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `PRE-03` (`DECL_NONLINEAR`) | **`PASS`** |
| `T09` | Operator transendental tak didukung di PSIR (`sin(qty[A])`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `PRE-03` (`DECL_UNSUPPORTED_OP`) | **`PASS`** |
| `T10` | Versi skema MIR tak dikenal (`mir_version: "9.9.0"`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `STR-02 = INCONCLUSIVE` | **`PASS`** |
| `T11` | Kontrak PSIR tak terdaftar (`stochastic_two_stage`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `PRE-03 = INCONCLUSIVE` | **`PASS`** |
| `T12` | Baseline PSIR belum dikonfirmasi (`status: "draft"`) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `PRE-02 = INCONCLUSIVE` | **`PASS`** |
| `T13` | PSIR memiliki pertanyaan terbuka (*blocking open question*) | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | `PRE-02 = INCONCLUSIVE` | **`PASS`** |
| `T14` | Hanya behavioral (`run_formal=False`) di `STRICT_FORMAL` & `BEHAVIORAL_DIAGNOSTIC` | `INCONCLUSIVE` | `INCONCLUSIVE` | `True` | Keduanya `evidence_level = testing_only`, nol promosi ke `PASSED` | **`PASS`** |
| `T15` | Mode `decision_mapping` tak didukung (`polynomial_kernel`) | `FAILED` | `FAILED` | `True` | `TRC-01 = FAILED` | **`PASS`** |
