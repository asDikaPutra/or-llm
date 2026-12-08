# Laporan Pengujian Tahap 4 — Affine Decision Mapping & Change-of-Variables (`A01–A12`)

Tahap 4 memperluas kontrak `decision_mapping` MMVE dengan mode **`"affine"`** ([`src/mmve/mir/mapping.py`](../src/mmve/mir/mapping.py)), memungkinkan model MIR **menghapus sepenuhnya variabel keputusan asli $x$** dan memproyeksikan variabel MIR $v$ kembali ke ruang keputusan bisnis PSIR melalui peta afin eksak:

$$x_i = c_i + \sum_{k} \alpha_{ik}\, v_k$$

didukung penuh lintas seluruh 5 lapisan engine: `TRC-01` ([`traceability.py`](../src/mmve/validators/traceability.py)), `SEM-01` ([`semantic.py`](../src/mmve/validators/semantic.py)), evaluator/re-validator ([`evaluator.py`](../src/mmve/mir/evaluator.py)), SMT-LIB encoder & Z3 QE ([`smt_encoder.py`](../src/mmve/formal/smt_encoder.py)), serta rekonstruksi solusi rasional eksak HiGHS ([`verifier.py`](../src/mmve/solver/verifier.py)).

- **Runner reproducible:** [`benchmarks/run_affine_mapping_test.py`](../benchmarks/run_affine_mapping_test.py)
- **Data mentah JSON:** [`benchmarks/results/affine_mapping_results.json`](../benchmarks/results/affine_mapping_results.json)
- **Automated regression test:** [`tests/test_affine_mapping.py`](../tests/test_affine_mapping.py)
- **Locked Reference PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60` (immutable)

## 1. Ringkasan Metrik Evaluasi (`12/12 PASS`)

| Metrik | Hasil Terukur |
|---|---:|
| Total Kasus Uji (`A01–A12`) | `12` (`8` ekuivalen + `4` adversarial) |
| **True Acceptance & E2E Verified Optimal** | **`8 / 8`** (`E2E: 8 / 8`) |
| **True Rejection (Formal)** | **`4 / 4`** (`solver_invoked = false`) |
| **False Acceptance / False Rejection / Inconclusive** | **`0 / 0 / 0`** (`0.0%`) |
| **Solver Gate Bypass Count** | **`0`** |
| **Average Verification Runtime** | **`135.46 ms`** |

## 2. Hasil Lengkap Per Kasus (`A01–A12`)

| ID | Deskripsi Perubahan Variabel (Tanpa `x` di MIR) | Expected | Gate | `FRM-01` | `FRM-02` | `FRM-04` | Solusi Primal MIR (HiGHS) | Rekonstruksi Bisnis PSIR | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| `A01` | Uniform scaling shorthand x[p] = 1/2 * u[p] (no x in MIR) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"u[A]": 80.0, "u[B]": 40.0}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A02` | Unit-converting scaling x[p] = 100 * ub[p] (batch100 -> unit) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"ub[A]": 0.4, "ub[B]": 0.2}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A03` | Shifted origin change of variables x[p] = z[p] + 10 (z >= -10) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"z[A]": 30.0, "z[B]": 10.0}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A04` | Many-to-one split x[A] = y1 + y2, x[B] = xb (no x in MIR) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"xb": 20.0, "y1": 40.0, "y2": 0.0}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A05` | Signed free-variable decomposition x[p] = pos[p] - neg[p] | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"neg[A]": 0.0, "neg[B]": 0.0, "pos[A]": 40.0, "pos[B]": 20.0}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A06` | Rotated linear basis s=xA+xB, d=xA-xB => xA=(s+d)/2, xB=(s-d)/2 | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"d": 20.0, "s": 60.0}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A07` | Pure V-rep convex hull conv{(0,0),(50,0),(40,20),(0,40)} with ZERO x in MIR | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"lam[V0]": 0.0, "lam[V1]": 0.0, "lam[V2]": 1.0, "lam[V3]": 0.0}` | `{"qty": {"A": "40", "B": "20"}}` | **`PASS`** |
| `A08` | Adversarial wrong scale factor (scale='1' instead of '1/2') | `REJECT` | `FAILED` | `FAILED` | `PASSED` | `PASSED` | — | — | **`PASS`** |
| `A09` | Adversarial shifted lower bound forgot z >= -10 (used z >= 0) | `REJECT` | `FAILED` | `PASSED` | `FAILED` | `PASSED` | — | — | **`PASS`** |
| `A10` | Adversarial non-deterministic objective on split (40000*y1 + 35000*y2) | `REJECT` | `FAILED` | `PASSED` | `PASSED` | `FAILED` | — | — | **`PASS`** |
| `A11` | Adversarial broken pure V-rep hull missing vertex (0,40) (no x in MIR) | `REJECT` | `FAILED` | `PASSED` | `FAILED` | `PASSED` | — | — | **`PASS`** |
| `A12` | Privacy Proxy round-trip on rotated affine decision_mapping (confidential SKU labels) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `{"d": 20.0, "s": 60.0}` | `{"qty": {"SKU_Alpha_Rahasia": "40", "SKU_Beta_Rahasia": "20"}}` | **`PASS`** |
