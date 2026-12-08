# Laporan Evaluasi MMVE — Fase 7

Evaluasi Fase 7 · 7 Desember 2026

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

| Metrik | Target pra-evaluasi | Hasil terukur | Status |
| --- | --- | --- | --- |
| **False Acceptance Rate (FAR)** *(mutan cacat lulus `PASSED_FORMALLY_VERIFIED`)* | $\le 0{,}0\%$ | **`0,0%`** (0 / 22) | **Terpenuhi** |
| **False Rejection Rate (FRR)** *(baseline valid + kontrol ekuivalen ditolak `FAILED`)* | $\le 0{,}0\%$ | **`0,0%`** (0 / 17) | **Terpenuhi** |
| **Mutation Detection Rate — Full MMVE** *(Static + Behavioral + Formal SMT)* | $\ge 100{,}0\%$ | **`100,0%`** (22 / 22) | **Terpenuhi** |
| **Mutation Detection Rate — Behavioral + Static saja** *(pembanding tanpa SMT)* | *Pembanding diagnostik* | **`72,7%`** (16 / 22) | *6 bug lolos dari testing* |
| **Inconclusive Rate — Kasus didukung & terkonfirmasi** | $\le 0{,}0\%$ | **`0,0%`** (0 / 39) | **Terpenuhi** |
| **Inconclusive Rate — Kontrol `INCONCLUSIVE`** *(draft, unsupported, timeout, mismatch)* | $\ge 100{,}0\%$ | **`100,0%`** (5 / 5) | **Terpenuhi** |
| **Proof Coverage** *(kewajiban formal terputuskan dalam batas sumber daya)* | $\ge 100{,}0\%$ | **`100,0%`** (168 / 168) | **Terpenuhi** |

---

## 3. Komposisi Suite Benchmark (44 Kasus)

1. **11 Baseline Valid (`valid_baseline`):**
   - `LP`: produksi 2×2 (`base_prod_2x2`) dan skala 4×3 (`base_prod_4x3`).
   - `IP_BINARY`: penugasan sif 3×2 (`base_shift_3x2`) dan skala 4×3 (`base_shift_4x3`).
   - `IP_GENERAL`: pemilihan lot bilangan bulat umum `batch_integer` (`base_batch_integer`, memakai `(is_int ...)` pada `QF_LIRA`).
   - `MILP`: persediaan $T=2$ (`base_inv_T2`), **slot terbuka dengan pesanan nol** (`base_inv_T2_open_slot_zero_order`, $s_0=4$), skala horizon $T=4$ (`base_inv_T4`) dan $T=8$ (`base_inv_T8`), serta spesifikasi *infeasible* dengan MIR setara (`base_inv_T2_infeasible_vacuous`, mengonfirmasi peringatan `VACUITY_WARNING` tanpa *false rejection*).
   - `EPIGRAPH`: formulasi Rezim 2 $\min |x-2|$ (`base_epigraph_abs_dev`, `quantified_qe` pada `LRA`).
2. **6 Kontrol Mutasi Ekuivalen (`equivalent_control`):**
   - `eq_MR1_inv_permutation` (`MR-1` permutasi kendala/anggota), `eq_MR2_prod_unit_rescale_kappa` (`MR-2`/`MR-6` penskalaan satuan ke `k_idr` dengan $\kappa=1000$), `eq_MR3_prod_constant_no_value_req` (`MR-3` konstanta $+1$ saat `require_reported_value=false`), `eq_MR4_prod_negated_flip` (`MR-4` balik relasi dengan negasi), `eq_MR5_prod_redundant_ineq` (`MR-5` kendala redundan $x_A+x_B\le 7$), dan `eq_MR5_batch_redundant_upper` (batas atas redundan $n\le 5$ pada IP umum). Seluruh 6 kontrol lulus `PASSED_FORMALLY_VERIFIED` (**FRR = 0%**).
