# Fase 9 — Deterministic Compiler, HiGHS Solver Adapter & Independent Solution Verification

Dokumen ini mendokumentasikan arsitektur, kontrak semantik, protokol pengujian diferensial, dan hasil evaluasi terukur untuk **Fase 9** pada paket [`mmve.solver`](../src/mmve/solver/__init__.py).

## 1. Keputusan Desain & Prinsip

- **Backend solver yang disetujui:** **`highspy` (HiGHS langsung)** — ringan, cepat untuk LP/IP/MILP deterministik, dan menyediakan pemetaan langsung dari [`CanonicalInstance`](../src/mmve/mir/analyzer.py) tanpa lapisan abstraksi pihak ketiga sehingga mudah diaudit.
- **Pemisahan tanggung jawab (Solver-Independent IR):** Inti MMVE (`src/mmve/mir/`, `src/mmve/formal/`, `src/mmve/engine.py`) tetap independen dari solver optimasi. Seluruh logika kompilasi, adaptasi HiGHS, dan verifikasi solusi pasca-solve diisolasi di `src/mmve/solver/`.
- **Hard Gate Enforcement:** Pipeline end-to-end ([`verify_and_solve`](../src/mmve/solver/pipeline.py) dan [`solve_verified_llm_result`](../src/mmve/solver/pipeline.py)) **menolak** mengompilasi atau menyelesaikan MIR apa pun yang tidak berstatus `GateDecision.PASSED_FORMALLY_VERIFIED` (serta memverifikasi kesesuaian hash SHA-256 PSIR dari hasil Fase 8).
- **Kejujuran Status & Toleransi Numerik:**
  - Status `FEASIBLE_SUBOPTIMAL` (mis. batas waktu/iterasi), `UNBOUNDED_OR_INFEASIBLE`, atau klaim `OPTIMAL` dengan `mip_rel_gap` melebihi ambang `max_accepted_mip_rel_gap` **tidak pernah dilebih-lebihkan** menjadi `VERIFIED_OPTIMAL_WITHIN_TOLERANCE`.
  - Seluruh pemeriksaan membedakan toleransi *floating-point* solver (`primal_tol`, `integrality_tol`, `objective_tol`, `relative_objective_tol`) dari kelayakan rasional eksak (`exact_rational_feasible`).

## 2. Arsitektur Alur End-to-End

```mermaid
flowchart LR
  A[Confirmed PSIR + Candidate MIR] --> B[MMVE 8-Stage Gate]
  B -->|FAILED / INCONCLUSIVE| X[Blocked: Solver Not Invoked]
  B -->|PASSED_FORMALLY_VERIFIED| C[Deterministic MIR Compiler]
  C --> D[CompiledOptimizationModel + SHA-256 + Float Audit]
  D --> E[HiGHS Solver Adapter]
  E --> F[Independent Solution Verifier]
  A -.->|Exact MIR + PSIR Oracle| F
  F --> G[SolutionVerificationReport]
```

### Komponen Utama di `src/mmve/solver/`

| Modul | Tanggung Jawab |
|---|---|
| [`schemas.py`](../src/mmve/solver/schemas.py) | Skema `CompiledOptimizationModel`, `SolverOptions`, `SolverResult`, `SolverStatus`, `SolutionTolerances`, `SolutionVerificationReport`, `SolutionVerificationStatus`, dan `EndToEndSolveResult`. |
| [`compiler.py`](../src/mmve/solver/compiler.py) | Kompilator deterministik dari `CanonicalInstance` ke kolom/baris matriks rasional eksak + proyeksi IEEE-754 teraudit (`quantization_loss_detected`, `max_float_representation_error`), pengetatan batas integer eksak (`ceil`/`floor`), interseksi batas biner `[0, 1]`, deteksi kontradiksi baris konstan *compile-time* (mis. `0 == 1`), serta utilitas *differential testing* (`evaluate_compiled_exact`, `check_compiled_equivalence_on_assignment`, `check_compiler_determinism`). |
| [`highs_adapter.py`](../src/mmve/solver/highs_adapter.py) | Adapter deterministik `highspy.Highs` (`threads=1`, `random_seed=0`, `output_flag=False`), penanganan langsung kontradiksi *compile-time* dan model 0-variabel, serta pemetaan jujur status terminasi, dual bound, MIP gap, dan residual. |
| [`verifier.py`](../src/mmve/solver/verifier.py) | *Independent Solution Verifier*: menghitung ulang residual domain (`SOL-DOM`), batas (`SOL-BND`), kendala (`SOL-CON`), dan objektif (`SOL-OBJ`) menggunakan aritmetika `Fraction` eksak pada vektor primal solver (menghindari *cancellation* di sisi verifier), memeriksa kejujuran gap (`SOL-GAP`), merekonstruksi solusi rasional eksak via `evaluate_canonical`, serta memetakan balik solusi ke ruang keputusan bisnis PSIR untuk diverifikasi terhadap oracle independen (`SOL-PSIR-MAP`, `SOL-PSIR-RULES`, `SOL-PSIR-OBJ`, `SOL-PSIR-OBS`, mendukung rezim `deterministic` dan `epigraph`). |
| [`pipeline.py`](../src/mmve/solver/pipeline.py) | Orkestrator end-to-end [`verify_and_solve`](../src/mmve/solver/pipeline.py) dan penyambung hasil Fase 8 LangGraph [`solve_verified_llm_result`](../src/mmve/solver/pipeline.py) dengan penjaga integritas hash PSIR. |

