# MMVE FastAPI Service (`mmve.api`)

Lapisan layanan HTTP/JSON & Server-Sent Events (SSE) tipis di atas inti `mmve`, `mmve.llm`, dan `mmve.solver`, dirancang untuk:
- **Frontend web** (React / Next.js / Vite) dengan CORS terkonfigurasi, kontrak OpenAPI/Swagger (`/docs`), dan streaming progres real-time via SSE.
- **Integrasi sistem bisnis** (ERP / WMS / *scheduler*) dengan endpoint berversi (`/api/v1`), kunci integritas `psir_sha256` (`409 Conflict` bila PSIR diubah), `Idempotency-Key` untuk mencegah duplikasi job, serta *webhook callback* opsional.
- **Eksekusi asinkron** berbasis worker pool (`ThreadPoolExecutor` melalui [`JobManager`](../src/mmve/api/jobs.py)) sehingga verifikasi formal Z3, *bounded repair* LangGraph, dan penyelesaian MILP HiGHS tidak memblokir *event loop* FastAPI.

## 1. Menjalankan Server

```bash
pip install -e ".[api]"

# Jalankan via CLI mmve
mmve serve --host 0.0.0.0 --port 8000

# Atau langsung via uvicorn
uvicorn mmve.api.app:app --host 0.0.0.0 --port 8000 --reload
```

- Dokumentasi interaktif OpenAPI (Swagger UI): `/docs` dan `/openapi.json`.
- Konfigurasi origin CORS frontend melalui environment variable `MMVE_CORS_ORIGINS` (dipisahkan koma; default mengizinkan `http://localhost:3000` dan `http://localhost:5173`).

## 2. Daftar Endpoint (`/api/v1`)

| Method & Path | Fungsi |
|---|---|
| `GET /health`, `GET /api/v1/meta` | Status layanan, versi HiGHS, daftar kontrak PSIR (`production`, `shift_assignment`, `inventory`, `declarative`), dan daftar pola MIR. |
| `POST /api/v1/guardrails/check` | Pre-check guardrail deterministik (klasifikasi `OPTIMIZATION_PROBLEM` / `PROBLEM_BRAINSTORMING` / `OUT_OF_SCOPE_MATH` / `OFF_TOPIC`, sensor PII, blokir secret & *prompt injection*). |
| `POST /api/v1/psir/brainstorm` | Brainstorming perumusan masalah OR/bisnis (keputusan, objektif, kendala, pertanyaan klarifikasi); menolak topik non-optimasi dengan `400`. |
| `POST /api/v1/psir/extract` | Ekstraksi kebutuhan teks bebas -> *draft PSIR* (`status="draft"`) + audit *numeric grounding* + daftar klarifikasi tertunda (dilindungi guardrail input). |
| `POST /api/v1/psir/validate` | Validasi `PRE-01..03` (termasuk linearitas DSL deklaratif) + ringkasan `open_questions` & `assumptions`. |
| `POST /api/v1/psir/confirm` | Menerapkan jawaban klarifikasi & konfirmasi asumsi -> mengembalikan `confirmed_psir` + `psir_sha256` lock. |
| `POST /api/v1/psir/revise` | Merevisi kebutuhan/data PSIR, menaikkan `revision`, dan mereset `baseline.status` kembali ke `"draft"`. |
| `POST /api/v1/verify` | Verifikasi sinkron 8 tahap MMVE -> `VerificationReport`. |
| `POST /api/v1/solve` | Sinkron MMVE Gate -> Compiler -> HiGHS -> Independent Solution Verifier (`EndToEndSolveResult`; otomatis diblokir jika gate != `PASSED_FORMALLY_VERIFIED`). |
| `POST /api/v1/generate-and-solve` | Sinkron `ModelGenerationEngine` (*pattern-guided multi-candidate* + LangGraph repair) -> MMVE Gate -> HiGHS -> Solution Verifier (validasi `psir_sha256` -> `409` jika tidak cocok). |
| `POST /api/v1/jobs/verify` | Submit job verifikasi asinkron -> `202 Accepted` + `job_id` (mendukung header `Idempotency-Key` & `webhook_url`). |
| `POST /api/v1/jobs/solve` | Submit job verify+solve asinkron -> `202 Accepted` + `job_id`. |
| `POST /api/v1/jobs/generate-and-solve` | Submit job generasi LLM + repair + solve asinkron -> `202 Accepted` + `job_id`. |
| `GET /api/v1/jobs` | Daftar job (filter opsional `?status=QUEUED|RUNNING|SUCCEEDED|FAILED|CANCELLED`). |
| `GET /api/v1/jobs/{job_id}` | Polling status, tahapan progres, riwayat event, dan hasil lengkap job. |
| `GET /api/v1/jobs/{job_id}/events` | **Server-Sent Events (`text/event-stream`)** memancarkan `event: progress` dan `event: done` untuk frontend. |
| `POST /api/v1/jobs/{job_id}/cancel` | Membatalkan job yang masih berstatus `QUEUED`. |

## 3. Jalur Skalabilitas Produksi

[`JobManager`](../src/mmve/api/jobs.py) diisolasi di belakang antarmuka `submit / get / list_jobs / cancel` sehingga saat berpindah ke deployment multi-instance, penyimpanan dan antrean dapat diganti ke Redis/Celery + PostgreSQL tanpa mengubah kontrak HTTP `/api/v1` maupun klien frontend/ERP.
