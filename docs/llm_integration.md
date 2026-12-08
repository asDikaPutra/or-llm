# Integrasi LLM berbasis LangChain & LangGraph — Fase 8

Implementasi Fase 8 · 7 Desember 2026

Modul [`mmve.llm`](../src/mmve/llm/__init__.py) mengintegrasikan LLM untuk ekstraksi kebutuhan (`PSIR`), generasi kandidat formulasi (`MIR 0.1.0`), dan *bounded repair loop* di belakang *Verification Gate* MMVE memakai ekosistem **LangChain** (`langchain-core`) dan **LangGraph** (`langgraph`).

Inti MMVE (`mmve.mir`, `mmve.psir`, `mmve.formal`, `mmve.gate`) tetap sepenuhnya bebas dari dependensi LLM.

---

## 1. Arsitektur StateGraph (`src/mmve/llm/graph.py`)

```mermaid
flowchart TD
  S((START)) --> V0[validate_psir_lock\nCek SHA-256 & PRE-01..03]
  V0 -->|draft / open_questions| END1((END: NEEDS_CLARIFICATION))
  V0 -->|PRE-01/03 gagal| END2((END: NEEDS_HUMAN_REVIEW))
  V0 -->|confirmed| G[generate_or_repair\nLangChain ChatPromptTemplate | BaseChatModel]
  G --> VM[verify_with_mmve\nCek PSIR lock + verify_candidate strict_formal]
  VM -->|PASSED_FORMALLY_VERIFIED| FV[finalize_verified] --> END3((END: VERIFIED))
  VM -->|INCONCLUSIVE| HR[escalate_human_review] --> END4((END: NEEDS_HUMAN_REVIEW))
  VM -->|FAILED & attempt <= max_repairs| PR[prepare_repair\nRepairFeedback terstruktur] --> G
  VM -->|FAILED & attempt > max_repairs| HR
```

### Invarian Keamanan Keras

1. **LLM tidak pernah dapat mengonfirmasi spesifikasi sendiri:** [`extract_draft_psir`](../src/mmve/llm/extractor.py) selalu memaksa `baseline.status = "draft"`.
2. **Perubahan kebutuhan mewajibkan konfirmasi ulang:** [`revise_psir_requirement`](../src/mmve/llm/extractor.py) otomatis menaikkan `revision` dan mereset `baseline.status = "draft"`. [`confirm_psir`](../src/mmve/llm/extractor.py) menolak mengonfirmasi selama masih ada `open_questions` terbuka atau asumsi `proposed`, lalu mengunci hash **SHA-256** PSIR.
3. **Zero arbitrary code execution:** [`generate_candidate_bundle`](../src/mmve/llm/generator.py) hanya menerima JSON ketat (`loads_strict_json`, menolak kunci ganda) yang divalidasi skema Pydantic [`CandidateBundle`](../src/mmve/llm/schemas.py) — tidak pernah mengeksekusi kode Python dari LLM.
4. **PSIR terkunci selama *repair loop*:** Setiap iterasi `verify_with_mmve` memverifikasi bahwa hash SHA-256 PSIR tidak berubah sehingga LLM tidak dapat memodifikasi soal untuk mengakali verifier.
5. **Kandidat gagal / `INCONCLUSIVE` tidak pernah lolos:** `INCONCLUSIVE` langsung menghentikan loop dan masuk ke `NEEDS_HUMAN_REVIEW` tanpa *retry* buta; kegagalan setelah `max_repairs` juga masuk `NEEDS_HUMAN_REVIEW` dengan `verified_mir = None`. Setiap perbaikan **wajib** memicu verifikasi ulang penuh.

---

## 2. Menghubungkan Provider LangChain Apa Saja

Karena seluruh pipeline hanya bergantung pada antarmuka `langchain_core.language_models.chat_models.BaseChatModel`, Anda dapat menyambungkan provider mana pun tanpa mengubah kode MMVE:

