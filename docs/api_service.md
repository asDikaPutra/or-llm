# MMVE FastAPI Service (`mmve.api`) — Enterprise Security & PostgreSQL Persistence

Lapisan layanan HTTP/JSON & Server-Sent Events (SSE) di atas inti `mmve`, `mmve.llm`, dan `mmve.solver`, dirancang untuk:
- **Frontend web** (React / Next.js / Vite): CORS terkonfigurasi, OpenAPI/Swagger (`/docs`), pre-check guardrail, mode brainstorming OR, dan streaming progres real-time via SSE.
- **Integrasi sistem bisnis** (ERP / WMS / *scheduler*): endpoint berversi `/api/v1`, kunci integritas `psir_sha256` (`409 Conflict`), `Idempotency-Key` per tenant, dan *webhook callback* dengan **proteksi SSRF + HMAC-SHA256 signing + retry backoff**.
- **Keamanan Enterprise ([`security.py`](../src/mmve/api/security.py)):** autentikasi API Key SHA-256 *constant-time* (`X-API-Key` / `Authorization: Bearer`), RBAC 4 tingkat (`viewer < operator < approver < admin`), isolasi multi-tenant ketat, *sliding-window rate limiting* (`429`), batas payload (`413`), `X-Request-ID` tracing, dan header keamanan HTTP.
- **Persistensi PostgreSQL ([`persistence.py`](../src/mmve/api/persistence.py)):** SQLAlchemy 2.0 + driver `psycopg` v3 menyimpan permanen `mmve_jobs`, `mmve_psir_revisions`, dan `mmve_audit_logs` (dengan fallback SQLite untuk pengembangan lokal/testing).

## 1. Menjalankan Server (PostgreSQL via Docker Compose atau Lokal)

### Opsi A — PostgreSQL 16 + MMVE API dengan Docker Compose
```bash
docker compose up --build
```

### Opsi B — Lokal Python + PostgreSQL
```bash
pip install -e ".[api]"

export MMVE_DATABASE_URL="postgresql+psycopg://mmve:password@localhost:5432/mmve"
export MMVE_AUTH_ENABLED="true"
# Format: raw_key:subject:role:tenant_id
export MMVE_API_KEYS="key-op:erp-worker:operator:tenant_a,key-app:ops-head:approver:tenant_a"
export MMVE_WEBHOOK_SECRET="replace-with-strong-hmac-secret"
export MMVE_RATE_LIMIT_RPM="120"

mmve serve --host 0.0.0.0 --port 8000
```

- Dokumentasi interaktif OpenAPI (Swagger UI): `/docs` dan `/openapi.json`.
- Readiness probe (cek koneksi PostgreSQL `SELECT 1` + HiGHS): `GET /ready`.

## 2. Daftar Endpoint (`/api/v1`) & RBAC Minimum

| Method & Path | Role Min. | Fungsi |
|---|---|---|
| `GET /health`, `GET /api/v1/meta` | Publik | Status layanan, versi HiGHS, dialek DB, status auth, kontrak PSIR, dan daftar pola MIR. |
| `GET /ready` | Publik | Readiness probe (cek DB `SELECT 1` & HiGHS; mengembalikan `503` jika belum siap). |
| `POST /api/v1/guardrails/check` | `viewer` | Pre-check guardrail deterministik (klasifikasi OR/brainstorming/*off-topic*, sensor PII, blokir secret & *prompt injection*). |
| `POST /api/v1/privacy/preview` | `viewer` | Pratinjau **Zero-Data-Exposure Privacy Proxy** (`anonymize_psir`): melihat PSIR teranonimisasi (`ENT_001`, placeholder rasional) sebelum dikirim ke LLM eksternal. |
| `POST /api/v1/psir/validate` | `viewer` | Validasi `PRE-01..03` (termasuk linearitas DSL deklaratif) + klarifikasi tertunda. |
| `GET /api/v1/psir/history` | `viewer` | Riwayat permanen revisi & konfirmasi PSIR pada tenant pemanggil. |
| `GET /api/v1/audit/logs` | `viewer` | Audit trail permanen seluruh aksi, keputusan gate, dan persetujuan pada tenant pemanggil. |
| `POST /api/v1/psir/brainstorm` | `operator` | Brainstorming perumusan masalah OR/bisnis; menolak *off-topic* dengan `400`. |
| `POST /api/v1/psir/extract` | `operator` | Ekstraksi teks bebas -> *draft PSIR* (`status="draft"`) + audit *numeric grounding*. |
| `POST /api/v1/psir/confirm` | **`approver`** | Konfirmasi klarifikasi & asumsi -> kunci SHA-256 & simpan ke `mmve_psir_revisions`. |
| `POST /api/v1/psir/revise` | **`approver`** | Revisi kebutuhan/data PSIR -> naikkan `revision`, reset ke `"draft"`, simpan riwayat. |
| `POST /api/v1/verify` | `operator` | Verifikasi sinkron 8 tahap MMVE -> `VerificationReport`. |
| `POST /api/v1/solve` | `operator` | Sinkron MMVE Gate -> Compiler -> HiGHS -> Independent Solution Verifier (`EndToEndSolveResult`). |
| `POST /api/v1/generate-and-solve` | `operator` | Sinkron `ModelGenerationEngine` -> MMVE Gate -> HiGHS -> Solution Verifier (mendukung `privacy_config` Zero-Data-Exposure & cek lock `psir_sha256` -> `409`). |
| `POST /api/v1/jobs/{verify,solve,generate-and-solve}` | `operator` | Submit job asinkron persisten -> `202 Accepted` + `job_id` (mendukung `privacy_config`, `Idempotency-Key`, & SSRF-checked `webhook_url`). |
| `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}` | `viewer` | Daftar & polling job terisolasi per tenant. |
| `GET /api/v1/jobs/{job_id}/events` | `viewer` | **SSE (`text/event-stream`)** memancarkan `event: progress` dan `event: done`. |
| `POST /api/v1/jobs/{job_id}/cancel` | `operator` | Membatalkan job berstatus `QUEUED` milik tenant pemanggil. |

## 3. Verifikasi Signature Webhook (Sisi ERP / Sistem Bisnis)

Saat `MMVE_WEBHOOK_SECRET` diatur, setiap *callback* menyertakan header `X-MMVE-Signature: sha256=<hex>` dari HMAC-SHA256 atas *raw JSON body*. Penerima dapat memverifikasinya menggunakan [`verify_webhook_signature`](../src/mmve/api/security.py) atau HMAC-SHA256 standar dalam *constant-time*.

## 4. Skema PostgreSQL

Tabel yang dibuat otomatis (DDL PostgreSQL dapat dicetak via [`generate_postgresql_ddl`](../src/mmve/api/persistence.py)):
- `mmve_jobs` — status job asinkron, progres event, hasil JSON, error, dan indeks `(tenant_id, kind, idempotency_key)`.
- `mmve_psir_revisions` — arsip revisi PSIR (`draft` & `confirmed`), `psir_sha256`, dan `authority`.
- `mmve_audit_logs` — log audit terindeks `tenant_id`, `request_id`, `actor`, `role`, `action`, `decision`, dan timestamp UTC.
