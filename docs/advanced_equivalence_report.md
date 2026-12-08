# Laporan Pengujian Tahap 3 — Advanced Mathematical Equivalence & Auxiliary Projection (`E01–E18`)

Laporan ini mendokumentasikan pengujian sistematis kemampuan **MMVE + Z3 + HiGHS** membuktikan kesetaraan matematis di bawah proyeksi eksistensial:

$$F_{\text{PSIR}} = \{ x \mid \exists y : (x, y) \in F_{\text{MIR}} \}$$

mencakup variabel *slack*, rantai variabel bantu multi-tahap, konversi satuan, *variable splitting* non-unik, **ekuivalensi penuh V-representation vs H-representation polytope**, reformulasi *epigraph*, proyeksi biner dan integer tak-terbatas (`LIRA` QE), perangkap relaksasi *surrogate*, serta kontrol *fail-safe* batas kemampuan.

- **Skrip runner reproducible:** [`benchmarks/run_advanced_equivalence_test.py`](../benchmarks/run_advanced_equivalence_test.py)
- **Data mentah JSON:** [`benchmarks/results/advanced_equivalence_results.json`](../benchmarks/results/advanced_equivalence_results.json)
- **Automated regression test:** [`tests/test_advanced_equivalence.py`](../tests/test_advanced_equivalence.py)
- **Locked Reference PSIR SHA-256:** `d8bf066a8be29a62386888b533bdd238056aea038a8708b1e82c714aa7a34d60` (immutable di 18/18 kasus)

## 1. Ringkasan Metrik Evaluasi

