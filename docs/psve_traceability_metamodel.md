# PSVE Fase 2 — Requirement Traceability Metamodel (`0.1.0`)

Dokumen ini mendefinisikan metamodel formal keterlacakan spesifikasi (*Requirement Traceability Metamodel*) untuk **Problem Specification Verification Engine (PSVE)**, beserta kontrak serialisasinya pada [schemas/psve/0.1.0.schema.json](../schemas/psve/0.1.0.schema.json).

Dokumen terkait: [Fondasi PSVE Fase 1](psve_foundation.md) · [Katalog Aturan PSVE Fase 3](psve_rule_catalog.md) · [Spesifikasi PSVE Gate Fase 4](psve_gate_specification.md) · [PSIR 0.1.0](problem_specification.md).

---

## 1. Prinsip Pemisahan Artefak

Persis seperti pemisahan `MIR` vs `Verification Specification` pada MMVE, **PSVE Traceability Bundle (`psve_trace_version: "0.1.0"`)** disimpan **terpisah** dari inti matematis PSIR:

- **PSIR (`problem_spec_version: "0.1.0"`)** tetap bersih: hanya memuat ruang keputusan, data, observasi, aturan kelayakan, objektif, asumsi, dan pertanyaan terbuka.
- **PSVE Traceability Bundle (`psve_trace_version: "0.1.0"`)** menyimpan korpus sumber terkunci, koordinat span karakter, disposisi 6-status, bukti derivasi eksak, tautan epistemik per aturan/objektif/medan keputusan, peta satuan data, serta `ConfirmationRecord` 3-hash.

Keuntungan pemisahan ini:
1. Oracle PSIR dan encoder SMT MMVE tidak tercemar metadata linguistik atau teks mentah.
2. Privacy Proxy dapat meredaksi seluruh teks sumber secara terpisah tanpa menyentuh struktur bukti keterlacakan lokal.
3. Mutasi pada PSIR atau sumber selalu dapat dideteksi secara deterministik melalui perbandingan hash.

---

## 2. Model Entitas dan Relasi (ER Diagram)

```mermaid
erDiagram
  SOURCE_CORPUS ||--o{ SOURCE_SPAN : contains
  SOURCE_SPAN ||--o{ DISPOSITION_RECORD : grounds
  SOURCE_SPAN }o--o{ DERIVATION_PROOF : inputs
  DISPOSITION_RECORD }o--o| DERIVATION_PROOF : verified_by
  SOURCE_SPAN }o--o{ REQUIREMENT_TRACE_LINK : supports
  SOURCE_SPAN }o--o{ OBJECTIVE_TRACE_LINK : supports
  SOURCE_SPAN }o--o{ DECISION_FIELD_LINK : supports
  CONFIRMATION_RECORD ||--|| SOURCE_CORPUS : binds_source_sha256
```

---

## 3. Definisi Formal Tujuh Objek Metamodel

### 3.1 `SourceCorpus`
Menyimpan masukan mentah pengguna secara *immutable*:

| Medan | Tipe | Invarian |
| --- | --- | --- |
| `source_id` | `identifier` | Unik dalam bundle; dirujuk oleh seluruh `SourceSpan`. |
| `kind` | `"user_prompt" \| "document" \| "table" \| "clarification_answer"` | Menjelaskan kanal asal kebutuhan (termasuk jawaban klarifikasi iterasi berikutnya). |
| `language` | `"id" \| "en" \| "mixed"` | Mengatur leksikon semantik deterministik pada `PSV-04`. |
| `text` | `string` (non-kosong) | Teks mentah kanonik (UTF-8 NFC). |
| `source_sha256` | `sha256Hex` | Wajib sama dengan `SHA-256(UTF-8(text))` — diverifikasi deterministik oleh `PSV-01`. |

*Hash korpus gabungan (`corpus_sha256`):* `sha256_canonical_json([{"source_id": s.source_id, "source_sha256": s.source_sha256} for s in sorted(sources)])`. Nilai inilah yang diikat ke `ConfirmationRecord.source_sha256`.

