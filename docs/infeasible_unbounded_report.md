# Laporan Pengujian Tahap 6 — Infeasible, Vacuous, Singleton & Unbounded Problems (`IU01–IU16`)

Tahap 6 menguji perilaku **MMVE + Z3 + HiGHS + Independent Solution Verifier** pada rezim kelayakan dan keterbatasan ekstrem (*infeasibility*, *vacuous truth*, himpunan layak *singleton*, *unbounded objective*, serta kontradiksi solver vs bukti formal), seluruhnya memakai **Declarative PSIR** (`contract="declarative"`, nol oracle kustom).

### Penguatan Engine yang Ditambahkan pada Tahap 6
1. **Disambiguasi Otomatis HiGHS Presolve (`kUnboundedOrInfeasible`)** — [`solve_with_highs`](../src/mmve/solver/highs_adapter.py) & [`SolverOptions`](../src/mmve/solver/schemas.py): saat `presolve="on"` mengembalikan `kUnboundedOrInfeasible` pada IP/MILP tak-terbatas (mis. `IU10`, `IU11`), adapter otomatis menjalankan ulang dengan `presolve="off"` untuk membedakan secara eksak `UNBOUNDED` vs `INFEASIBLE` (dapat dimatikan dengan `disambiguate_unbounded_or_infeasible=False` untuk tetap melaporkan `UNBOUNDED_OR_INFEASIBLE_REPORTED` secara jujur).
2. **Cross-Check Status Solver vs Bukti Eksak Z3 (`DIAG-NONEMPTY`)** — [`verify_solution`](../src/mmve/solver/verifier.py) & [`verify_and_solve`](../src/mmve/solver/pipeline.py): menyilangkan `formal_feasible_region_empty` dari laporan Z3 ke verifikator solusi sehingga status `INFEASIBLE` saat Z3 membuktikan himpunan layak tak-kosong—atau `UNBOUNDED` saat Z3 membuktikan himpunan layak kosong—otomatis ditolak sebagai `REJECTED_SOLUTION_MISMATCH`.

- **Runner reproducible:** [`benchmarks/run_infeasible_unbounded_test.py`](../benchmarks/run_infeasible_unbounded_test.py)
- **Data mentah JSON:** [`benchmarks/results/infeasible_unbounded_results.json`](../benchmarks/results/infeasible_unbounded_results.json)
- **Automated regression test:** [`tests/test_infeasible_unbounded.py`](../tests/test_infeasible_unbounded.py)

## 1. Ringkasan Metrik Evaluasi (`16/16 PASS`)

| Metrik | Hasil Terukur |
|---|---:|
| Total Kasus Uji (`IU01–IU16`) | `16` (`10` ekuivalen E2E + `5` adversarial + `1` audit kontradiksi) |
| **Equivalent Verified End-to-End** | **`10 / 10`** (`100%`) |
| **Adversarial Rejected Formally Pre-Solver** | **`5 / 5`** (`solver_invoked = false`) |
| **Solver-vs-Z3 Contradiction Guard Audit (`IU16`)** | **`3 / 3` sub-checks PASS** |
| **False Acceptance / False Rejection / Inconclusive** | **`0 / 0 / 0`** (`0.0%`) |
| **Solver Gate Bypass Count** | **`0`** |
| **Average Formal Verification Runtime (`IU01–IU15`)** | **`11.317 ms`** |

## 2. Hasil Lengkap Per Kasus (`IU01–IU16`)

