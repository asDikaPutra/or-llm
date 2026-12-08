# Laporan Pengujian Tahap 12 — Scalability, Latency Profiling & Bottleneck Analysis (`S01–S12`)

Tahap 12 memprofilkan latensi nyata *end-to-end* **MMVE + Z3 + HiGHS + Independent Solution Verifier** pada 5 keluarga penskalaan hingga **100 variabel kontinu LP** (2.500 nonzero), **50 variabel biner Knapsack IP** (100 variabel biner di dalam `PO-OBJ-PREF`), **24 periode Lot-Sizing MILP** (72 variabel + 24 rekurensi `prev_obs`), **perbandingan `triangular_witness` vs `quantified_qe`**, serta **jaringan transportasi 2D $8\times 10$ (80 arc `sparse_tuple`)**.

- **Runner reproducible:** [`benchmarks/run_scalability_benchmark.py`](../benchmarks/run_scalability_benchmark.py)
- **Data mentah JSON:** [`benchmarks/results/scalability_results.json`](../benchmarks/results/scalability_results.json)
- **Automated regression test:** [`tests/test_scalability.py`](../tests/test_scalability.py)

## 1. Optimasi Bottleneck Nyata yang Ditemukan Saat Profiling

Profiling awal pada `S04` (LP padat $100 \times 25$, 2.500 nonzero) mengungkap temuan arsitektural penting: **Z3 formal verification hanya membutuhkan `112 ms` dan HiGHS `5 ms`, sedangkan lapisan Python `pre_formal` memakan `17,3 detik` (`99,3%` total waktu)**. Tiga optimasi presisi diterapkan tanpa mengubah semantik verifikasi:

1. **Eliminasi $O(N^2 \log N)$ pada instansiasi `sum` MIR** ([`analyzer.py`](../src/mmve/mir/analyzer.py)): akumulasi koefisien ke `dict` lokal dan satu panggilan `AffineExpr.from_parts()` di akhir loop ($O(N \log N)$).
2. **Cache parsing rasional eksak** ([`types.py`](../src/mmve/types.py)): `@lru_cache(maxsize=8192)` pada `_parse_rational_str` (aman untuk input non-string).
3. **Pembatasan *generic single-axis boundary probes* ke $O(1)$ saat $N > 12$** ([`behavioral.py`](../src/mmve/testing/behavioral.py)): untuk $N \le 12$ tetap 100% identik; untuk $N > 12$ memilih 12 label representatif berjarak merata + vektor padat all-`1`/all-`(-1)`/all-`1/2`, karena Z3 tetap membuktikan seluruh $N$ variabel secara universal.

| Kasus | Sebelum Optimasi (`total_e2e_ms`) | Sesudah Optimasi (`total_e2e_ms`) | Percepatan |
|---|---:|---:|---:|
| `S04` (`100v/25c` Dense LP) | `18.337,0 ms` | **`4.113,9 ms`** | **`4,46x`** (`pre_formal`: **`5,39x`**) |
| `S04-MUT` (`100v/25c` 1-coeff mutant) | `17.259,1 ms` | **`3.377,1 ms`** | **`5,11x`** |
| `S03` (`50v/20c` Dense LP) | `4.539,0 ms` | **`1.657,3 ms`** | **`2,74x`** |
| `S07` (`50`-bin Knapsack IP) | `544,4 ms` | **`270,2 ms`** | **`2,01x`** |

## 2. Profil Latensi Lengkap Per Tahap (`14/14 PASS`)

