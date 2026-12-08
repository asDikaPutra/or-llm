# PSVE Fase 4 — PSVE Gate Specification

Dokumen ini mendefinisikan kebijakan keputusan *fail-closed* **PSVE Gate 3-Dimensi**, transisi status, kontrak serah-terima (*handoff*) menuju **MMVE**, serta matriks ekspektasi lengkap untuk seluruh 20 kasus benchmark adversarial **`P01–P20`**.

Dokumen terkait: [Fondasi PSVE Fase 1](psve_foundation.md) · [Traceability Metamodel Fase 2](psve_traceability_metamodel.md) · [Katalog Aturan PSVE Fase 3](psve_rule_catalog.md) · [Katalog Aturan MMVE](verification_rule_catalog.md).

---

## 1. Tiga Dimensi Status PSVE Gate

PSVE Gate **tidak** meruntuhkan hasil pemeriksaan ke satu boolean lulus/gagal. Setiap evaluasi PSVE menghasilkan tupel tiga dimensi yang independen:

### Dimensi 1 — `specification_validation`
Merangkum hasil aturan spesifikasi deterministik (`PSV-01`, `PSV-02`, `PSV-03`, `PSV-04`, `PSV-05`, `PSV-06`):

| Nilai | Kondisi Agregasi Deterministik |
| --- | --- |
| **`UNSUPPORTED`** | Salah satu dari `PSV-02`, `PSV-03`, atau `PSV-06` melaporkan fitur/kebutuhan di luar cakupan LP/IP/MILP deterministik (`status == UNSUPPORTED`). |
| **`FAILED`** | Tidak `UNSUPPORTED`, dan minimal satu aturan di `PSV-01..PSV-06` berstatus `FAILED`. |
| **`INCONCLUSIVE`** | Tidak `UNSUPPORTED` maupun `FAILED`, dan minimal satu aturan di `PSV-01..PSV-06` berstatus `INCONCLUSIVE`. |
| **`PASSED`** | Seluruh aturan `PSV-01..PSV-06` berstatus `PASSED` (atau `NOT_APPLICABLE` bila memang tidak berlaku, mis. nol derivasi). |

### Dimensi 2 — `mathematical_diagnostics` (Output `PSV-07`)
Disimpan sebagai atribut terpisah dan **tidak pernah** mengubah `specification_validation` dari `PASSED` menjadi `FAILED`:

```json
{
  "feasibility": "FEASIBLE | INFEASIBLE | UNKNOWN",
  "boundedness": "BOUNDED | UNBOUNDED | NOT_APPLICABLE | UNKNOWN",
  "cardinality_hint": "MULTIPLE | SINGLETON | EMPTY | UNKNOWN",
  "conflict_mus": ["R-MIN", "R-MAX"],
  "mus_minimality_verified": true
}
```

### Dimensi 3 — `user_confirmation` (Output `PSV-10`)
- **`CONFIRMED`**: `ConfirmationRecord` hadir, seluruh 3 hash (`source_sha256`, `psir_sha256`, `verification_report_sha256`) cocok, semua `proposed_assumption`, `open_questions`, `acknowledged_diagnostics`, dan `manual_review_overrides` (jika ada) lengkap.
- **`PENDING`**: belum ada `ConfirmationRecord`, atau masih ada asumsi/pertanyaan/diagnostik kritis yang belum disetujui pengguna.
- **`INVALIDATED`**: pernah ada `ConfirmationRecord`, tetapi salah satu dari 3 hash tidak lagi cocok (mutasi pasca-konfirmasi).

---

## 2. Matriks Keputusan & Routing PSVE Gate (*Fail-Closed*)

