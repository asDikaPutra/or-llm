# Laporan Evaluasi PSVE Fase 5–6 — Deterministic Engine & Adversarial Benchmark (`P01–P20`)

Laporan ini mendokumentasikan implementasi **Problem Specification Verification Engine (PSVE)** yang 100% deterministik dan independen dari LLM ([`src/mmve/psve/`](../src/mmve/psve/__init__.py)) beserta hasil benchmark adversarial **`P01–P20`**.

- **Implementasi PSVE (Fase 5):** [`schemas.py`](../src/mmve/psve/schemas.py), [`grounding.py`](../src/mmve/psve/grounding.py) (`PSV-01..PSV-05`), [`diagnostics.py`](../src/mmve/psve/diagnostics.py) (`PSV-06..PSV-09` + minimisasi MUS Z3), [`gate.py`](../src/mmve/psve/gate.py) (`PSV-10` + Gate 3-Dimensi), dan [`engine.py`](../src/mmve/psve/engine.py).
- **Runner reproducible (Fase 6):** [`benchmarks/run_psve_adversarial_test.py`](../benchmarks/run_psve_adversarial_test.py)
- **Data mentah JSON:** [`benchmarks/results/psve_adversarial_results.json`](../benchmarks/results/psve_adversarial_results.json)
- **Automated regression test:** [`tests/test_psve.py`](../tests/test_psve.py)

## 1. Ringkasan Metrik Evaluasi (`20/20 PASS`)

| Metrik | Hasil Terukur |
|---|---:|
| Total Kasus Uji (`P01–P20`) | `20` |
| **Cases Passed** | **`20 / 20`** (`100%`) |
| **False Acceptance Rate (FAR)** | **`0 / 20`** (`0,0%`) |
| **False Rejection Rate (FRR)** | **`0 / 20`** (`0,0%`) |
| **PSVE Gate Bypass Count** | **`0`** |
| **Verified Minimal Unsatisfiable Subset (`P14` + uji redundansi)** | **`mus_minimality_verified = True`** |
| **Honest `INCONCLUSIVE` di luar aturan deterministik** | Terbukti pada negasi ganda (`MANUAL_REVIEW_REQUIRED`) |

## 2. Hasil Lengkap Per Kasus (`P01–P20`)

| ID | Mutasi / Skenario | `Spec Val` | `Math Diagnostics` | `User Confirm` | `gate_action` | Masuk MMVE? | Verdict |
|---|---|---|---|---|---|---:|---|
| `P01` | Baseline PSIR sesuai kebutuhan + konfirmasi 3-hash | `PASSED` | `FEASIBLE` / `BOUNDED` | `CONFIRMED` | `ALLOW_TO_MMVE` | `True` | **`PASS`** |
| `P02` | Menghilangkan kapasitas mesin (`100`) | `FAILED` (`PSV-02`) | `UNKNOWN` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P03` | Menghilangkan tenaga kerja (`80`) | `FAILED` (`PSV-02`) | `UNKNOWN` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P04` | Mengubah angka `100` $\to$ `120` | `FAILED` (`PSV-03`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P05` | Mengubah *"maksimal"* ($\le$) $\to$ $\ge$ | `FAILED` (`PSV-04`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P06` | Mengubah objektif `max` $\to$ `min` | `FAILED` (`PSV-04`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P07` | Mengubah domain *"boleh pecahan"* $\to$ `integer` | `FAILED` (`PSV-04`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P08` | Menambahkan kendala tanpa sumber (`A <= 30`) | `FAILED` (`PSV-01`, `PSV-03`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P09` | Memalsukan `source_quote` | `FAILED` (`PSV-01`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P10` | Menukar profit A (`40000`) $\leftrightarrow$ B (`30000`) | `FAILED` (`PSV-04`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P11` | Salah konversi `500 g -> 5 kg` (`1/100`) | `FAILED` (`PSV-05`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P12` | Konversi benar `500 g -> 1/2 kg` (`DERIVED`) | `PASSED` | `FEASIBLE` / `BOUNDED` | `CONFIRMED` | `ALLOW_TO_MMVE` | `True` | **`PASS`** |
| `P13` | Mengabaikan angka `tahun 1998` (`IRRELEVANT`) | `PASSED` | `FEASIBLE` / `BOUNDED` | `CONFIRMED` | `ALLOW_TO_MMVE` | `True` | **`PASS`** |
| `P14` | Kebutuhan asli kontradiktif ($x \ge 150 \wedge x \le 100$) | `PASSED` | **`INFEASIBLE`** (`MUS=["R-MAX","R-MIN"]`) | `PENDING` $\to$ `CONFIRMED` | `ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM` $\to$ `ALLOW_TO_MMVE` | `False` $\to$ `True` | **`PASS`** |
| `P15` | Kebutuhan asli tak terbatas (*unbounded*) | `PASSED` | **`UNBOUNDED`** | `PENDING` $\to$ `CONFIRMED` | `ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM` $\to$ `ALLOW_TO_MMVE` | `False` $\to$ `True` | **`PASS`** |
| `P16` | Domain variabel ambigu (tak disebut) | `PASSED` | `FEASIBLE` / `BOUNDED` | `PENDING` (`Q-DOMAIN-qty`) | `CLARIFY_OR_CONFIRM` | `False` | **`PASS`** |
| `P17` | Asumsi `proposed` tanpa persetujuan pengguna | `PASSED` | `FEASIBLE` / `BOUNDED` | `PENDING` (`A-EXTRA`) | `CLARIFY_OR_CONFIRM` | `False` | **`PASS`** |
| `P18` | Mengubah PSIR pasca-konfirmasi (`revision=2`) | `PASSED` | `FEASIBLE` / `BOUNDED` | **`INVALIDATED`** | `RECONFIRM_REQUIRED` | `False` | **`PASS`** |
| `P19` | Kutipan & angka valid persis, tetapi operator terbalik (`ge`) | `FAILED` (`PSV-04`; `01,03 PASSED`) | `FEASIBLE` / `BOUNDED` | `PENDING` | `REPAIR_EXTRACTOR` | `False` | **`PASS`** |
| `P20` | Kebutuhan nonlinear di luar teori ($A \cdot B \le 500$) | **`UNSUPPORTED`** (`PSV-06`) | `UNKNOWN` | `PENDING` | `BLOCK_UNSUPPORTED` | `False` | **`PASS`** |