| ID | Kelas | Dimensi | Strategi `PO-COMP` | `Pre-Formal` | `Formal Z3` (`PREF` / `COMP`) | `HiGHS` | `Total E2E` | Gate & Status |
|---|---|---:|---|---:|---:|---:|---:|---|
| `S01` | LP | `10v / 5c` | `direct_qf` | `603,0 ms` | `174,8 ms` (`2,7` / `1,8`) | `1,9 ms` | `808,4 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S02` | LP | `25v / 10c` | `direct_qf` | `346,8 ms` | `33,9 ms` (`5,6` / `3,3`) | `1,5 ms` | `469,8 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S03` | LP | `50v / 20c` | `direct_qf` | `1.287,9 ms` | `60,9 ms` (`12,5` / `5,8`) | `2,4 ms` | `1.657,3 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S04` | LP | `100v / 25c` | `direct_qf` | `3.212,6 ms` | **`112,3 ms`** (`25,3` / `10,6`) | `5,4 ms` | `4.113,9 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S04-MUT` | LP | `100v / 25c` | `direct_qf` | `3.269,7 ms` | **`107,4 ms`** (`22,2` / `14,2`) | `0,0 ms` | `3.377,1 ms` | **`FAILED`** *(blocked pre-solver)* |
| `S05` | IP | `10v / 1c` | `direct_qf` | `46,6 ms` | `12,3 ms` (`2,0` / `1,5`) | `10,0 ms` | `82,9 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S06` | IP | `25v / 1c` | `direct_qf` | `91,1 ms` | `19,1 ms` (`2,7` / `2,0`) | `13,0 ms` | `154,4 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S07` | IP | `50v / 1c` | `direct_qf` | `180,8 ms` | **`40,9 ms`** (`5,3` / `5,2`) | `8,3 ms` | `270,2 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S08` | MILP | `18v / 12c` ($T=6$) | `triangular_witness` | `96,6 ms` | `28,5 ms` (`4,9` / `1,9`) | `9,5 ms` | `180,2 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S09` | MILP | `36v / 24c` ($T=12$) | `triangular_witness` | `155,4 ms` | `44,5 ms` (`8,9` / `2,7`) | `39,0 ms` | `318,2 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S10` | MILP | `72v / 48c` ($T=24$) | `triangular_witness` | `323,6 ms` | **`102,4 ms`** (`24,2` / `5,6`) | `49,5 ms` | `609,2 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S11-WIT` | LP | `18v / 6c` (6 slacks) | `triangular_witness` | `260,5 ms` | `18,8 ms` (`3,2` / **`3,0`**) | `1,2 ms` | `320,3 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S11-QE` | LP | `10v / 8c` (4 buffers) | `quantified_qe` | `54,1 ms` | `22,4 ms` (`2,8` / **`8,6`**) | `1,3 ms` | `102,1 ms` | `PASSED` + `VERIFIED_OPTIMAL` |
| `S12` | LP | `80v / 18c` ($8\times 10$) | `direct_qf` | `161,2 ms` | **`28,0 ms`** (`5,4` / `3,5`) | `2,0 ms` | `242,7 ms` | `PASSED` + `VERIFIED_OPTIMAL` |

## 3. Analisis Skalabilitas & Bottleneck

1. **Z3 `QF_LRA`/`QF_LIRA` berskala sub-200 ms hingga 100 variabel**: seluruh 7 *proof obligations* Z3 selesai dalam `112,3 ms` pada LP padat 100 variabel (2.500 nonzero), `40,9 ms` pada 50-item Knapsack IP (100 variabel biner pada `PO-OBJ-PREF`), `102,4 ms` pada 24-periode Lot-Sizing MILP (72 variabel), dan `28,0 ms` pada jaringan transportasi 80 arc.
2. **Deteksi mutasi tunggal pada matriks besar (`S04-MUT`)**: satu koefisien yang diubah di antara 2.500 nonzero tetap tertangkap formal oleh Z3 beserta *counterexample* tervalidasi ulang dalam `107,4 ms` (`solver_invoked = false`).
3. **Nilai strategis `triangular_witness` vs `quantified_qe` (`S11-WIT` vs `S11-QE`)**: pada `PO-COMP`, eliminasi saksi segitiga (`12` variabel + `6` slack, `QF_LRA`) selesai dalam `3,04 ms`, sedangkan `quantified_qe` (`LRA`) pada masalah **2x lebih kecil** (`6` variabel + `4` buffer) sudah memakan `8,63 ms` (`2,84x` lebih lambat). Ini memvalidasi keputusan arsitektur MMVE memprioritaskan reduksi bebas kuantifier.
4. **Bottleneck tersisa untuk skala $N > 100$**: porsi terbesar waktu E2E pada LP padat saat ini bukan Z3 (`2,7%`) atau HiGHS (`0,1%`), melainkan evaluasi ulang AST JSON/validasi skema Python pada `pre_formal` (`78%`, termasuk 2x re-analisis penuh di `BEH-04`). Untuk beban skala besar di produksi, menonaktifkan sampling behavioral redundan saat bukti formal aktif atau mengkompilasi AST PSIR deklaratif satu kali akan memangkas latensi lebih jauh.