### 3.2 `SourceSpan`
Koordinat eksak potongan teks di dalam `SourceCorpus`:

| Medan | Tipe | Invarian Deterministik (`PSV-01`) |
| --- | --- | --- |
| `span_id` | `identifier` | Unik secara global dalam bundle. |
| `source_id` | `identifier` | Wajib ada pada `sources`. |
| `char_start`, `char_end` | `int` | $0 \le \text{char\_start} < \text{char\_end} \le \text{len}(\text{text})$. |
| `exact_quote` | `string` | Wajib memenuhi `source.text[char_start:char_end] == exact_quote` (persis karakter-per-karakter). |

### 3.3 `DispositionRecord` (Disposisi 6-Status)
Mencatat perlakuan setiap item informasi (`number`, `entity`, `clause`, `unit_phrase`) yang diekstrak dari `SourceCorpus`:

| `status` | Medan Wajib Tambahan | Arti Operasional |
| --- | --- | --- |
| **`MAPPED`** | `target_pointers` ($\ge 1$ JSON Pointer valid di PSIR) | Nilai/entitas/klausa dipetakan langsung ke PSIR. |
| **`DERIVED`** | `derivation_id` (valid di `derivations`) + `target_pointers` | Digunakan melalui transformasi matematis/konversi satuan eksak. |
| **`IRRELEVANT`** | `justification` (non-kosong) | Konteks non-optimasi (mis. *"berdiri tahun 1998"*) — tidak memicu *false rejection*, tetapi tetap ditampilkan pada ringkasan review. |
| **`AMBIGUOUS`** | `question_id` (harus ada di `psir.open_questions`) | Memiliki $\ge 2$ interpretasi formal; memblokir penguncian sampai terjawab. |
| **`UNMAPPED`** | *(tidak ada)* | Belum dipetakan dan belum dijustifikasi — memicu kegagalan `PSV-02`/`PSV-03`. |
| **`UNSUPPORTED`** | `justification` (non-kosong) | Kebutuhan nyata di luar LP/IP/MILP deterministik — memicu status `UNSUPPORTED` *fail-closed*. |

### 3.4 `DerivationProof`
Membuktikan transformasi rasional eksak antara nilai mentah pada teks dan nilai pada PSIR:

| `operation` | Rumus Verifikasi Eksak (`fractions.Fraction`) | Contoh |
| --- | --- | --- |
| `unit_conversion` | $\text{raw\_values}[0] \times \text{exact\_factor} = \text{target\_value}$, dan `exact_factor` cocok dengan tabel konversi `(raw_unit -> target_unit)` | `500 g` $\times 1/1000 =$ `1/2 kg` (`P12`) |
| `scale` | $\text{raw\_values}[0] \times \text{exact\_factor} = \text{target\_value}$ | `40 ribu` $\times 1000 =$ `40000` |
| `sum` | $\sum_i \text{raw\_values}[i] = \text{target\_value}$ | Shift pagi 40 + sore 40 = 80 jam |
| `difference` | $\text{raw\_values}[0] - \text{raw\_values}[1] = \text{target\_value}$ | Harga jual 90000 $-$ biaya 50000 = margin 40000 |
| `ratio` | $\text{raw\_values}[0] / \text{raw\_values}[1] = \text{target\_value}$ (penyebut $\neq 0$) | 100 unit / 50 jam = 2 unit/jam |
| `negation` | $-\text{raw\_values}[0] = \text{target\_value}$ | Penalti biaya |

### 3.5 `RequirementTraceLink`, `ObjectiveTraceLink`, & `DecisionFieldTraceLink`
Menghubungkan setiap elemen formal PSIR ke:
1. **`epistemic_origin`**: salah satu dari `explicit_requirement`, `logically_derived`, `domain_convention`, `proposed_assumption`, `unresolved_ambiguity`.
2. **`source_span_ids`**: wajib non-kosong jika `epistemic_origin == "explicit_requirement"`; boleh kosong hanya jika `proposed_assumption` (wajib menyebut `assumption_id` di `psir.assumptions`) atau `domain_convention` (wajib dicatat pada ringkasan review).
3. **`entity_value_bindings`**: daftar pasangan `{entity, target_pointer, expected_value}` untuk memungkinkan `PSV-04` memverifikasi bahwa koefisien produk A tidak tertukar dengan produk B (`P10`).

