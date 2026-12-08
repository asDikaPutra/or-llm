# Laporan Pengujian Adversarial — Mathematical Model Verification Engine (MMVE)

Laporan ini mendokumentasikan hasil **Adversarial Mathematical Model Verification Test (`M01–M20`)** menggunakan implementasi **MMVE + Z3 (`z3-solver`) + HiGHS (`highspy`)** yang sebenarnya — tanpa *mock*, tanpa penilai LLM, tanpa *automatic repair*, tanpa perubahan implementasi engine, dan tanpa mutasi pada PSIR referensi.

- **Skrip runner reproducible:** [`benchmarks/run_adversarial_verification_test.py`](../benchmarks/run_adversarial_verification_test.py)
- **Artefak data mentah JSON:** [`benchmarks/results/adversarial_verification_results.json`](../benchmarks/results/adversarial_verification_results.json)
- **Automated regression test:** [`tests/test_adversarial_verification.py`](../tests/test_adversarial_verification.py)

## 1. Reference Problem & Kunci Integritas PSIR

| Parameter | Nilai Referensi |
|---|---|
| Kontrak PSIR | `declarative` (`problem_spec_version: 0.1.0`, `mode: fixed_instance`) |
| Variabel keputusan | `qty["A"]`, `qty["B"]` kontinu (`real`), nonnegatif (`>= 0`) |
| Objektif | `max 40000 * A + 30000 * B` (satuan `idr`) |
| Kendala mesin | `2 * A + 1 * B <= 100` (satuan `hr`) |
| Kendala tenaga kerja | `1 * A + 2 * B <= 80` (satuan `hr`) |
| Solusi optimal acuan (HiGHS terverifikasi pada `M01`) | `A = 40`, `B = 20`, `Objective = 2.200.000` (`exact_rational_feasible = true`) |
| **Locked PSIR SHA-256** | `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60` |
| **Immutability PSIR SHA-256 di 20/20 kasus** | **`True`** (identik 100%) |

## 2. Ringkasan Metrik Evaluasi

| Metrik | Nilai Terukur | Keterangan |
|---|---:|---|
| Total Test Cases | `20` | `7` ekuivalen (`M01, M13–M18`) + `13` cacat (`M02–M12, M19–M20`) |
| **True Acceptance** | **`7 / 7`** | Seluruh model ekuivalen lulus `PASSED_FORMALLY_VERIFIED` |
| **True Rejection** | **`13 / 13`** | Seluruh model salah ditolak secara formal (`FAILED`) |
| **False Acceptance** | **`0`** | `0` model salah lolos gate |
| **False Rejection** | **`0`** | `0` model ekuivalen ditolak gate |
| **Inconclusive (terpisah)** | **`0`** (`equiv=0`, `faulty=0`) | Dilaporkan terpisah; tidak pernah dihitung sebagai rejection/pass |
| **Inconclusive Rate** | **`0.0%`** | `0 / 20` |
| **False Acceptance Rate (FAR)** | **`0.0%`** | `0 / 13` |
| **False Rejection Rate (FRR)** | **`0.0%`** | `0 / 7` |
| **Mutation Score** | **`100.0%`** | `13 / 13` mutasi salah tertangkap oleh bukti formal Z3 |
| **Counterexample Validity Rate** | **`100.0%`** | **`14 / 14`** counterexample tervalidasi eksak oleh evaluator independen (`fractions.Fraction`) |
| **Solver Gate Bypass Count** | **`0`** | `0` model ditolak pernah mengeksekusi solver HiGHS |
| **Average Verification Runtime** | **`62.04 ms`** | Median hangat ~`39–41 ms`; kasus pertama `M01` mencakup *cold-start* subproses Z3 |

## 3. Tabel Hasil Lengkap Per Test Case (`M01–M20`)

Seluruh 20 kasus berbagi `PSIR SHA-256 = d8bf066a8be29a62...` (hash penuh terverifikasi identik pada setiap baris di JSON artefak) dan lulus `MIR Schema (STR-01) = PASSED` serta seluruh aturan statis/dimensional sehingga **20/20 kasus mencapai tahap verifikasi formal Z3**.

