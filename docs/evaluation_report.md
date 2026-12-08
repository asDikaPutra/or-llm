# Laporan Evaluasi MMVE — Fase 7

Evaluasi Fase 7 · 7 Desember 2026 *(diperbarui pasca-perbaikan worker Z3 persisten & `BEH-03`)*

Laporan ini menyajikan hasil evaluasi empiris dan *reproducible* atas library [`mmve 0.1.0`](../src/mmve/__init__.py) tanpa LLM, berdasarkan [strategi pengujian dan metrik Fase 5](test_strategy.md) serta [formalisasi kebenaran Fase 4](mathematical_correctness.md). Seluruh angka di bawah ini diambil langsung dari artefak hasil terukur [benchmarks/results/phase7_results.json](../benchmarks/results/phase7_results.json).

---

## 1. Lingkungan dan Reproduksibilitas

- **Perintah reproduksi:**
  ```bash
  python3 benchmarks/run_evaluation.py --output benchmarks/results/phase7_results.json
  pytest tests/test_benchmark_suite.py -v
  ```
- **Lingkungan eksekusi:** Python `3.12.16`, `z3-solver` (`5.5.0`), Linux x86_64 (`glibc 2.39`), *seeded property samples* = `40` (`seed = 0`).
- **Definisi suite:** [benchmarks/suite.py](../benchmarks/suite.py) dan runner [benchmarks/run_evaluation.py](../benchmarks/run_evaluation.py).

---

## 2. Target Pra-Evaluasi dan Ringkasan Hasil