3. **22 Mutan Cacat Non-Ekuivalen (`fault_injected`):** Mencakup seluruh 14 operator mutasi (`MUT-01` sampai `MUT-14`) dari [katalog mutasi Fase 5](test_strategy.md#4-katalog-operator-mutasi-independen).
4. **5 Kontrol `INCONCLUSIVE` (`expected_inconclusive`):** PSIR `draft` + pertanyaan terbuka `INV-Q1`, kontrak tak didukung, `mir_version` `0.2.0`, simulasi `timeout` (dengan pengujian perilaku lulus), serta simulasi saksi `SAT` palsu (`ENCODING_MISMATCH`). Seluruh 5 kontrol berakhir `INCONCLUSIVE` (**100%**).

---

## 4. Hasil Terpisah Menurut Jenis Kesalahan

Tabel berikut membandingkan kemampuan deteksi jalur **Full MMVE (Static + Behavioral + Formal SMT)** terhadap jalur **Behavioral + Static saja** untuk 22 mutan cacat non-ekuivalen:

| Jenis kesalahan (`fault_class`) | Total mutan | Terdeteksi Full MMVE | Terdeteksi Behavioral+Static | False Accepted | Inconclusive |
| --- | ---: | ---: | ---: | ---: | ---: |
| `soundness` | 9 | **9 (100%)** | 7 (77,8%) | 0 | 0 |
| `completeness` | 5 | **5 (100%)** | 3 (60,0%) | 0 | 0 |
| `objective_order` | 3 | **3 (100%)** | 2 (66,7%) | 0 | 0 |
| `objective_value` | 2 | **2 (100%)** | 1 (50,0%) | 0 | 0 |
| `derived_observation` | 1 | **1 (100%)** | 1 (100%) | 0 | 0 |
| `static` (`DIM-02`, `MATH-07`) | 2 | **2 (100%)** | 2 (100%) | 0 | 0 |
| **Total** | **22** | **22 (100%)** | **16 (72,7%)** | **0** | **0** |

### Analisis 6 kesalahan yang lolos dari Behavioral Testing namun tertangkap Formal SMT

Hasil ini mengonfirmasi secara empiris tesis utama proyek bahwa pengujian contoh berhingga (bahkan ditambah 40 sampel *property-based* acak) **tidak cukup** sebagai pengganti bukti formal:

1. `mut01_epigraph_drop_neg_slope` (`MUT-01`, `objective_value`): tanpa kendala $t \ge 2 - x$, pengujian eksplisit tanpa pasangan *epigraph* gagal melihat bahwa $t$ dapat turun di bawah $|x-2|$ saat $x < 2$. Tertangkap oleh `FRM-05` (`PO-OBJ-EPI-BOUND`).
2. `mut02_shift_cover_eq_to_ge` (`MUT-02`, `soundness`): mengubah `cover_shift` dari `=` menjadi `>=` hanya melanggar spesifikasi saat tepat dua pekerja menempati sif yang sama sementara sif lain tetap terpenuhi; kombinasi itu tidak muncul pada 6 kasus manual maupun 40 sampel acak. Tertangkap oleh `FRM-01` (`PO-SOUND`).
3. `mut03_batch_drop_nonneg` (`MUT-03`, `soundness`): menghapus `lower = 0` pada `batch_integer` (kontrak tanpa generator sampel negatif pada `BEH-03`) lolos dari kasus uji positif. Tertangkap oleh `FRM-01` (`PO-SOUND`) dengan saksi bilangan bulat negatif.
4. `mut04_inv4_tighten_order_upper` (`MUT-04`, `completeness`): menambah batas semu $q_t \le 5$ saat kapasitas $6$ tidak melanggar kasus `feas_T4` (yang hanya memesan $3$–$4$ kg) dan lolos sampel acak. Tertangkap oleh `FRM-02` (`PO-COMP`).
5. `mut07_batch_reverse_goal` (`MUT-07`, `objective_order`): membalik `max` $\to$ `min` pada `batch_integer` lolos dari jalur perilaku ketika profil tidak mencantumkan pasangan `preferences` eksplisit. Tertangkap langsung oleh `FRM-05` (`PO-OBJ-PREF`).
6. `mut12_shift4x3_narrow_support` (`MUT-12`, `completeness`): menghapus pasangan sah `(W4, S3)` dari himpunan dukungan `eligible` tidak mengenai rencana `feas_4x3` yang kebetulan memilih `(W2, S3)`. Tertangkap langsung oleh `FRM-02` (`PO-COMP`).

---

## 5. Hasil Terpisah Menurut Kelas Model & Skalabilitas Runtime

| Kelas model | Total kasus (didukung) | Cocok ekspektasi | Median Full (ms) | p95 Full (ms) | Max Full (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `LP` | 13 | 13 / 13 | 2.994,20 | 3.145,54 | 3.172,67 |
| `IP_BINARY` | 5 | 5 / 5 | 2.997,42 | 3.045,74 | 3.045,74 |
| `IP_GENERAL` | 6 | 6 / 6 | 3.022,58 | 3.121,57 | 3.121,57 |
| `MILP` | 13 | 13 / 13 | 3.980,76 | 4.231,41 | 5.050,43 |
| `EPIGRAPH` | 2 | 2 / 2 | 2.782,28 | 3.116,19 | 3.116,19 |
| **Semua kasus didukung** | **39** | **39 / 39** | **3.060,74** | **4.154,12** | **5.050,43** |

Sebagai pembanding, runtime jalur **Behavioral + Static saja** memiliki median `23,88 ms`, p95 `60,54 ms`, dan maksimum `93,88 ms`.

### Temuan skalabilitas & *bottleneck* runtime (uji probe tambahan)

1. **Dominasi biaya *startup* subproses:** Pada pengukuran langsung terhadap `inventory` MILP untuk horizon $T=2, 4, 8, 16$:
   - Waktu *end-to-end* Full MMVE pada $T=2$ (`3.947 ms`), $T=4$ (`4.231 ms`), $T=8$ (`4.154 ms`), hingga uji probe $T=16$ (48 variabel, 32 kendala: `4.007 ms`) hampir **datar**.
   - Pengukuran waktu solver internal Z3 menunjukkan setiap kueri `PO-COMP` hanya memakan **`16,6–18,4 ms`** (`triangular_witness`, `QF_LRA`) dan **`18,0–20,4 ms`** (`quantified_qe`, `LRA`). Artinya, **$>95\%$ latensi *wall-clock*** pada implementasi Fase 6 berasal dari pemanggilan subproses Python + impor `z3` baru (~500 ms) untuk setiap kewajiban secara terpisah — bukan dari kompleksitas pencarian Z3. Penggunaan satu subproses terisolasi per kandidat (dengan `push`/`pop` dan batas memori/waktu) berpotensi memangkas latensi hingga $\sim 5\times$ tanpa mengorbankan isolasi proses.
2. **Skalabilitas `LIRA` berkuantifier (proyeksi variabel bantu integer non-fungsional):** Pada probe proyeksi *Frobenius* $\exists x\in\mathbb{Z}\,\forall y\in\mathbb{Z}^k$ di luar kesetaraan segitiga, waktu Z3 melonjak **$6{,}5\times$** saat jumlah variabel bantu integer naik dari $k=2$ (`38,6 ms`) ke $k=4$ (`249,8 ms`). Ini memvalidasi secara empiris keputusan Fase 4–5 untuk selalu memprioritaskan reduksi saksi bebas kuantifier (`triangular_witness` / `declared_witness`) sebelum jatuh ke `LIRA` berkuantifier.

---

## 6. Analisis Risiko Oracle Keliru, Kegagalan, dan Keterbatasan

1. **Risiko *faulty oracle* / kesalahan encoder bersama:**
   - Re-validasi wajib saksi `SAT` (teruji lewat kontrol `ctrl_encoding_mismatch`) melindungi MMVE dari *false rejection* akibat bug penerjemahan SMT-LIB, karena setiap model `SAT` yang tidak terkonfirmasi oleh oracle prosedural dan evaluator MIR otomatis diturunkan menjadi `INCONCLUSIVE` (`ENCODING_MISMATCH`).
   - Audit diferensial tiga arah (`Oracle PSIR == Evaluator MIR == Enkode SMT-LIB`) melindungi dari ketidaksinkronan antara oracle prosedural dan encoder SMT-LIB.
   - **Keterbatasan residual:** Jika sebuah kontrak domain baru memiliki kesalahan logika bisnis yang **identik** baik di oracle prosedural maupun di encoder SMT-LIB-nya, audit diferensial tidak akan mendeteksi kesalahan tersebut. Mitigasinya tetap memerlukan tinjauan independen terhadap spesifikasi kontrak domain dan kasus uji manual.
2. **Batas jaminan cakupan evaluasi:**
   - Angka `FAR = 0%`, `FRR = 0%`, `MDR = 100%`, dan `Proof Coverage = 100%` berlaku spesifik pada 44 kasus benchmark `fixed_instance` di [benchmarks/suite.py](../benchmarks/suite.py) (ukuran kecil–menengah hingga 48 variabel pada probe $T=16$).
   - Hasil ini **bukan** jaminan bahwa instans industri berukuran ratusan/ribuan variabel integer biner atau formulasi *epigraph* berdimensi tinggi tidak akan mengalami *timeout* (`INCONCLUSIVE`). Dalam skenario tersebut, kebijakan gate `strict_formal` akan tetap bekerja secara *fail-safe* dengan melaporkan `INCONCLUSIVE` alih-alih `PASSED_FORMALLY_VERIFIED`.