| ID | Mutasi Matematis | Expected | Actual Gate | STR-01 | Soundness (`FRM-01`) | Completeness (`FRM-02`) | Obj. Pref (`FRM-05`) | Vacuity (`FRM-07`) | Z3 Logic | SMT Results (`S / C / P / V / Vac`) | Runtime | Solver Invoked | CE Valid | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---:|---|---|---|
| `M01` | Model asli tanpa perubahan | ACCEPT | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `510.0 ms` | `true` | N/A | **`PASS`** |
| `M02` | Hapus constraint tenaga kerja | REJECT (soundness) | `FAILED` | `PASSED` | `FAILED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `SAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `39.4 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M03` | Ubah kapasitas mesin menjadi 120 | REJECT (soundness) | `FAILED` | `PASSED` | `FAILED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `SAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `42.0 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M04` | Ubah kapasitas mesin menjadi 80 | REJECT (completeness) | `FAILED` | `PASSED` | `PASSED` | `FAILED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `39.4 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M05` | Balik operator kapasitas mesin dari <= menjadi >= | REJECT (soundness, completeness) | `FAILED` | `PASSED` | `FAILED` | `FAILED` | `PASSED` | PASSED | `QF_LRA` | `SAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `28.2 ms` | `false` | VALID (2/2) | **`PASS`** |
| `M06` | Ubah domain real menjadi integer | REJECT (completeness) | `FAILED` | `PASSED` | `PASSED` | `FAILED` | `PASSED` | PASSED | `QF_LIRA` | `UNSAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `35.5 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M07` | Ubah objective maximization menjadi minimization | REJECT (objective_preference) | `FAILED` | `PASSED` | `PASSED` | `PASSED` | `FAILED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `SAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `40.5 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M08` | Tukar koefisien keuntungan A dan B | REJECT (objective_preference) | `FAILED` | `PASSED` | `PASSED` | `PASSED` | `FAILED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `SAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `41.2 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M09` | Hapus seluruh nonnegative bounds | REJECT (soundness) | `FAILED` | `PASSED` | `FAILED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `SAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `27.9 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M10` | Tambahkan constraint A <= 30 | REJECT (completeness) | `FAILED` | `PASSED` | `PASSED` | `FAILED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `40.6 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M11` | Tambahkan constraint A + B <= 59 | REJECT (completeness) | `FAILED` | `PASSED` | `PASSED` | `FAILED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `41.6 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M12` | Ubah objective menjadi konstanta nol (unit idr valid) | REJECT (objective_preference) | `FAILED` | `PASSED` | `PASSED` | `PASSED` | `FAILED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `SAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `38.8 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M13` | Kalikan kedua sisi constraint mesin dengan 2 | ACCEPT (equivalent) | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `42.6 ms` | `true` | N/A | **`PASS`** |
| `M14` | Tambahkan constraint redundan A <= 100 | ACCEPT (equivalent) | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `40.0 ms` | `true` | N/A | **`PASS`** |
| `M15` | Tukar urutan seluruh constraint | ACCEPT (equivalent) | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `38.8 ms` | `true` | N/A | **`PASS`** |
| `M16` | Tambahkan constraint redundan A + B <= 60 | ACCEPT (equivalent) | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `41.3 ms` | `true` | N/A | **`PASS`** |
| `M17` | Kalikan objective function dengan konstanta positif 2 | ACCEPT (objective_preference_equivalent) | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `40.6 ms` | `true` | N/A | **`PASS`** |
| `M18` | Tambahkan konstanta Rp100.000 pada objective | ACCEPT (objective_preference_equivalent) | `PASSED_FORMALLY_VERIFIED` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `UNSAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `41.3 ms` | `true` | N/A | **`PASS`** |
| `M19` | Tambahkan constraint A >= 200 sehingga model infeasible | REJECT (completeness) | `FAILED` | `PASSED` | `PASSED` | `FAILED` | `PASSED` | PASSED (**EMPTY/VACUOUS**) | `QF_LRA` | `UNSAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=UNSAT, two_pts=UNSAT` | `29.3 ms` | `false` | VALID (1/1) | **`PASS`** |
| `M20` | Ubah koefisien kebutuhan mesin A dari 2 menjadi 3 | REJECT (completeness) | `FAILED` | `PASSED` | `PASSED` | `FAILED` | `PASSED` | PASSED | `QF_LRA` | `UNSAT` / `SAT` / `UNSAT` / `N/A` / `nonempty=SAT, two_pts=SAT` | `41.8 ms` | `false` | VALID (1/1) | **`PASS`** |

## 4. Bukti Matematis & Validasi Independen Counterexample Z3 (`14/14 Valid`)

Setiap *counterexample* dari Z3 diuji ulang secara independen menggunakan aritmetika rasional eksak (`fractions.Fraction`) yang terpisah total dari encoder SMT dan evaluator MIR MMVE.