## 3. Pemeriksaan Solusi Independen (`SOL-*`)

| Check ID | Ruang Lingkup Pemeriksaan |
|---|---|
| `SOL-DOM` | Kelengkapan koordinat, finiteness (`NaN`/`Inf` ditolak), dan integrality (`binary` terhadap `{0,1}`, `integer` terhadap $\mathbb{Z}$) dalam `integrality_tol`. |
| `SOL-BND` | Batas bawah dan batas atas eksplisit MIR terhadap `primal_tol` dengan selisih `Fraction` eksak. |
| `SOL-CON` | Evaluasi ulang seluruh kendala `CanonicalInstance` (termasuk baris konstan) dengan `eval_affine` rasional eksak terhadap `primal_tol`. |
| `SOL-OBJ` | Perhitungan ulang objektif MIR dibandingkan terhadap `solver_result.objective_value` dalam `max(objective_tol, relative_objective_tol * max(1, |obj|))`. |
| `SOL-GAP` | Jika solver melaporkan `OPTIMAL` pada model integer/MILP, memeriksa `mip_rel_gap <= max_accepted_mip_rel_gap`; pelanggaran menurunkan status ke `VERIFIED_FEASIBLE_NOT_OPTIMAL`. |
| `SOL-PSIR-MAP` | Pemetaan balik solusi MIR ke ruang keputusan bisnis PSIR (`direct`, `zero_outside_support`, `derived_observation`, mengabaikan `auxiliary`). |
| `SOL-PSIR-RULES` | Evaluasi independen aturan bisnis PSIR via `evaluate_psir_decision` (tanpa menyentuh solver maupun AST MIR). |
| `SOL-PSIR-OBJ` | Kesesuaian objektif MIR terhadap objektif oracle PSIR dikali `objective_unit_scale` (untuk rezim `deterministic` maupun `epigraph`). |
| `SOL-PSIR-OBS` | Kesesuaian variabel *derived observation* (mis. `stock_end_kg`) terhadap observasi yang dihitung independen oleh oracle PSIR. |

## 4. Hasil Evaluasi & Differential Testing Fase 9

Runner reproducible: [`benchmarks/run_phase9_solver_eval.py`](../benchmarks/run_phase9_solver_eval.py) menghasilkan [`benchmarks/results/phase9_solver_eval.json`](../benchmarks/results/phase9_solver_eval.json).

Ringkasan terukur pada cakupan instans tetap (`LP`, `IP` biner, `IP` umum, `MILP`, *infeasible*, *epigraph*, dan fixture kontradiksi konstan `integer_empty_sum`):

| Metrik Evaluasi | Hasil Terukur |
|---|---|
| Model diuji secara diferensial | **12 model** (11 `valid_baseline` lintas domain + `integer_empty_sum`) |
| Determinisme kompilasi (`compiled_sha256` identik) | **12 / 12 (100%)** |
| *Differential equivalence* MIR eksak vs Compiled eksak | **575 / 575 assignment (0 mismatch)** |
| Paritas HiGHS `presolve="on"` vs `presolve="off"` | **12 / 12 (100%)** |
| *Independent cross-check* HiGHS vs Z3 `Optimize()` eksak | **12 / 12 (100%)** |
| Pipeline end-to-end (MMVE Gate → Compiler → HiGHS → Solution Verifier + PSIR Oracle) | **11 / 11 (100%)** — 10 `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` (semua `exact_rational_feasible = true`, termasuk optimum pecahan eksak `56000/3` & `464000/11`), 1 `VERIFIED_INFEASIBLE_REPORTED` |
| Penegakan *Hard Gate* pada kontrol (`FAILED` & `INCONCLUSIVE`) | **2 / 2 diblokir (solver tidak pernah dipanggil)** |
| Audit *fault-injection* Solution Verifier (7 skenario: integrality, bound, constraint, objective, derived observation, gap berlebihan, suboptimal) | **7 / 7 terdeteksi sesuai ekspektasi (100%)** |

### Contoh Pemakaian

```python
from mmve.solver import verify_and_solve, SolverOptions, SolutionTolerances

result = verify_and_solve(
    psir=confirmed_psir,
    mir=candidate_mir,
    decision_mapping=decision_mapping,
    checks=checks,
    cases=cases,
    preferences=preferences,
    solver_options=SolverOptions(time_limit_s=10.0, threads=1),
    solution_tolerances=SolutionTolerances(primal_tol=1e-6, integrality_tol=1e-6),
)

if not result.blocked_by_gate:
    print(result.solver_result.status)
    print(result.solution_verification.status)
    print(result.solution_verification.business_decision)
```

## 5. Batas Jaminan

- `VERIFIED_OPTIMAL_WITHIN_TOLERANCE` menyatakan bahwa: (1) formulasi MIR lulus verifikasi formal MMVE terhadap PSIR pada cakupan `fixed_instance`, (2) solver HiGHS melaporkan terminasi `OPTIMAL` dalam batas `mip_rel_gap` dan toleransi primal/dual, serta (3) solusi primal diverifikasi ulang secara independen terhadap MIR dan oracle PSIR.
- Untuk model yang dilaporkan `INFEASIBLE` oleh HiGHS (di luar kontradiksi *compile-time* rasional eksak), status `VERIFIED_INFEASIBLE_REPORTED` mencerminkan laporan solver *floating-point* dan bukan sertifikat Farkas rasional eksak.
- Pemilihan domain produk bisnis dan antarmuka aplikasi tetap dilakukan secara terpisah dari inti mesin verifikasi.