| ID | Rezim & Deskripsi Kasus | Gate | `Empty` | `Pref Vac` | Status HiGHS | Solution Verifier | Verdict |
|---|---|---|---:|---:|---|---|---|
| `IU01` | Mutually infeasible LP ($x_A+x_B \ge 100$ & $\le 50$) | `PASSED_FORMALLY_VERIFIED` *(+VACUITY_WARNING)* | `True` | `True` | `INFEASIBLE` | `VERIFIED_INFEASIBLE_REPORTED` | **`PASS`** |
| `IU02` | Integrality-gap infeasible IP ($2x_A+2x_B = 5$, relaksasi LP layak) | `PASSED_FORMALLY_VERIFIED` *(+VACUITY_WARNING)* | `True` | `True` | `INFEASIBLE` | `VERIFIED_INFEASIBLE_REPORTED` | **`PASS`** |
| `IU03` | Compile-time exact rational infeasible IP ($1/5 \le x_A \le 4/5, x_A \in \mathbb{Z}$) | `PASSED_FORMALLY_VERIFIED` *(+VACUITY_WARNING)* | `True` | `True` | `INFEASIBLE` *(compile-time)* | `VERIFIED_INFEASIBLE_REPORTED` | **`PASS`** |
| `IU04` | Adversarial: PSIR layak, MIR over-constrained infeasible ($x_A \ge 200$) | `FAILED` (`FRM-02`) | `True` | `True` | — *(blocked)* | — | **`PASS`** |
| `IU05` | Adversarial: PSIR infeasible, LLM diam-diam melonggarkan MIR jadi layak | `FAILED` (`FRM-01`) | `True` | `True` | — *(blocked)* | — | **`PASS`** |
| `IU06` | Vacuous objective trap: keduanya infeasible + objektif terbalik (`min` vs `max`) | `PASSED_FORMALLY_VERIFIED` *(+VACUITY_WARNING)* | `True` | `True` | `INFEASIBLE` | `VERIFIED_INFEASIBLE_REPORTED` | **`PASS`** |
| `IU07` | Singleton feasible region ($\|F\|=1$, titik tunggal `(40, 20)`) | `PASSED_FORMALLY_VERIFIED` *(+VACUITY_WARNING)* | `False` | `True` | `OPTIMAL` (`2200000`) | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | **`PASS`** |
| `IU08` | Singleton $\|F\|=1$ dengan objektif digeser `+100000` (`require_reported_value=True`) | `FAILED` (`FRM-06`; `FRM-05` vakum) | `False` | `True` | — *(blocked)* | — | **`PASS`** |
| `IU09` | Genuinely unbounded LP ($x_A - x_B \le 10$, max profit) | `PASSED_FORMALLY_VERIFIED` | `False` | `False` | `UNBOUNDED` | `UNBOUNDED_REPORTED` | **`PASS`** |
| `IU10` | Genuinely unbounded IP ($x_A \in \mathbb{Z}_{\ge 0}$, max $10x_A$) | `PASSED_FORMALLY_VERIFIED` | `False` | `False` | `UNBOUNDED` *(disambiguated)* | `UNBOUNDED_REPORTED` | **`PASS`** |
| `IU11` | Genuinely unbounded MILP ($x_A \ge 0, y_S \in \{0,1\}$, max $x_A+5y_S$) | `PASSED_FORMALLY_VERIFIED` | `False` | `False` | `UNBOUNDED` *(disambiguated)* | `UNBOUNDED_REPORTED` | **`PASS`** |
| `IU12` | Polyhedron tak-terbatas ($x_A+x_B \ge 60$) dengan optimum **terhingga** (`min` = `1800000`) | `PASSED_FORMALLY_VERIFIED` | `False` | `False` | `OPTIMAL` (`1800000`) | `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` | **`PASS`** |
| `IU13` | Adversarial: PSIR terbatas, MIR menghapus semua kapasitas sehingga unbounded | `FAILED` (`FRM-01`) | `False` | `False` | — *(blocked)* | — | **`PASS`** |
| `IU14` | Adversarial: PSIR tak-terbatas, MIR diam-diam menambah batas buatan $x_A \le 100$ | `FAILED` (`FRM-02`) | `False` | `False` | — *(blocked)* | — | **`PASS`** |
| `IU15` | Infeasible IP dengan relaksasi LP tak-terbatas ($2x_B = 1, x_A \ge 0, x \in \mathbb{Z}$) | `PASSED_FORMALLY_VERIFIED` *(+VACUITY_WARNING)* | `True` | `True` | `INFEASIBLE` | `VERIFIED_INFEASIBLE_REPORTED` | **`PASS`** |
| `IU16` | Audit fault-injection guard kontradiksi Z3 vs Solver + raw presolve honesty | `AUDIT_PASS` | — | — | `3/3` checks | `REJECTED` / `UNBOUNDED_OR_INFEASIBLE_REPORTED` | **`PASS`** |