### `M02` — Hapus constraint tenaga kerja
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-SOUND` (Soundness Failure — `SAT`):** saksi Z3 `y = (A=0, B=81/2)` -> evaluator independen membuktikan **`MIR feasible = True`**, **`PSIR feasible = False`**, melanggar PSIR: `A+2*B=81 > 80` -> **Validasi: `VALID`**.

### `M03` — Ubah kapasitas mesin menjadi 120
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-SOUND` (Soundness Failure — `SAT`):** saksi Z3 `y = (A=122/3, B=59/3)` -> evaluator independen membuktikan **`MIR feasible = True`**, **`PSIR feasible = False`**, melanggar PSIR: `2*A+B=101 > 100` -> **Validasi: `VALID`**.

### `M04` — Ubah kapasitas mesin menjadi 80
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=82/3, B=79/3)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `2*A+B=81 > 80` -> **Validasi: `VALID`**.

### `M05` — Balik operator kapasitas mesin dari <= menjadi >=
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-SOUND` (Soundness Failure — `SAT`):** saksi Z3 `y = (A=122/3, B=59/3)` -> evaluator independen membuktikan **`MIR feasible = True`**, **`PSIR feasible = False`**, melanggar PSIR: `2*A+B=101 > 100` -> **Validasi: `VALID`**.
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=0, B=0)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `2*A+B=0 < 100` -> **Validasi: `VALID`**.

### `M06` — Ubah domain real menjadi integer
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LIRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=0, B=3/2)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `x[B]=3/2 not integer` -> **Validasi: `VALID`**.

### `M07` — Ubah objective maximization menjadi minimization
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-OBJ-PREF` (Objective Preference Failure — `SAT`):** pasangan saksi Z3 `y1 = (A=0, B=1/30000)` dan `y2 = (A=0, B=0)` -> keduanya feasible di PSIR & MIR (`True`), objektif PSIR = `(1, 0)` (`left_better`), objektif MIR = `(1, 0)` (`right_better`) -> **Validasi: `VALID`**.

### `M08` — Tukar koefisien keuntungan A dan B
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-OBJ-PREF` (Objective Preference Failure — `SAT`):** pasangan saksi Z3 `y1 = (A=0, B=1/35000)` dan `y2 = (A=3/140000, B=0)` -> keduanya feasible di PSIR & MIR (`True`), objektif PSIR = `(6/7, 6/7)` (`tie`), objektif MIR = `(8/7, 9/14)` (`left_better`) -> **Validasi: `VALID`**.

### `M09` — Hapus seluruh nonnegative bounds
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-SOUND` (Soundness Failure — `SAT`):** saksi Z3 `y = (A=-1, B=0)` -> evaluator independen membuktikan **`MIR feasible = True`**, **`PSIR feasible = False`**, melanggar PSIR: `A=-1 < 0` -> **Validasi: `VALID`**.

### `M10` — Tambahkan constraint A <= 30
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=31, B=0)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `A=31 > 30` -> **Validasi: `VALID`**.

### `M11` — Tambahkan constraint A + B <= 59
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=40, B=20)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `A+B=60 > 59` -> **Validasi: `VALID`**.

### `M12` — Ubah objective menjadi konstanta nol (unit idr valid)
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-OBJ-PREF` (Objective Preference Failure — `SAT`):** pasangan saksi Z3 `y1 = (A=0, B=1/60000)` dan `y2 = (A=0, B=0)` -> keduanya feasible di PSIR & MIR (`True`), objektif PSIR = `(1/2, 0)` (`left_better`), objektif MIR = `(0, 0)` (`tie`) -> **Validasi: `VALID`**.

### `M19` — Tambahkan constraint A >= 200 sehingga model infeasible
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=0, B=0)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `A=0 < 200` -> **Validasi: `VALID`**.
- **Diagnostik Vacuity (`FRM-07 / DIAG-VAC`):** `nonempty=UNSAT`, `two_pts=UNSAT` (`feasible_region_empty = True`, `preference_vacuous = True`). Meskipun `PO-SOUND` dan `PO-OBJ-PREF` bernilai `UNSAT` secara *vacuous* pada daerah feasible kosong, `PO-COMP` menangkap ketidaklengkapan dengan saksi `y = (A=0, B=0)` dan `DIAG-VAC` secara transparan menandai kekosongan ruang solusi.

### `M20` — Ubah koefisien kebutuhan mesin A dari 2 menjadi 3
- **PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`
- **Z3 Logic:** `QF_LRA` · **Gate Decision:** `FAILED` · **Solver Invoked:** `false`
- **`PO-COMP` (Completeness Failure — `SAT`):** saksi Z3 `y = (A=40, B=20)` -> evaluator independen membuktikan **`PSIR feasible = True`**, **`MIR feasible = False`**, melanggar MIR: `3*A+B=140 > 100` -> **Validasi: `VALID`**.