| Metrik | Nilai Terukur | Keterangan |
|---|---:|---|
| Total Test Cases | `18` | `10` formulasi ekuivalen + `7` jebakan formulasi salah + `1` kontrol batas fail-safe |
| **True Acceptance (Formal Gate)** | **`10 / 10`** | Seluruh formulasi alternatif valid lulus `PASSED_FORMALLY_VERIFIED` |
| **End-to-End Verified Optimal (HiGHS + PSIR)** | **`10 / 10`** | Seluruhnya menghasilkan `A=40, B=20`, `reported_business_objective_exact = 2200000` |
| **True Rejection (Formal)** | **`7 / 7`** | Seluruh jebakan *auxiliary*/*polytope*/*epigraph*/*surrogate* ditolak secara formal |
| **Fail-Safe Boundary Control Blocked** | **`1 / 1`** | Mode `decision_mapping` belum didukung ditolak aman di `TRC-01` |
| **False Acceptance / False Rejection** | **`0 / 0`** | `FAR = 0.0%`, `FRR = 0.0%` |
| **Inconclusive (dilaporkan terpisah)** | **`0`** | `0.0%` pada cakupan teori yang didukung (`QF_LRA`, `LRA`, `QF_LIRA`, `LIRA`) |
| **Solver Gate Bypass Count** | **`0`** | `0` kasus ditolak pernah masuk solver |
| **Projection Strategies Teruji** | `direct_qf, finite_expansion, quantified_qe, triangular_witness` | 4 tier proyeksi aktif (tanpa perlu *declared witness* manual) |
| **Average Verification Runtime** | **`81.17 ms`** | Hangat ~`45–68 ms` termasuk Z3 `LRA`/`LIRA` quantifier elimination |

## 2. Tabel Hasil Lengkap (`E01–E18`)

| ID | Deskripsi Formulasi | Expected | Actual Gate | Strategi Proyeksi | Z3 Logic | `FRM-01` (S) | `FRM-02` (C) | `FRM-04` (Det) | `FRM-05` (Obj) | E2E Solution Verifier | Runtime | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---:|---|
| `E01` | Single slack variable 2A + B + s_mach == 100, s_mach >= 0 | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `triangular_witness` | `QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `600.2 ms` | **`PASS`** |
| `E02` | Full standard form (dual indexed slacks s[mach], s[lab] >= 0) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `triangular_witness` | `QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `55.7 ms` | **`PASS`** |
| `E03` | Multi-hop chained auxiliaries (u_mach -> s_mach) + auxiliary revenue objective | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `triangular_witness` | `QF_LRA` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `68.7 ms` | **`PASS`** |
| `E04` | Unit-scaled auxiliary conversion (hr -> min via 60 min/hr <= 6000 min) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `triangular_witness` | `QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `54.0 ms` | **`PASS`** |
| `E05` | Broken slack: missing nonnegativity s_mach in R (relaxes machine cap) | `REJECT` | `FAILED` | `triangular_witness` | `QF_LRA` | `FAILED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `blocked` | `52.8 ms` | **`PASS`** |
| `E06` | Broken slack: artificial upper bound 0 <= s_mach <= 50 (cuts feasible region) | `REJECT` | `FAILED` | `triangular_witness` | `QF_LRA` | `PASSED` | `FAILED` | `NOT_APPLICABLE` | `PASSED` | `blocked` | `42.4 ms` | **`PASS`** |
| `E07` | Non-unique variable split x[A] = y1 + y2 (y1, y2 >= 0) + split objective | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `quantified_qe` | `LRA, QF_LRA` | `PASSED` | `PASSED` | `PASSED` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `58.3 ms` | **`PASS`** |
| `E08` | Inequality-coupled auxiliary buffer 2A + B <= z <= 100, z >= 0 | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `quantified_qe` | `LRA, QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `48.3 ms` | **`PASS`** |
| `E09` | Exact V-representation conv{(0,0),(50,0),(40,20),(0,40)} (zero H-rep rows!) | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `quantified_qe` | `LRA, QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `56.8 ms` | **`PASS`** |
| `E10` | Broken V-representation missing vertex (0,40) (incomplete hull) | `REJECT` | `FAILED` | `triangular_witness` | `QF_LRA` | `PASSED` | `FAILED` | `NOT_APPLICABLE` | `PASSED` | `blocked` | `46.5 ms` | **`PASS`** |
| `E11` | Broken V-representation invalid vertex (50,20) (unsound hull) | `REJECT` | `FAILED` | `quantified_qe` | `LRA, QF_LRA` | `FAILED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `blocked` | `56.0 ms` | **`PASS`** |
| `E12` | Valid epigraph reformulation max t_epi s.t. t_epi <= 40000A + 30000B | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `quantified_qe` | `LRA, QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `52.3 ms` | **`PASS`** |
| `E13` | Non-deterministic auxiliary w in [0,1000] in deterministic objective | `REJECT` | `FAILED` | `quantified_qe` | `LRA, QF_LRA` | `PASSED` | `PASSED` | `FAILED` | `FAILED` | `blocked` | `51.2 ms` | **`PASS`** |
| `E14` | Broken epigraph: loose upper bound t_epi <= 40000A + 30000B + 50000 | `REJECT` | `FAILED` | `quantified_qe` | `LRA, QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `FAILED` | `blocked` | `49.0 ms` | **`PASS`** |
| `E15` | Binary auxiliary disjunction z in {0,1}: union(2A+B<=100, 2A+B<=80) == {2A+B<=100} | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `finite_expansion` | `QF_LRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `48.0 ms` | **`PASS`** |
| `E16` | Surrogate relaxation trap: replace 2 rows with summed row 3A + 3B <= 180 | `REJECT` | `FAILED` | `direct_qf` | `QF_LRA` | `FAILED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `blocked` | `48.1 ms` | **`PASS`** |
| `E17` | Unbounded integer auxiliary k_int >= 0 (2A+B <= 100 - 2*k_int) via LIRA QE | `ACCEPT` | `PASSED_FORMALLY_VERIFIED` | `quantified_qe` | `LIRA, QF_LIRA` | `PASSED` | `PASSED` | `NOT_APPLICABLE` | `PASSED` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `58.2 ms` | **`PASS`** |
| `E18` | Fail-safe control: unsupported decision_mapping mode ('affine_substitution') | `REJECT_BOUNDARY` | `FAILED` | `N/A (static)` | `N/A` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `blocked` | `14.5 ms` | **`PASS`** |

## 3. Bukti Counterexample pada Formulasi Extended yang Cacat (`7/7 Formal`)

- **`E05` (Broken slack: missing nonnegativity s_mach in R (relaxes machine cap)):**
  - `FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`): saksi Z3 `y = (A=101/2, B=0)`, `psir_feasible=False`, psir_violations=['2*A+B=101 > 100'].
- **`E06` (Broken slack: artificial upper bound 0 <= s_mach <= 50 (cuts feasible region)):**
  - `FRM-02` (`PO-COMP` — `candidate_rejects_allowed`): saksi Z3 `y = (A=0, B=0)`, `psir_feasible=True`, detail={'mir_violations': ['no_feasible_auxiliary_completion']}.
- **`E10` (Broken V-representation missing vertex (0,40) (incomplete hull)):**
  - `FRM-02` (`PO-COMP` — `candidate_rejects_allowed`): saksi Z3 `y = (A=0, B=25)`, `psir_feasible=True`, detail={'mir_violations': ['no_feasible_auxiliary_completion']}.
- **`E11` (Broken V-representation invalid vertex (50,20) (unsound hull)):**
  - `FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`): saksi Z3 `y = (A=5, B=38)`, `psir_feasible=False`, psir_violations=['A+2*B=81 > 80'].
- **`E13` (Non-deterministic auxiliary w in [0,1000] in deterministic objective):**
  - `FRM-04` (`PO-OBJ-DET` — `non_deterministic_objective_on_aux`): saksi Z3 `y = (A=0, B=0)`, `psir_feasible=True`, detail={'objective_y1': '1/2', 'objective_y2': '0'}.
- **`E14` (Broken epigraph: loose upper bound t_epi <= 40000A + 30000B + 50000):**
  - `FRM-05` (`PO-OBJ-EPI-BOUND` — `epigraph_bound_violated`): saksi Z3 `y = (A=0, B=0)`, `psir_feasible=True`, detail={'mir_objective': '1/2', 'psir_objective': '0'}.
- **`E16` (Surrogate relaxation trap: replace 2 rows with summed row 3A + 3B <= 180):**
  - `FRM-01` (`PO-SOUND` — `candidate_accepts_forbidden`): saksi Z3 `y = (A=0, B=81/2)`, `psir_feasible=False`, psir_violations=['A+2*B=81 > 80'].

## 4. Batas Kemampuan yang Teridentifikasi Secara Jujur (`E18`)

- **Didukung penuh & terbukti formal:** substitusi dan *extended formulation* apa pun selama koordinat keputusan bisnis `x` dipertahankan dan ditautkan melalui kendala kesamaan/pertidaksamaan (mis. *slack* `E01–E02`, rantai multi-tahap `E03`, konversi satuan `E04`, *variable split* `E07`, buffer pertidaksamaan `E08`, **V-representation convex hull `E09`**, *epigraph* `E12`, proyeksi biner `E15`, dan proyeksi integer tak-terbatas `LIRA` `E17`).
- **Belum didukung & gagal secara *fail-safe* (`E18`):** eliminasi total variabel bisnis `x` melalui mode `decision_mapping` transformasi afin langsung (`mode: "affine_substitution"` tanpa menyimpan `x` di MIR) saat ini ditolak secara deterministik pada `TRC-01` sebelum tahap formal dan **tidak pernah menghasilkan bukti formal keliru** maupun masuk ke solver. Penambahan mode `decision_mapping` transformasi afin menjadi kandidat riset alami pada **Tahap 4 (`Decision mapping & auxiliary variables`)**.
