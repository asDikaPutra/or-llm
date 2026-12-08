# Laporan Pengujian Tahap 5 — Diverse LP, IP, dan MILP Benchmarks (`D01–D08`, 16 Kasus)

Laporan ini mendokumentasikan pengujian lintas **8 kelas masalah Riset Operasi yang berbeda** (LP pecahan, LP jaringan transportasi *sparse* 2D, IP biner Knapsack & Set Covering, IP integer umum, serta 3 kelas MILP industri: *Capacitated Facility Location* Big-M, *Semi-Continuous Minimum Lot Size*, dan *3-Period Lot-Sizing* dengan rekurensi observasi turunan `prev_obs`) — seluruhnya dinyatakan **100% menggunakan PSIR deklaratif (`contract="declarative"`) tanpa satu pun oracle Python kustom**.

- **Skrip runner reproducible:** [`benchmarks/run_diverse_benchmarks.py`](../benchmarks/run_diverse_benchmarks.py)
- **Data mentah JSON:** [`benchmarks/results/diverse_benchmarks_results.json`](../benchmarks/results/diverse_benchmarks_results.json)
- **Automated regression test:** [`tests/test_diverse_benchmarks.py`](../tests/test_diverse_benchmarks.py)

## 1. Ringkasan Metrik Evaluasi

| Metrik | Hasil Terukur | Keterangan |
|---|---:|---|
| Domain Teruji | `8` | `LP` (2), `IP_BINARY` (2), `IP_GENERAL` (1), `MILP` (3) |
| Total Kasus | `16` | `8` formulasi valid + `8` mutasi adversarial spesifik domain |
| **True Acceptance & E2E Verified Optimal** | **`8 / 8`** (`E2E: 8 / 8`) | Seluruhnya lulus Z3 Formal Gate, HiGHS `OPTIMAL`, dan Solution Verifier (`exact_rational_feasible=True`) |
| **True Rejection (Formal)** | **`8 / 8`** | `Mutation Score = 100.0%`, `0` shortcut statis |
| **False Acceptance / False Rejection / Inconclusive** | **`0 / 0 / 0`** | `0.0%` pada seluruh 16 kasus |
| **Counterexample Validity** | **`8 / 8`** (`100.0%`) | Seluruh saksi Z3 tervalidasi ulang terhadap oracle PSIR eksak |
| **Solver Gate Bypass Count** | **`0`** | `0` model cacat masuk HiGHS |
| **PSIR SHA-256 Immutable** | **`True`** | Seluruh hash terkunci identik antara `VALID` dan `MUT` |
| **Average Verification Runtime** | **`93.95 ms`** | Hangat ~`38–106 ms` lintas LP, IP, & MILP |

## 2. Hasil Lengkap Lintas 8 Domain (`D01–D08`)