Target ditetapkan sebelum evaluasi sesuai *acceptance gate* [ROADMAP.md](../ROADMAP.md#fase-7--engine-evaluation). Mutan ekuivalen (`equivalent_control`) dipisahkan secara ketat dari penyebut mutan cacat (`fault_injected`) dan digunakan untuk menguji *False Rejection Rate*.

| Metrik | Target pra-evaluasi | Hasil awal | Hasil setelah perbaikan | Status |
| --- | --- | --- | --- | --- |
| **False Acceptance Rate (FAR)** *(mutan cacat lulus `PASSED_FORMALLY_VERIFIED`)* | $\le 0{,}0\%$ | `0,0%` (0/22) | **`0,0%`** (0 / 22) | **Terpenuhi** |
| **False Rejection Rate (FRR)** *(baseline valid + kontrol ekuivalen ditolak `FAILED`)* | $\le 0{,}0\%$ | `0,0%` (0/17) | **`0,0%`** (0 / 17) | **Terpenuhi** |
| **Mutation Detection Rate — Full MMVE** *(Static + Behavioral + Formal SMT)* | $\ge 100{,}0\%$ | `100,0%` (22/22) | **`100,0%`** (22 / 22) | **Terpenuhi** |
| **Mutation Detection Rate — Behavioral + Static saja** *(pembanding tanpa SMT)* | *Pembanding diagnostik* | `72,7%` (16/22) | **`90,9%`** (20 / 22) | *Naik +18,2%; 2 bug tetap hanya tertangkap SMT* |
| **Inconclusive Rate — Kasus didukung & terkonfirmasi** | $\le 0{,}0\%$ | `0,0%` (0/39) | **`0,0%`** (0 / 39) | **Terpenuhi** |
| **Inconclusive Rate — Kontrol `INCONCLUSIVE`** *(draft, unsupported, timeout, mismatch)* | $\ge 100{,}0\%$ | `100,0%` (5/5) | **`100,0%`** (5 / 5) | **Terpenuhi** |
| **Proof Coverage** *(kewajiban formal terputuskan dalam batas sumber daya)* | $\ge 100{,}0\%$ | `100,0%` (168/168) | **`100,0%`** (168 / 168) | **Terpenuhi** |
| **Runtime Full MMVE (median / p95 / max)** | — | `3.061 / 4.154 / 5.050 ms` | **`45,3 / 95,4 / 945,4 ms`** *(max = cold start pertama)* | **67,6× lebih cepat (median)** |

### Perbaikan yang diterapkan dari temuan evaluasi awal

1. **Subproses Z3 terisolasi persisten bersama (`get_default_z3_backend()`) dengan *auto-respawn* ([_z3_worker.py](../src/mmve/formal/_z3_worker.py), [backend.py](../src/mmve/formal/backend.py)):** Menggunakan satu subproses OS terisolasi *thread-safe* (dengan batas memori `RLIMIT_AS` dan objek `z3.SolverFor(logic)` baru di tiap kueri sehingga nol status bocor antar-kandidat), serta otomatis `kill` + *respawn* bila terjadi *timeout* atau *crash*. Memangkas latensi median dari `3.061 ms` $\to$ `575 ms` (per kandidat) $\to$ **`45,3 ms`** (shared worker hangat; `p95 = 95,4 ms`; `inventory T=16` turun dari `4.007 ms` menjadi **`211,3 ms`**) tanpa mengorbankan isolasi proses.
2. **Penguatan `BEH-03` ([behavioral.py](../src/mmve/testing/behavioral.py)):** Menambahkan sampler *boundary-aware* per kontrak, sampler generik berbasis `PSIR.decision_space` untuk kontrak baru (seperti `batch_integer`), serta pemeriksaan preferensi berpasangan antar-sampel layak. *Behavioral+Static MDR* meningkat dari `72,7%` (16/22) menjadi `90,9%` (20/22).

---

## 3. Komposisi Suite Benchmark (44 Kasus)

1. **11 Baseline Valid (`valid_baseline`):**
   - `LP`: produksi 2×2 (`base_prod_2x2`) dan skala 4×3 (`base_prod_4x3`).
   - `IP_BINARY`: penugasan sif 3×2 (`base_shift_3x2`) dan skala 4×3 (`base_shift_4x3`).
   - `IP_GENERAL`: pemilihan lot bilangan bulat umum `batch_integer` (`base_batch_integer`, memakai `(is_int ...)` pada `QF_LIRA`).
   - `MILP`: persediaan $T=2$ (`base_inv_T2`), **slot terbuka dengan pesanan nol** (`base_inv_T2_open_slot_zero_order`, $s_0=4$), skala horizon $T=4$ (`base_inv_T4`) dan $T=8$ (`base_inv_T8`), serta spesifikasi *infeasible* dengan MIR setara (`base_inv_T2_infeasible_vacuous`, mengonfirmasi peringatan `VACUITY_WARNING` tanpa *false rejection*).
   - `EPIGRAPH`: formulasi Rezim 2 $\min |x-2|$ (`base_epigraph_abs_dev`, `quantified_qe` pada `LRA`).
2. **6 Kontrol Mutasi Ekuivalen (`equivalent_control`):**
   - `eq_MR1_inv_permutation` (`MR-1`), `eq_MR2_prod_unit_rescale_kappa` (`MR-2`/`MR-6`, $\kappa=1000$), `eq_MR3_prod_constant_no_value_req` (`MR-3`), `eq_MR4_prod_negated_flip` (`MR-4`), `eq_MR5_prod_redundant_ineq` (`MR-5`), dan `eq_MR5_batch_redundant_upper`. Seluruh 6 kontrol lulus `PASSED_FORMALLY_VERIFIED` (**FRR = 0%**).
3. **22 Mutan Cacat Non-Ekuivalen (`fault_injected`):** Mencakup seluruh 14 operator mutasi (`MUT-01` sampai `MUT-14`) dari [katalog mutasi Fase 5](test_strategy.md#4-katalog-operator-mutasi-independen).
4. **5 Kontrol `INCONCLUSIVE` (`expected_inconclusive`):** PSIR `draft` + pertanyaan terbuka `INV-Q1`, kontrak tak didukung, `mir_version` `0.2.0`, simulasi `timeout`, serta simulasi saksi `SAT` palsu (`ENCODING_MISMATCH`). Seluruh 5 kontrol berakhir `INCONCLUSIVE` (**100%**).

---

## 4. Hasil Terpisah Menurut Jenis Kesalahan

| Jenis kesalahan (`fault_class`) | Total mutan | Terdeteksi Full MMVE | Terdeteksi Behavioral+Static | False Accepted | Inconclusive |
| --- | ---: | ---: | ---: | ---: | ---: |
| `soundness` | 9 | **9 (100%)** | 8 (88,9%) | 0 | 0 |
| `completeness` | 5 | **5 (100%)** | 5 (100%) | 0 | 0 |
| `objective_order` | 3 | **3 (100%)** | 3 (100%) | 0 | 0 |
| `objective_value` | 2 | **2 (100%)** | 1 (50,0%) | 0 | 0 |
| `derived_observation` | 1 | **1 (100%)** | 1 (100%) | 0 | 0 |
| `static` (`DIM-02`, `MATH-07`) | 2 | **2 (100%)** | 2 (100%) | 0 | 0 |
| **Total** | **22** | **22 (100%)** | **20 (90,9%)** | **0** | **0** |

### Dua kesalahan halus yang tetap hanya tertangkap oleh Formal SMT

Bahkan setelah `BEH-03` diperkuat menjadi *boundary-aware* + generik + preferensi berpasangan, dua kesalahan semantik tetap lolos dari pengujian contoh berhingga dan **hanya tertangkap oleh verifikasi formal SMT**:

1. `mut01_epigraph_drop_neg_slope` (`MUT-01`, `objective_value`): tanpa kendala $t \ge 2 - x$ pada variabel bantu *epigraph* non-fungsional, evaluator perilaku tidak dapat menebak nilai $t$ yang merusak batas bawah, sementara `FRM-05` (`PO-OBJ-EPI-BOUND`) langsung menemukan saksi eksak di mana $t < |x-2|$.
2. `mut10_prod4x3_swap_usage_coeffs` (`MUT-10`, `soundness`/`completeness`): menukar koefisien jam mesin dan jam kerja produk A pada model 4 produk × 3 sumber daya menyisakan celah kecil pada ruang 4 dimensi yang terlewat oleh 3 kasus eksplisit, batas satu-produk, dan 40 sampel acak, namun langsung dibongkar oleh `FRM-01` (`PO-SOUND`) dan `FRM-02` (`PO-COMP`).

---

## 5. Hasil Terpisah Menurut Kelas Model & Skalabilitas Runtime

| Kelas model | Total kasus (didukung) | Cocok ekspektasi | Median Full (ms) | p95 Full (ms) | Max Full (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `LP` | 13 | 13 / 13 | 40,38 | 59,61 | 945,43 *(cold start kasus #1)* |
| `IP_BINARY` | 5 | 5 / 5 | 44,02 | 62,14 | 62,14 |
| `IP_GENERAL` | 6 | 6 / 6 | 39,72 | 55,05 | 55,05 |
| `MILP` | 13 | 13 / 13 | 69,92 | 95,44 | 153,06 |
| `EPIGRAPH` | 2 | 2 / 2 | 40,24 | 55,75 | 55,75 |
| **Semua kasus didukung** | **39** | **39 / 39** | **45,30** | **95,44** | **945,43** |

Sebagai pembanding, runtime jalur **Behavioral + Static saja** memiliki median `29,84 ms`, p95 `58,78 ms`, dan maksimum `104,45 ms`.

### Temuan skalabilitas tambahan

1. **Horizon MILP $T=2, 4, 8, 16$ dengan `triangular_witness`:** Dengan shared isolated worker hangat, seluruh 7 kewajiban formal pada `inventory` $T=16$ (48 variabel, 32 kendala) selesai dalam **`211,33 ms`** (turun dari `4.006,59 ms` sebelumnya — **19× lebih cepat**).
2. **Skalabilitas `LIRA` berkuantifier (variabel bantu integer non-fungsional):** Pada probe proyeksi *Frobenius* $\exists x\in\mathbb{Z}\,\forall y\in\mathbb{Z}^k$, waktu Z3 melonjak **$6{,}5\times$** saat jumlah variabel bantu integer naik dari $k=2$ (`38,6 ms`) ke $k=4$ (`249,8 ms`), menegaskan pentingnya prioritas reduksi `triangular_witness`.

---

## 6. Analisis Risiko Oracle Keliru, Kegagalan, dan Keterbatasan

1. **Risiko *faulty oracle* / kesalahan encoder bersama:**
   - Re-validasi wajib saksi `SAT` (teruji lewat `ctrl_encoding_mismatch`) melindungi dari *false rejection* akibat bug penerjemahan SMT-LIB.
   - Audit diferensial tiga arah (`Oracle PSIR == Evaluator MIR == Enkode SMT-LIB`) melindungi dari ketidaksinkronan antara oracle prosedural dan encoder SMT-LIB.
   - **Keterbatasan residual:** Kesalahan logika bisnis yang identik di kedua sisi (oracle dan encoder) tetap memerlukan tinjauan independen terhadap definisi kontrak domain.
2. **Batas jaminan cakupan evaluasi:**
   - Angka `FAR = 0%`, `FRR = 0%`, `MDR = 100%`, dan `Proof Coverage = 100%` berlaku spesifik pada 44 kasus benchmark `fixed_instance` di [benchmarks/suite.py](../benchmarks/suite.py).
   - Instans industri berukuran besar atau *epigraph* berdimensi tinggi tetap berpotensi mencapai *timeout*; dalam kondisi tersebut kebijakan gate `strict_formal` tetap bekerja secara *fail-safe* dengan melaporkan `INCONCLUSIVE`.
