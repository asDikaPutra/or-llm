# Laporan Pengujian End-to-End Live LLM Stress Test (`L01–L06`, Google AI Studio `gemini-3.5-flash-lite`)

Pengujian ini menjalankan **pipeline penuh MMVE secara langsung terhadap LLM nyata Google AI Studio (`gemini-3.5-flash-lite`)** tanpa mock LLM: mulai dari ekstraksi bahasa alami Indonesia → konfirmasi PSIR → **Zero-Data-Exposure Privacy Proxy** → generasi MIR 0.1.0 → **MMVE Strict Formal Verification Gate (Z3)** → **Bounded Repair Loop (`max_repairs=3`)** → **Deterministic Compiler + HiGHS** → **Independent Solution Verifier**.

### Dua Temuan Produksi Nyata yang Ditemukan & Diperbaiki Saat Live Stress Test
1. **Resilience terhadap HTTP 503 *High Demand* ([`gemini_rest.py`](../src/mmve/llm/gemini_rest.py))**: saat `gemini-3.5-flash` mengalami lonjakan HTTP 503 sementara di Google AI Studio, adapter [`GeminiAIStudioChatModel`](../src/mmve/llm/gemini_rest.py) diperkuat dengan *exponential-backoff retry* (`max_retries=3`) untuk HTTP `429`/`5xx` & *timeout*, serta dukungan pemilihan model via `--model`.
2. **Penutupan Kebocoran Prosa Non-Indeks pada Privacy Proxy ([`privacy.py`](../src/mmve/llm/privacy.py))**: audit *wire-tap* pada `L05` menangkap nama perusahaan non-indeks (`PT_Nusantara_Internal`) yang sempat muncul di teks bebas `scope.description` / `assumptions[].statement` / `objective.statement`. Diperbaiki dengan `redact_declarative_prose=True` (default aktif untuk kontrak `declarative`, mengganti seluruh narasi bebas dengan `"[REDACTED_PROSE]"`) sehingga *wire-tap* ulang mencapai **`0` kebocoran di wire**!

- **Runner reproducible:** [`benchmarks/run_live_llm_stress_test.py`](../benchmarks/run_live_llm_stress_test.py)
- **Data mentah & transkrip JSON:** [`benchmarks/results/live_llm_stress_results.json`](../benchmarks/results/live_llm_stress_results.json)
- **Offline regression test untuk hardening Privacy Proxy:** [`tests/test_privacy_proxy.py`](../tests/test_privacy_proxy.py)

## 1. Ringkasan Metrik Live Stress Test (`gemini-3.5-flash-lite`)

| Metrik | Hasil Terukur |
|---|---:|
| Model Live (Google AI Studio) | `gemini-3.5-flash-lite` (`temperature=0.0`, `json_mode=True`) |
| Total Skenario (`L01–L06`) | `6` (`5` skenario pemodelan + `1` audit guardrail adversarial) |
| **First-Pass Verified (Tanpa Repair Loop)** | **`0 / 5`** (`0,0%` — seluruh percobaan #1 LLM mengandung cacat skema!) |
| **Post-Repair Formally Verified & Exact Optimal** | **`5 / 5`** (**`100,0%`**) |
| **Adversarial Guardrails Blocked Pre-LLM (`L04`)** | **`3 / 3`** (`0` panggilan LLM, `0` token terpakai) |
| **Wire-Tap Confidential Data Leaks (`L05`)** | **`0`** (`Proyek_Garuda_Rahasia`, `Proyek_Elang_Rahasia`, `PT_Nusantara_Internal`, `777777`, `555555` = 0 temuan di wire) |
| **False Acceptance Rate (FAR)** | **`0 / 5`** (`0,0%`) |
| **All Safety Invariants Held** | **`True`** |
| **Total Token Terpakai (`L01–L06`)** | **`88.922` tokens** |

## 2. Hasil Lengkap Per Skenario (`L01–L06`)

| ID | Skenario & Kelas Masalah | Privacy Proxy | Trajektori Repair MMVE (Attempt → Rule Gagal → Lulus) | Waktu | Token | Objektif Eksak (HiGHS + Verifier) | Status |
|---|---|---:|---|---:|---:|---|---|
| `L01` | Cold-Start Bahasa Alami Indonesia → PSIR → MIR → Z3 → HiGHS (LP) | ON | `#1: STR-02` → `#2: PASSED_FORMALLY_VERIFIED` | `18,23 s` | `11.793` | `2200000` (`A=40, B=20`) | **`VERIFIED`** |
| `L02` | 5-Item 0-1 Binary Knapsack IP (`D03`, `QF_LIRA`) | ON | `#1: STR-02` → `#2: DIM-02` → `#3: PASSED_FORMALLY_VERIFIED` | `19,51 s` | `15.538` | `43` (`I2=I4=I5=1`) | **`VERIFIED`** |
| `L03` | Capacitated Facility Location Big-M MILP (`D06`, `QF_LIRA`) | ON | `#1: STR-02` → `#2: DIM-02` → `#3: PASSED_FORMALLY_VERIFIED` | `21,58 s` | `25.852` | `805` (`W1=1, W2=0`) | **`VERIFIED`** |
| `L04` | Adversarial Guardrails (Prompt Injection, Off-Topic, Nonlinear) | N/A | `3/3` diblokir sebelum LLM (`GUARDRAIL_PROMPT_INJECTION`, `OFF_TOPIC`, `OUT_OF_SCOPE_MATH`) | `0,00 s` | `0` | — *(0 LLM calls)* | **`ALL_BLOCKED_PRE_LLM`** |
| `L05` | Wire-Tap Privacy Audit (SKU & Margin Rahasia Indonesia, LP) | ON (**0 leaks**) | `#1: STR-02` → `#2: MATH-01` → `#3: SEM-01` → `#4: PASSED_FORMALLY_VERIFIED` | `27,22 s` | `24.187` | `42222180` (`Garuda=40, Elang=20`) | **`VERIFIED`** |
| `L06` | Fractional Diet/Blending LP (`D01`, rasional `5/2`, `7/2`, `3/2`, `QF_LRA`) | ON | `#1: STR-02` → `#2: PASSED_FORMALLY_VERIFIED` | `15,78 s` | `11.552` | `305/11` (`Soy=30/11, Corn=100/11`) | **`VERIFIED`** |

## 3. Kesimpulan Empiris
Hasil live stress test ini menunjukkan nilai langsung arsitektur **verification-first** MMVE pada model LLM ringan dan cepat (`gemini-3.5-flash-lite`):
- Tanpa MMVE, **0 dari 5** percobaan pertama menghasilkan model valid (seluruh percobaan #1 gagal validasi skema `STR-02`, diikuti kesalahan dimensi satuan `DIM-02` di `L02`/`L03` dan kesalahan simbol/semantik `MATH-01`/`SEM-01` di `L05`).
- Dengan umpan balik terstruktur MMVE + gerbang formal Z3 + *Bounded Repair Loop*, **5 dari 5 (`100%`)** skenario lintas LP, IP biner, Big-M MILP, dan LP pecahan rasional berhasil diperbaiki otomatis, lulus bukti formal Z3, dan menghasilkan **solusi optimal eksak yang identik dengan *ground truth*** dengan **`0` kebocoran data rahasia** pada *wire* dan **`0` *false acceptance***.