```python
# Contoh 1: OpenAI / OpenRouter / vLLM (pip install -e ".[openai]")
# from langchain_openai import ChatOpenAI
# chat_model = ChatOpenAI(model="gpt-4o", temperature=0)

# Contoh 2: Google Gemini (pip install -e ".[gemini]")
# from langchain_google_genai import ChatGoogleGenerativeAI
# chat_model = ChatGoogleGenerativeAI(model="gemini-2.5-pro", temperature=0)

# Contoh 3: Lokal via Ollama (pip install -e ".[ollama]")
# from langchain_ollama import ChatOllama
# chat_model = ChatOllama(model="qwen2.5:14b", temperature=0)

from mmve.llm import confirm_psir, extract_draft_psir, run_llm_verification_pipeline

# 1. Ekstraksi draf PSIR (selalu berstatus 'draft')
proposal = extract_draft_psir(chat_model, "Cerita kebutuhan optimasi...", contract_hint="inventory")

# 2. Klarifikasi & konfirmasi eksplisit oleh pengguna
confirmed_psir, psir_hash = confirm_psir(
    proposal.psir,
    authority="user",
    question_answers={"INV-Q1": "Pesanan tiba di periode yang sama"},
    confirm_assumptions=["INV-A1"],
)

# 3. Generasi MIR + MMVE Gate + LangGraph Bounded Repair Loop (dengan MemorySaver checkpoint)
result = run_llm_verification_pipeline(
    chat_model,
    confirmed_psir,
    max_repairs=3,
    thread_id="session-inventory-001",
)
print(result.status)  # PipelineOutcomeStatus.VERIFIED / NEEDS_HUMAN_REVIEW
```

---

## 3. Evaluasi Dengan vs Tanpa Verifier (Reproducible)

Evaluasi dijalankan lewat:

```bash
python3 benchmarks/run_phase8_llm_eval.py --output benchmarks/results/phase8_llm_eval.json
pytest tests/test_llm_pipeline.py -v
```

*Catatan transparansi metodologi:* Evaluasi berikut memakai [`ScriptedChatModel`](../src/mmve/llm/mock_models.py) deterministik (subkelas `BaseChatModel` LangChain) pada 15 skenario formulasi lintas kelas model (`LP`, `IP_BINARY`, `IP_GENERAL`, `MILP`, `EPIGRAPH`) untuk menguji perilaku *end-to-end* gate dan *repair loop* secara 100% *reproducible* tanpa bergantung pada API eksternal. Evaluasi terhadap model LLM komersial/lokal hidup (GPT/Gemini/Claude/Qwen) dapat dijalankan pada runner yang sama dengan mengganti `ScriptedChatModel` menjadi provider LangChain terkait.

Hasil terukur dari [benchmarks/results/phase8_llm_eval.json](../benchmarks/results/phase8_llm_eval.json) (`Python 3.12.16`, `langchain-core 1.9.2`, `langgraph 1.2.25`, `z3 5.5.0`, `max_repairs = 3`):

| Skenario / Metrik | Tanpa Verifier MMVE *(terima percobaan #1)* | Dengan MMVE Gate + LangGraph Repair Loop |
| --- | ---: | ---: |
| **Model benar & terverifikasi (dari 13 skenario terkonfirmasi)** | 3 | **11** *(3 langsung benar + **8/8** cacat diperbaiki & diverifikasi ulang)* |
| **Cacat persisten (*unrecoverable*, 2 skenario)** | 2 lolos sebagai salah (*false acceptance*) | **2/2** diekskalasi aman ke `NEEDS_HUMAN_REVIEW` |
| **Kontrol keamanan (`draft` PSIR & *timeout*, 2 skenario)** | 2 lolos tanpa izin/bukti | **2/2** diblokir (`NEEDS_CLARIFICATION` / `NEEDS_HUMAN_REVIEW`) |
| **Total *False Acceptance*** | **11** (`91,7%` dari 12 kasus tak aman) | **`0` (`0,0%`)** |
| **Kesesuaian ekspektasi seluruh 15 skenario** | — | **15 / 15 (`100%`)** |

---

## 4. Keterbatasan

1. **Kualitas perbaikan bergantung pada kemampuan LLM nyata:** Pada evaluasi deterministik ini, skenario *recoverable* mensimulasikan LLM yang mampu memahami `RepairFeedback` dalam 1–2 putaran. Pada pemakaian LLM hidup, tingkat keberhasilan perbaikan bergantung pada model yang dipakai — namun invarian **0% *false acceptance*** tetap dijamin oleh MMVE Gate karena setiap kandidat perbaikan wajib diverifikasi ulang secara formal.
2. **Ekstraksi PSIR masih terbatas pada kontrak domain terdaftar:** Kontrak baru di luar `production`, `shift_assignment`, `inventory`, `batch_integer`, dan `abs_dev_epigraph` memerlukan registrasi oracle independen (`register_oracle`) dan encoder SMT (`register_psir_smt_encoder`); tanpa itu, pipeline secara aman mengembalikan `NEEDS_HUMAN_REVIEW`.