### 3.6 `data_units` (Anotasi Dimensi Data PSIR)
Peta opsional `JSON Pointer -> {base_unit: exponent}` (mis. `"/data/profit": {"IDR": 1, "unit": -1}`, `"/data/machine_hr": {"hr": 1, "unit": -1}`, `"/data/machine_cap": {"hr": 1}`) sehingga `PSV-05` dapat menjalankan analisis dimensional eksak langsung pada PSIR deklaratif *sebelum* MIR dibuat.

### 3.7 `ConfirmationRecord` (Pengikatan 3-Hash)
Mengikat persetujuan pengguna secara kriptografis terhadap:
- `source_sha256` (hash kanonik korpus sumber),
- `psir_sha256` (hash kanonik JSON PSIR),
- `verification_report_sha256` (hash kanonik laporan evaluasi PSVE yang ditinjau pengguna),
- `confirmed_assumptions` (seluruh ID asumsi `proposed` yang disetujui),
- `resolved_questions` (seluruh jawaban atas `open_questions`),
- `acknowledged_diagnostics` (pengakuan eksplisit atas `INFEASIBLE` / `UNBOUNDED` / `SINGLETON` / `IRRELEVANT_ITEMS_REVIEWED`), dan
- `manual_review_overrides` (jejak audit bila pengguna secara sadar meninjau item `INCONCLUSIVE`).

---

## 4. Contoh Kanonik Ringkas (Konversi Satuan `P12` & Angka Kontekstual `P13`)

```json
{
  "psve_trace_version": "0.1.0",
  "sources": [
    {
      "source_id": "src_1",
      "kind": "user_prompt",
      "language": "id",
      "text": "Berdiri 1998. Bahan per unit 500 gram, stok maksimal 10 kg.",
      "source_sha256": "<sha256_of_exact_text>"
    }
  ],
  "spans": [
    {"span_id": "sp_year", "source_id": "src_1", "char_start": 8, "char_end": 12, "exact_quote": "1998"},
    {"span_id": "sp_use", "source_id": "src_1", "char_start": 29, "char_end": 37, "exact_quote": "500 gram"},
    {"span_id": "sp_cap", "source_id": "src_1", "char_start": 39, "char_end": 58, "exact_quote": "stok maksimal 10 kg"}
  ],
  "dispositions": [
    {"item_id": "d_year", "item_kind": "number", "span_id": "sp_year", "raw_text": "1998", "normalized_rational": "1998", "status": "IRRELEVANT", "justification": "Tahun berdiri perusahaan; tidak memengaruhi kendala atau objektif."},
    {"item_id": "d_use", "item_kind": "number", "span_id": "sp_use", "raw_text": "500", "normalized_rational": "500", "status": "DERIVED", "target_pointers": ["/data/mat_kg"], "derivation_id": "drv_g_to_kg"},
    {"item_id": "d_cap", "item_kind": "number", "span_id": "sp_cap", "raw_text": "10", "normalized_rational": "10", "status": "MAPPED", "target_pointers": ["/data/mat_cap_kg"]}
  ],
  "derivations": [
    {
      "derivation_id": "drv_g_to_kg",
      "source_span_ids": ["sp_use"],
      "raw_values": ["500"],
      "raw_unit": "g",
      "operation": "unit_conversion",
      "exact_factor": "1/1000",
      "target_pointer": "/data/mat_kg",
      "target_value": "1/2",
      "target_unit": "kg"
    }
  ],
  "requirement_links": [
    {"requirement_id": "R-MAT", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_use", "sp_cap"]}
  ],
  "objective_link": {"objective_id": "OBJ-MAIN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_cap"]},
  "decision_field_links": [
    {"field_id": "qty", "domain_origin": "unresolved_ambiguity", "source_span_ids": [], "question_id": "Q-DOM"}
  ]
}
```