| Case ID | Kelas | Deskripsi | Gate | Z3 Logic | Strategi | Objektif Eksak (PSIR) | Solver | CE Valid | Runtime | Verdict |
|---|---|---|---|---|---|---:|---|---|---:|---|
| `D01-VALID` | `LP` | Diet / Blending LP (Fractional) — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `direct_qf` | `305/11` | `true` | N/A | `552.7 ms` | **`PASS`** |
| `D01-MUT` | `LP` | Diet / Blending LP (Fractional) — Drop minimum calorie constraint | `FAILED` | `QF_LRA` | `direct_qf` | — | `false` | VALID | `37.5 ms` | **`PASS`** |
| `D02-VALID` | `LP` | 2D Sparse Transportation Network LP — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `direct_qf` | `225` | `true` | N/A | `58.9 ms` | **`PASS`** |
| `D02-MUT` | `LP` | 2D Sparse Transportation Network LP — Allow forbidden cheap route (F2, W1) in support set | `FAILED` | `QF_LRA` | `direct_qf` | — | `false` | VALID | `61.2 ms` | **`PASS`** |
| `D03-VALID` | `IP_BINARY` | 0-1 Knapsack Binary IP (5 Items) — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `direct_qf` | `43` | `true` | N/A | `50.4 ms` | **`PASS`** |
| `D03-MUT` | `IP_BINARY` | 0-1 Knapsack Binary IP (5 Items) — LP relaxation: change binary domain to continuous [0, 1] | `FAILED` | `QF_LRA` | `direct_qf` | — | `false` | VALID | `38.4 ms` | **`PASS`** |
| `D04-VALID` | `IP_BINARY` | Set Covering Binary IP (4x4) — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `direct_qf` | `85` | `true` | N/A | `56.5 ms` | **`PASS`** |
| `D04-MUT` | `IP_BINARY` | Set Covering Binary IP (4x4) — Strengthen coverage >= 1 to exact partitioning == 1 | `FAILED` | `QF_LRA` | `direct_qf` | — | `false` | VALID | `60.2 ms` | **`PASS`** |
| `D05-VALID` | `IP_GENERAL` | General Integer Machine Count IP — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LIRA` | `direct_qf` | `560` | `true` | N/A | `69.2 ms` | **`PASS`** |
| `D05-MUT` | `IP_GENERAL` | General Integer Machine Count IP — Tighten minimum output target from 25 to 28 | `FAILED` | `QF_LIRA` | `direct_qf` | — | `false` | VALID | `65.0 ms` | **`PASS`** |
| `D06-VALID` | `MILP` | Capacitated Facility Location MILP (Big-M) — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `direct_qf` | `805` | `true` | N/A | `71.5 ms` | **`PASS`** |
| `D06-MUT` | `MILP` | Capacitated Facility Location MILP (Big-M) — Big-M too small: scale linking capacity by 1/2 (cuts valid plans) | `FAILED` | `QF_LRA` | `direct_qf` | — | `false` | VALID | `70.5 ms` | **`PASS`** |
| `D07-VALID` | `MILP` | Semi-Continuous Minimum-Lot-Size MILP — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `direct_qf` | `1320` | `true` | N/A | `55.3 ms` | **`PASS`** |
| `D07-MUT` | `MILP` | Semi-Continuous Minimum-Lot-Size MILP — Omit minimum-lot lower linking constraint q[l] >= Lmin[l] * z[l] | `FAILED` | `QF_LRA` | `direct_qf` | — | `false` | VALID | `52.0 ms` | **`PASS`** |
| `D08-VALID` | `MILP` | 3-Period Lot-Sizing & Inventory MILP (prev_obs) — Valid baseline | `PASSED_FORMALLY_VERIFIED` | `QF_LRA` | `triangular_witness` | `1192` | `true` | N/A | `97.1 ms` | **`PASS`** |
| `D08-MUT` | `MILP` | 3-Period Lot-Sizing & Inventory MILP (prev_obs) — Flip holding cost sign (+h*stk -> -h*stk) in objective | `FAILED` | `QF_LRA` | `triangular_witness` | — | `false` | VALID | `106.6 ms` | **`PASS`** |

## 3. Bukti Counterexample Adversarial Per Domain (`8/8 Valid`)

- **`D01-MUT`** (Diet / Blending LP (Fractional) — Drop minimum calorie constraint): ditolak oleh **`FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`)**, `solver_invoked = false`.
  - Saksi Z3: `{"servings": {"Corn": "0", "Oats": "0", "Soy": "5"}}` (`psir_feasible = False`, `psir_violations = ['R-CAL']`).
- **`D02-MUT`** (2D Sparse Transportation Network LP — Allow forbidden cheap route (F2, W1) in support set): ditolak oleh **`FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`)**, `solver_invoked = false`.
  - Saksi Z3: `{"ship": [{"key": ["F1", "W2"], "value": "10"}, {"key": ["F1", "W3"], "value": "15"}, {"key": ["F2", "W1"], "value": "15"}, {"key": ["F2", "W2"], "value": "10"}]}` (`psir_feasible = False`, `psir_violations = ['R-FORBID']`).
- **`D03-MUT`** (0-1 Knapsack Binary IP (5 Items) — LP relaxation: change binary domain to continuous [0, 1]): ditolak oleh **`FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`)**, `solver_invoked = false`.
  - Saksi Z3: `{"take": {"I1": "1/2", "I2": "1/2", "I3": "0", "I4": "1/2", "I5": "1/2"}}` (`psir_feasible = False`, `psir_violations = ['R-BIN']`).
- **`D04-MUT`** (Set Covering Binary IP (4x4) — Strengthen coverage >= 1 to exact partitioning == 1): ditolak oleh **`FRM-02` (`PO-COMP` — `candidate_rejects_allowed`)**, `solver_invoked = false`.
  - Saksi Z3: `{"build": {"L1": "1", "L2": "0", "L3": "1", "L4": "0"}}` (`psir_feasible = True`, `psir_violations = []`).
- **`D05-MUT`** (General Integer Machine Count IP — Tighten minimum output target from 25 to 28): ditolak oleh **`FRM-02` (`PO-COMP` — `candidate_rejects_allowed`)**, `solver_invoked = false`.
  - Saksi Z3: `{"count": {"M1": "0", "M2": "2", "M3": "1"}}` (`psir_feasible = True`, `psir_violations = []`).
- **`D06-MUT`** (Capacitated Facility Location MILP (Big-M) — Big-M too small: scale linking capacity by 1/2 (cuts valid plans)): ditolak oleh **`FRM-02` (`PO-COMP` — `candidate_rejects_allowed`)**, `solver_invoked = false`.
  - Saksi Z3: `{"open_w": {"W1": "1", "W2": "1"}, "ship": [{"key": ["W1", "C1"], "value": "20"}, {"key": ["W1", "C2"], "value": "29/2"}, {"key": ["W2", "C2"], "value": "21/2"}, {"key": ["W2", "C3"], "value": "15"}]}` (`psir_feasible = True`, `psir_violations = []`).
- **`D07-MUT`** (Semi-Continuous Minimum-Lot-Size MILP — Omit minimum-lot lower linking constraint q[l] >= Lmin[l] * z[l]): ditolak oleh **`FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`)**, `solver_invoked = false`.
  - Saksi Z3: `{"run": {"L1": "1", "L2": "1"}, "prod": {"L1": "0", "L2": "1/2"}}` (`psir_feasible = False`, `psir_violations = ['R-ON']`).
- **`D08-MUT`** (3-Period Lot-Sizing & Inventory MILP (prev_obs) — Flip holding cost sign (+h*stk -> -h*stk) in objective): ditolak oleh **`FRM-05` (`PO-OBJ-PREF` — `preference_mismatch`)**, `solver_invoked = false`.
  - Pasangan saksi Z3: `y1 = {"order": {"T1": "5", "T2": "12", "T3": "0"}, "open": {"T1": "1", "T2": "1", "T3": "0"}}` vs `y2 = {"order": {"T1": "703/140", "T2": "1679/140", "T3": "0"}, "open": {"T1": "1", "T2": "1", "T3": "0"}}` (`psir_pref = prefer_left` vs `mir_pref = tie`).

## 4. Solusi Optimal Eksak Terverifikasi (HiGHS + Independent Solution Verifier)

- **`D01-VALID` (`LP`):** objektif eksak **`305/11`**, `decision = {"servings": {"Oats": "0", "Soy": "30/11", "Corn": "100/11"}}` (HiGHS `1.062 ms`).
- **`D02-VALID` (`LP`):** objektif eksak **`225`**, `decision = {"ship": [{"key": ["F1", "W1"], "value": "15"}, {"key": ["F1", "W2"], "value": "10"}, {"key": ["F1", "W3"], "value": "0"}, {"key": ["F2", "W2"], "value": "10"}, {"key": ["F2", "W3"], "value": "15"}]}` (HiGHS `0.731 ms`).
- **`D03-VALID` (`IP_BINARY`):** objektif eksak **`43`**, `decision = {"take": {"I1": "0", "I2": "1", "I3": "0", "I4": "1", "I5": "1"}}` (HiGHS `11.027 ms`).
- **`D04-VALID` (`IP_BINARY`):** objektif eksak **`85`**, `decision = {"build": {"L1": "1", "L2": "0", "L3": "0", "L4": "1"}}` (HiGHS `0.771 ms`).
- **`D05-VALID` (`IP_GENERAL`):** objektif eksak **`560`**, `decision = {"count": {"M1": "0", "M2": "2", "M3": "1"}}` (HiGHS `6.243 ms`).
- **`D06-VALID` (`MILP`):** objektif eksak **`805`**, `decision = {"open_w": {"W1": "1", "W2": "0"}, "ship": [{"key": ["W1", "C1"], "value": "20"}, {"key": ["W1", "C2"], "value": "25"}, {"key": ["W1", "C3"], "value": "15"}, {"key": ["W2", "C1"], "value": "0"}, {"key": ["W2", "C2"], "value": "0"}, {"key": ["W2", "C3"], "value": "0"}]}` (HiGHS `0.857 ms`).
- **`D07-VALID` (`MILP`):** objektif eksak **`1320`**, `decision = {"run": {"L1": "1", "L2": "1"}, "prod": {"L1": "40", "L2": "20"}}` (HiGHS `4.969 ms`).
- **`D08-VALID` (`MILP`):** objektif eksak **`1192`**, `decision = {"order": {"T1": "11", "T2": "0", "T3": "6"}, "open": {"T1": "1", "T2": "0", "T3": "1"}}`, `derived_observations = {"stock_end": {"T1": "8", "T2": "0", "T3": "0"}}` (HiGHS `12.804 ms`).