## 5. Kontrak Tiga-Konsep Objektif (`M17` & `M18`): Preference Equivalence, Value Equivalence, & Business Reporting

Untuk menghilangkan inkonsistensi antara Formal Gate dan Independent Solution Verifier, MMVE memisahkan secara eksplisit tiga konsep di [`SolutionVerificationReport`](../src/mmve/solver/schemas.py) dan [`verify_solution`](../src/mmve/solver/verifier.py):

1. **Objective Preference Equivalence (`FRM-05 / PO-OBJ-PREF`):** selalu wajib di Formal Gate ($\arg\max_x g(x) = \arg\max_x f(x)$).
2. **Objective Value Equivalence (`FRM-06 / PO-OBJ-VAL` & `SOL-PSIR-OBJ`):** wajib **hanya** saat kontrak PSIR mengaktifkan `require_reported_value: true` (`objective_contract="value_equivalent"`), menggunakan konvensi seragam $\kappa \cdot J_{\text{MIR}}(x) = J_{\text{PSIR}}(x)$ di seluruh modul (formal, behavioral, dan solution verifier). Bila gagal, model **ditolak di Formal Gate sebelum solver berjalan**.
3. **Business Reporting Correctness (`reported_business_objective_exact`):** nilai bisnis yang dilaporkan ke pengguna **selalu dihitung ulang dari evaluator eksak PSIR** (`recomputed_psir_objective_exact`), terpisah dari nilai objektif mentah solver (`solver_objective` / `recomputed_mir_objective_exact`).

### Hasil Uji Dua Kontrak atas `M01`, `M17`, dan `M18`

| Skenario & Kontrak | Gate Formal (`FRM-05` / `FRM-06`) | Solver Invoked | Keputusan Optimal | Raw MIR Obj. | `reported_business_objective_exact` | `objective_value_matches_mir` | Status Akhir End-to-End |
|---|---|---|---:|---:|---:|---|---|
| `M01` (`preference_only`) | `PASSED` (`P` / `N/A`) | `true` | `A=40, B=20` | `2200000` | **`2200000`** | `True` | **`VERIFIED_OPTIMAL_WITHIN_TOLERANCE`** |
| `M17` (`2x`, `preference_only`) | `PASSED` (`P` / `N/A`) | `true` | `A=40, B=20` | `4400000` | **`2200000`** | `False` | **`VERIFIED_OPTIMAL_WITHIN_TOLERANCE`** |
| `M18` (`+100k`, `preference_only`) | `PASSED` (`P` / `N/A`) | `true` | `A=40, B=20` | `2300000` | **`2200000`** | `False` | **`VERIFIED_OPTIMAL_WITHIN_TOLERANCE`** |
| `M17` (`2x`, `value_equivalent`, $\kappa=1$) | **`FAILED`** (`P` / **`F`**) | **`false`** | — (diblokir) | — | — | — | **Ditolak sebelum solver** |
| `M18` (`+100k`, `value_equivalent`, $\kappa=1$) | **`FAILED`** (`P` / **`F`**) | **`false`** | — (diblokir) | — | — | — | **Ditolak sebelum solver** |
| `M17` (`2x`, `value_equivalent`, $\kappa=1/2$) | `PASSED` (`P` / `P`) | `true` | `A=40, B=20` | `4400000` | **`2200000`** | `True` | **`VERIFIED_OPTIMAL_WITHIN_TOLERANCE`** |

## 6. Verifikasi Acceptance Criteria

- [x] Tidak ada model salah yang diterima (`False Acceptance = 0`, `FAR = 0.0%`).
- [x] Seluruh model ekuivalen yang didukung kontrak diterima baik di Formal Gate maupun end-to-end (`True Acceptance = 7/7`, `FRR = 0.0%`).
- [x] Tidak ada eksekusi solver untuk model yang ditolak — termasuk `M17`/`M18` saat kontrak `value_equivalent` aktif (`Solver Gate Bypass Count = 0`).
- [x] Seluruh counterexample valid secara independen (`14/14 = 100.0%`).
- [x] PSIR SHA-256 tidak pernah berubah (`d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60`).
- [x] Tidak ada *automatic repair*, tidak ada *mock*, dan tidak ada LLM judge.
- [x] Tidak ada hasil `INCONCLUSIVE` pada seluruh 20 test case dalam teori yang didukung (`QF_LRA` & `QF_LIRA`, `Inconclusive Rate = 0.0%`).
