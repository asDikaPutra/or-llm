# Laporan Pengujian Tahap 7 — Numerical Precision, Conditioning & Tolerance (`N01–N14`)

Tahap 7 mengaudit batas presisi antara **aritmetika rasional eksak** (`fractions.Fraction` pada MIR/PSIR + Z3 `QF_LRA`/`QF_LIRA`) dan **aritmetika *floating-point* IEEE-754** pada compiler deterministik ([`compiler.py`](../src/mmve/solver/compiler.py)), solver HiGHS, serta *Independent Solution Verifier* ([`verifier.py`](../src/mmve/solver/verifier.py)).

- **Runner reproducible:** [`benchmarks/run_numerical_precision_test.py`](../benchmarks/run_numerical_precision_test.py)
- **Data mentah JSON:** [`benchmarks/results/numerical_precision_results.json`](../benchmarks/results/numerical_precision_results.json)
- **Automated regression test:** [`tests/test_numerical_precision.py`](../tests/test_numerical_precision.py)

## 1. Ringkasan Metrik Evaluasi (`14/14 PASS`)

| Metrik | Hasil Terukur |
|---|---:|
| Total Kasus Uji (`N01–N14`) | `14` (`8` ekuivalen + `2` adversarial sub-toleransi + `4` audit numerik/Z3) |
| **Equivalent Verified End-to-End** | **`8 / 8`** (`100%`) |
| **Adversarial Sub-Tolerance Caught Pre-Solver** | **`2 / 2`** (`solver_invoked = false`) |
| **Numerical, Big-M Trickling & Z3 `Optimize()` Audits** | **`4 / 4`** (`100%`) |
| **False Acceptance / False Rejection / Inconclusive** | **`0 / 0 / 0`** (`0.0%`) |
| **Solver Gate Bypass Count** | **`0`** |
| **Average Formal Verification Runtime (`N01–N09`, `N13`)** | **`11.118 ms`** |

## 2. Hasil Lengkap Per Kasus (`N01–N14`)

| ID | Kategori & Pengujian Numerik | Gate | Quant Loss | Exact Feas | Solution Verifier | Objektif Eksak | Verdict |
|---|---|---|---:|---:|---|---|---|
| `N01` | Pecahan biner berulang (`1/3`, `1/7`, `10/11`) — audit kuantisasi & *exact snap* | `PASSED_FORMALLY_VERIFIED` | `True` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `130/11` | **`PASS`** |
| `N02` | Adversarial: drift RHS $10^{-9}$ (`100 -> 100 + 10^-9`, di bawah toleransi float!) | `FAILED` (`FRM-01`) | — | — | — *(blocked)* | — | **`PASS`** |
| `N03` | Adversarial: drift profit $10^{-10}$ (`40000 -> 40000 + 10^-10`) | `FAILED` (`FRM-05`, `FRM-06`) | — | — | — *(blocked)* | — | **`PASS`** |
| `N04` | Penskalaan penyebut prima (`1/7`, `1/13`, objektif $\times 3/13$, `preference_only`) | `PASSED_FORMALLY_VERIFIED` | `True` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `2200000` | **`PASS`** |
| `N05` | Rentang dinamis 10 orde ($10^{-5}$ s.d. $10^5$, $x_A=10^9, x_B=9/10$) | `PASSED_FORMALLY_VERIFIED` | `True` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `1090000` | **`PASS`** |
| `N06` | LP *ill-conditioned* hampir paralel ($\kappa \approx 4\times 10^5$, titik `(50, 50)`) | `PASSED_FORMALLY_VERIFIED` | `True` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `400001/2000` | **`PASS`** |
| `N07` | IP integer skala besar ($10^{12}$, tie-break `1000003` vs `999999`) | `PASSED_FORMALLY_VERIFIED` | `False` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `1000003000000` | **`PASS`** |
| `N08` | LP skala mikro ($x_A = 1/25000, x_B = 1/50000$) | `PASSED_FORMALLY_VERIFIED` | `True` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `11/50000` | **`PASS`** |
| `N09` | MILP Big-M besar ($M = 10^8$) ekuivalen dengan batas eksplisit $x \le 100$ | `PASSED_FORMALLY_VERIFIED` | `False` | `True` | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | `800` | **`PASS`** |
| `N10` | **Audit Big-M Integrality Trickling** ($y=5\times 10^{-8}, M=10^9, x=50$) | `REJECTED_SOLUTION_MISMATCH` | — | `False` | Lolos float `SOL-DOM`/`SOL-CON`, **ditolak `SOL-PSIR-RULES`**! | — | **`PASS`** |
| `N11` | **Audit Ambang Toleransi** (`primal_tol` $2\times 10^{-6}$, `integrality_tol` $2\times 10^{-5}$, `obj_tol` $0.05$) | `AUDIT_PASS` | — | — | `3/3` pelanggaran ditolak `REJECTED_SOLUTION_MISMATCH` | — | **`PASS`** |
| `N12` | **Audit Output Non-Finite** (`NaN` primal & `Inf` objective) | `AUDIT_PASS` | — | — | `2/2` ditolak aman tanpa *exception* | — | **`PASS`** |
| `N13` | **Batas Penyebut Prima $> 10^9$** ($1000000007\,x_A \le 1$) | `PASSED_FORMALLY_VERIFIED` | `False` | `False` (`10^9`) / `True` (`10^10`) | Fail-safe `REJECTED` pada batas default $10^9$; **tepat `1/1000000007` (Obj=`1`)** pada `max_denom=10^10` | `1` *(pada `10^10`)* | **`PASS`** |
| `N14` | **Differential Cross-Check Z3 `Optimize()` vs HiGHS** (`N01`, `N05`, `N06`, `N08`) | `AUDIT_PASS` | — | — | `4/4` cocok eksak hingga pembilang & penyebut (`130/11`, `1090000`, `400001/2000`, `11/50000`) | `4/4` exact | **`PASS`** |

## 3. Temuan Arsitektural Utama
1. **Keunggulan Bukti Rasional Eksak Z3 atas Toleransi Float (`N02`, `N03`)**: Pergeseran $10^{-9}$ pada RHS maupun $10^{-10}$ pada koefisien objektif berada jauh di bawah toleransi solver standar ($10^{-6}$), namun tetap ditolak formal oleh Z3 beserta *counterexample* rasional tervalidasi ulang.
2. **Proteksi terhadap Eksploitasi *Big-M Integrality Trickling* (`N10`)**: Nilai $y = 5\times 10^{-8}$ lolos uji toleransi float (`SOL-DOM` & `SOL-CON`), tetapi *exact integer snapping* ($y \to 0$) memaksa verifikasi ulang terhadap oracle eksak PSIR (`SOL-PSIR-RULES`), langsung menangkap pelanggaran aturan aktivasi dan menolak solusi palsu tersebut.
3. **Kejujuran Batas Rekonstruksi Rasional (`N13`)**: Untuk penyebut prima $1000000007 > 10^9$, batas default `rational_max_denominator = 10^9` membulatkan $x_A$ ke $1/10^9$ yang melanggar $1000000007\,x_A \le 1$; verifikator **fail-safe menolak** klaim kelayakan eksak daripada diam-diam meloloskannya, dan langsung mencapai rekonstruksi eksak `1/1000000007` (sisa `0`) begitu batas penyebut dinaikkan ke $10^{10}$.