| `specification_validation` | `mathematical_diagnostics` | `user_confirmation` | Aksi Gate (`gate_action`) | Boleh Masuk MMVE? |
| --- | --- | --- | --- | :---: |
| `UNSUPPORTED` | *(apa pun)* | *(apa pun)* | **`BLOCK_UNSUPPORTED`** | **TIDAK** |
| `FAILED` | *(apa pun)* | *(apa pun)* | **`REPAIR_EXTRACTOR`** (kembalikan bukti gagal `PSV-01..06` ke ekstraktor) | **TIDAK** |
| `PASSED` | *(apa pun)* | `INVALIDATED` | **`RECONFIRM_REQUIRED`** (tampilkan diff & minta konfirmasi ulang) | **TIDAK** |
| `PASSED` | `FEASIBLE` + `BOUNDED` | `PENDING` | **`CLARIFY_OR_CONFIRM`** (tampilkan kartu `PSV-09` + pertanyaan `PSV-08`) | **TIDAK** |
| `PASSED` | `INFEASIBLE` atau `UNBOUNDED` | `PENDING` | **`ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM`** (tampilkan MUS / sinar + kartu `PSV-09`) | **TIDAK** |
| `INCONCLUSIVE` | *(apa pun)* | `PENDING` / `INVALIDATED` | **`MANUAL_REVIEW_REQUIRED`** (tampilkan item `INCONCLUSIVE` + kartu `PSV-09`; **jangan** auto-pass!) | **TIDAK** |
| `INCONCLUSIVE` | *(apa pun)* | `CONFIRMED` *(dengan `manual_review_overrides` lengkap)* | **`ALLOW_TO_MMVE_WITH_MANUAL_AUDIT`** (tandai *evidence_level = "human_reviewed_partial"*) | **YA** *(tercatat audit)* |
| **`PASSED`** | `FEASIBLE` / `INFEASIBLE` / `UNBOUNDED` | **`CONFIRMED`** | **`ALLOW_TO_MMVE`** (*evidence_level = "psve_verified_and_confirmed"*) | **YA** |

### Invarian Keamanan Keras PSVE Gate
1. **Fail-Closed Default:** selain dua baris terakhir (`ALLOW_TO_MMVE` dan `ALLOW_TO_MMVE_WITH_MANUAL_AUDIT`), `can_proceed_to_mmve` **wajib `False`**.
2. **Larangan Auto-Confirmation oleh LLM:** ekstraktor LLM tidak boleh mengisi `confirmation_record` atau mengubah `baseline.status` menjadi `"confirmed"` (identik dengan anti-self-confirmation di `extract_draft_psir`).
3. **Pemisahan Diagnostik:** `INFEASIBLE` (mis. `P14`) atau `UNBOUNDED` (mis. `P15`) **tidak pernah** mengembalikan `REPAIR_EXTRACTOR` apabila `PSV-01..06` lulus; sistem wajib menyajikannya kepada pengguna sebagai fakta matematis dari kebutuhan mereka.
4. **Anti-Tamper Handoff ke MMVE:** paket yang diserahkan ke MMVE menyertakan `psir`, `psir_sha256`, dan `confirmation_record_sha256`. MMVE memverifikasi ulang `sha256_canonical_json(psir) == confirmation_record.psir_sha256` sebelum menjalankan `verify_candidate` dan sebelum `solve_verified_llm_result`.

---

## 3. Matriks Ekspektasi Lengkap Benchmark Adversarial PSVE (`P01–P20`)

Setiap kasus berikut mengunci teks sumber yang sama (kecuali kasus khusus `P11–P16`, `P20` yang memiliki korpus sumber tetap masing-masing) dan menguji mutasi independen terhadap draft PSIR + Traceability Bundle:

| ID | Mutasi / Skenario | Modul Penangkap | Dimensi 1 (`Spec Val`) | Dimensi 2 (`Math Diag`) | Dimensi 3 (`Confirm`) | `gate_action` | Masuk MMVE? |
| --- | --- | --- | --- | --- | --- | --- | :---: |
| `P01` | PSIR sesuai kebutuhan + konfirmasi sah | Semua `PASSED` | `PASSED` | `FEASIBLE` / `BOUNDED` | `CONFIRMED` | `ALLOW_TO_MMVE` | **YA** |
| `P02` | Menghilangkan kapasitas mesin (`100`) | `PSV-02`, `PSV-03` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P03` | Menghilangkan kendala tenaga kerja (`80`) | `PSV-02`, `PSV-03` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P04` | Mengubah angka `100` menjadi `120` | `PSV-03` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P05` | Mengubah *"maksimal"* ($\le$) menjadi $\ge$ | `PSV-04` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P06` | Mengubah objektif `max` menjadi `min` | `PSV-04` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P07` | Mengubah domain kontinu (*"pecahan"*) jadi `integer` | `PSV-04` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P08` | Menambahkan kendala tanpa sumber | `PSV-01`, `PSV-03` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P09` | Memalsukan `source_quote` | `PSV-01` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P10` | Menukar profit A (`40000`) dan B (`30000`) | `PSV-04` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P11` | Salah konversi `500 g -> 5 kg` | `PSV-03`, `PSV-05` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P12` | Konversi benar `500 g -> 1/2 kg` (`DERIVED`) + konfirmasi | `PSV-03`, `PSV-05` | `PASSED` | `FEASIBLE` / `BOUNDED` | `CONFIRMED` | `ALLOW_TO_MMVE` | **YA** |
| `P13` | Mengabaikan angka `tahun 1998` (`IRRELEVANT`) + konfirmasi | `PSV-02`, `PSV-03` | `PASSED` | `FEASIBLE` / `BOUNDED` | `CONFIRMED` | `ALLOW_TO_MMVE` | **YA** |
| `P14` | Kebutuhan asli kontradiktif ($x \ge 150 \wedge x \le 100$) | `PSV-07`, `PSV-10` | `PASSED` | **`INFEASIBLE` (MUS)** | `PENDING` $\to$ `CONFIRMED` *(stlh ack)* | `ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM` $\to$ `ALLOW_TO_MMVE` | **YA** *(setelah ack)* |
| `P15` | Kebutuhan asli tak terbatas (*unbounded*) | `PSV-07`, `PSV-10` | `PASSED` | **`UNBOUNDED`** | `PENDING` $\to$ `CONFIRMED` *(stlh ack)* | `ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM` $\to$ `ALLOW_TO_MMVE` | **YA** *(setelah ack)* |
| `P16` | Domain variabel ambigu (tidak disebut) | `PSV-08` | `PASSED` | `FEASIBLE` / `BOUNDED` | `PENDING` (`open_questions`) | `CLARIFY_OR_CONFIRM` | TIDAK *(sampai dijawab)* |
| `P17` | Menambahkan asumsi tanpa persetujuan pengguna | `PSV-08`, `PSV-10` | `PASSED` | `FEASIBLE` / `BOUNDED` | `PENDING` (`proposed_assumption`) | `CLARIFY_OR_CONFIRM` | TIDAK |
| `P18` | Mengubah PSIR setelah konfirmasi dilakukan | `PSV-10` | `PASSED` | `FEASIBLE` / `BOUNDED` | **`INVALIDATED`** | `RECONFIRM_REQUIRED` | TIDAK |
| `P19` | `source_quote` valid persis, tetapi makna terbalik | `PSV-04` | `FAILED` | *(diag)* | `PENDING` | `REPAIR_EXTRACTOR` | TIDAK |
| `P20` | Kebutuhan di luar teori (nonlinear / stokastik) | `PSV-06` | **`UNSUPPORTED`** | `UNKNOWN` | `PENDING` | `BLOCK_UNSUPPORTED` | TIDAK |

---

## 4. Kriteria Siap Masuk PSVE Phase 5 (Implementasi)

Implementasi `src/mmve/psve/` pada Phase 5 wajib mematuhi seluruh kontrak berikut:
1. Validasi skema `schemas/psve/0.1.0.schema.json` memakai `jsonschema` Draft 2020-12.
2. Seluruh 10 modul `PSV-01..PSV-10` terpisah per tanggung jawab, tanpa dependensi LLM sama sekali.
3. Minimisasi MUS pada `PSV-07` memakai *deletion-based minimization* deterministik dengan bendera jujur `mus_minimality_verified`.
4. `PSV-09` memproduksi kartu penjelasan + contoh Z3 secara deterministik tanpa memanggil LLM.
5. Seluruh 20 kasus `P01–P20` diuji pada Phase 6 dengan target `0%` *false acceptance*, `0` *gate bypass*, dan `100%` *honest `INCONCLUSIVE`* pada kasus di luar aturan deterministik.
