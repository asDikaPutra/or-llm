# Protokol verifikasi formal dan evaluasi backend

Rancangan Fase 5 · 7 Desember 2026

Dokumen ini merancang protokol operasional untuk menjalankan *proof obligations* [Fase 4](mathematical_correctness.md), pencarian *counterexample*, reduksi kuantifier variabel bantu, re-validasi saksi secara independen, batas sumber daya, jejak audit, serta evaluasi kandidat backend formal seperti Z3 dan cvc5. Seluruh keputusan di sini menjaga sifat *solver-independent* pada level IR dan kontrak keras `UNKNOWN -> INCONCLUSIVE`.

---

## 1. Arsitektur protokol pencarian counterexample

Setiap pemeriksaan formal (`FRM-01` sampai `FRM-07` pada [katalog aturan](verification_rule_catalog.md#38-tahap-7--formal-verification-frm)) mengikuti alur delapan langkah yang sepenuhnya deterministik:

```mermaid
flowchart TD
  A[1. Kunci hash PSIR, MIR, dan profil] --> B[2. Instansiasi MIR ke sistem afin rasional]
  B --> C[3. Enkode kontrak PSIR ke predikat SMT-LIB]
  C --> D[4. Analisis variabel bantu & reduksi kuantifier]
  D --> E[5. Pilih logika SMT-LIB terkecil & emit skrip .smt2]
  E --> F[6. Eksekusi backend dengan batas waktu/memori]
  F -->|UNSAT| G[7a. Catat bukti dalam cakupan + cek vacuity]
  F -->|SAT + model w| H[7b. Konversi rasional eksak & re-validasi independen]
  F -->|UNKNOWN / timeout / error| I[7c. Kembalikan INCONCLUSIVE]
  H -->|Ketidakcocokan terkonfirmasi| J[8a. FAILED + counterexample tervalidasi]
  H -->|Tidak terkonfirmasi| K[8b. INCONCLUSIVE + bendera ENCODING_MISMATCH]
```

### 1.1 Pengkodean MIR dan kontrak PSIR ke SMT-LIB 2.x

1. **Instansiasi MIR (sisi kandidat):**
   - Setiap koordinat variabel hasil `MATH-08` dideklarasikan sebagai konstanta SMT bertipe `Real` (untuk `real`) atau `Int` (untuk `integer` dan `binary`, dengan tambahan asersi `(and (<= 0 v) (<= v 1))` untuk `binary`).
   - Seluruh koefisien rasional `p/q` dienkode eksak sebagai `(/ p q)` (atau konstanta bulat untuk `Int`), tanpa konversi *floating-point*.
   - **Portabilitas `QF_LIRA`/`LIRA`:** Sesuai standar [SMT-LIB](https://smt-lib.org/logics.shtml) dan catatan [Barbosa, 2024](https://hanielbarbosa.com/papers/fm2024.pdf), setiap suku `Int` yang dijumlahkan atau dibandingkan dengan suku `Real` wajib dibungkus eksplisit dengan `(to_real v)` agar skrip `.smt2` dapat dieksekusi lintas solver (Z3 maupun cvc5).

2. **Enkode kontrak PSIR (sisi spesifikasi — menjawab Pertanyaan Terbuka #1 Fase 4):**
   - Pada cakupan awal, setiap kontrak domain yang didukung (`production`, `shift_assignment`, `inventory`) memiliki **encoder logika eksplisit** yang diturunkan langsung dari definisi aturan PSIR (terpisah dari MIR):
     - **`production` (`QF_LRA`):** Deklarasikan `x_i : Real` untuk setiap $i\in P$. Predikat $P(x)$ adalah konjungsi $x_i \ge 0$, $x_i \le u_i$, dan $\sum_i a_{ri} x_i \le H_r$. Objektif $f_P(x) = \sum_i m_i x_i$.
     - **`shift_assignment` (`QF_LIA` / `QF_LIRA`):** Deklarasikan `x_{w,s} : Real` pada produk Kartesius $W\times S$ jika kandidat berpotensi merelaksasi ke kontinu (seperti `relax_binary_assign`), dengan aturan `SHIFT-INTEGRAL` dienkode sebagai `(or (= x_ws 0) (= x_ws 1))` (atau `Int` bila seluruh variabel kandidat integral). Aturan `SHIFT-AVAILABLE` memaksa `(= x_ws 0)` untuk $(w,s)\notin E_{\text{avail}}$; `SHIFT-COVER` memaksa $\sum_w x_{ws} = 1$; `SHIFT-ONE` memaksa $\sum_s x_{ws} \le 1$.
     - **`inventory` (`QF_LIRA`):** Deklarasikan `q_t : Real`, `y_t : Real` (dengan `(or (= y_t 0) (= y_t 1))` bila kandidat mungkin pecahan, atau `Int` jika keduanya integral), lalu definisikan suku stok acuan berantai secara langsung lewat `let`-binding (tanpa menambah variabel bebas ekstra):
       `s_ref_1 = (+ s0 q_1 (- d_1))`, `s_ref_2 = (+ s_ref_1 q_2 (- d_2))`, dst.
       Predikat $P(q,y)$ adalah konjungsi $q_t \ge 0$, $y_t\in\{0,1\}$, $(y_t = 0 \implies q_t = 0)$, $q_t \le C_t$, dan $s_{\text{ref},t} \ge 0$. Observasi $o_P(q,y) = (s_{\text{ref},1}, \dots, s_{\text{ref},T})$.
   - **Audit kesesuaian encoder terhadap oracle prosedural:** Setiap encoder PSIR **wajib** diuji secara diferensial terhadap oracle referensi ([reference_oracles.py](../fixtures/problem_spec/reference_oracles.py)) pada seluruh kasus fixture dan sampel *property-based* (lihat [strategi pengujian](test_strategy.md#2-arsitektur-test-oracle-independen)) agar bug penerjemahan tidak merusak jaminan bukti.
   - Kontrak domain yang belum memiliki encoder teraudit wajib mengembalikan status `INCONCLUSIVE` (`UNSUPPORTED_CONTRACT`), bukan melewati pemeriksaan formal.

### 1.2 Strategi reduksi variabel bantu untuk `PO-COMP` dan `PO-OBJ-EPI-ATTAIN`

Menjawab Pertanyaan Terbuka #2 Fase 4, MMVE menerapkan hierarki strategi bertingkat sebelum jatuh ke eliminasi kuantifier umum ($\exists x\,\forall y$):

| Urutan | Strategi | Kondisi berlaku | Logika yang dihasilkan |
| --- | --- | --- | --- |
| **1. Langsung bebas kuantifier (`direct_qf`)** | Tidak ada variabel bantu ($Y = \emptyset$). | `production`, `shift_assignment`. | `QF_LRA` / `QF_LIA` / `QF_LIRA` |
| **2. Eliminasi kesetaraan berantai otomatis (`triangular_witness`)** | Kendala kesetaraan kandidat membentuk sistem segitiga tak-siklis terhadap $y$: setiap $y_k$ dapat diekspresikan sebagai kombinasi afin eksak dari $x$ dan $y_1,\dots,y_{k-1}$ (dideteksi melalui *topological sort* graf dependensi kesetaraan, dengan koefisien $y_k$ tak nol dan tanpa pelanggaran domain integer). | `inventory` (`initial_balance` $\to s_1$, `subsequent_balance` $\to s_2$). | `QF_LRA` / `QF_LIA` / `QF_LIRA` (cukup untuk `PO-COMP`; perlu & cukup bila ketunggalan terkonfirmasi) |
| **3. Saksi eksplisit pada profil (`declared_witness`)** | Profil verifikasi mendeklarasikan ekspresi saksi afin/sepotong-sepotong $y = g(x)$ (berguna untuk *epigraph*, mis. $t = \max(a_1^\top x, a_2^\top x)$). | Formulasi Rezim 2 (*epigraph*) dengan fungsi saksi eksplisit. | `QF_LRA` / `QF_LIA` / `QF_LIRA` |
| **4. Ekspansi domain hingga kecil (`finite_expansion`)** | Seluruh variabel bantu sisa berdomain `binary` (atau `integer` berbatas sempit) dengan total kombinasi $|D_Y| \le 64$ *(usulan ambang default, $k \le 6$ biner)*. $\forall y\in D_Y:\ \neg\hat{M}(x,y)$ dikembangkan menjadi konjungsi hingga. | Model dengan sedikit variabel biner bantu tanpa kesetaraan segitiga. | `QF_LIA` / `QF_LIRA` |
| **5. Logika berkuantifier (`quantified_qe`)** | Tidak satu pun strategi 1–4 berlaku. Formula $\exists x\,\forall y$ dikirim ke solver SMT dengan batas waktu ketat. | Proyeksi umum MILP/LP/IP. | `LRA` / `LIA` / `LIRA` (rentan *timeout* $\to$ `INCONCLUSIVE`) |

*Keamanan strategi saksi (Strategi 2 & 3):* Jika $\Phi_{\text{comp-witness}} \equiv \exists x: P(x) \wedge \neg\hat{M}(x, g(x))$ bernilai `UNSAT`, maka completeness **terbukti penuh** (karena $g(x)$ adalah saksi valid bagi setiap $x\in F_P$). Sebaliknya, jika $\Phi_{\text{comp-witness}}$ bernilai `SAT` dengan kandidat $x^*$, MMVE **tidak boleh langsung** menyimpulkan completeness gagal sebelum memeriksa apakah ada $y^*$ lain yang memenuhi $\hat{M}(x^*, y^*)$ (yakni memecahkan $\exists y: \hat{M}(x^*, y)$ dengan $x^*$ tetap — satu kueri bebas kuantifier yang murah!). Hanya jika $\exists y: \hat{M}(x^*, y)$ bernilai `UNSAT`, barulah $x^*$ sah menjadi *counterexample* completeness.

### 1.3 Penjadwalan *proof obligations* dan batas sumber daya

Untuk memaksimalkan deteksi cacat cepat sekaligus menghemat sumber daya, kewajiban dijalankan berurutan dengan profil anggaran default *(usulan Fase 5 — nilai angka akan dikalibrasi secara empiris pada Fase 7)*:

| Urutan | Kewajiban | Alasan penjadwalan | Usulan batas waktu per kueri |
| --- | --- | --- | --- |
| 1 | `FRM-07` (`DIAG-NONEMPTY`) | Cepat mendeteksi irisan kosong ($F_P\cap F_M=\emptyset$) agar status *vacuous* segera diketahui. | 5 detik |
| 2 | `FRM-01` (`PO-SOUND`) | Selalu bebas kuantifier; menangkap penerimaan keputusan ilegal paling umum. | 15 detik |
| 3 | `FRM-03` (`PO-OBS`) & `FRM-04` (`PO-OBJ-DET`) | Selalu bebas kuantifier; mengonfirmasi ketunggalan variabel bantu/observasi sebelum `PO-COMP` dan `PO-OBJ-*`. | 15 detik |
| 4 | `FRM-02` (`PO-COMP`) | Memakai reduksi saksi bila tersedia; jika terpaksa berkuantifier (`LRA`/`LIA`/`LIRA`), diberi anggaran khusus dan tidak memblokir pengujian perilaku. | 15 detik (`QF_*`) / 30 detik (`LRA`/`LIA`/`LIRA`) |
| 5 | `FRM-05` (`PO-OBJ-PREF` / `EPI-*`) | Menduplikasi variabel ($x_1, x_2$), sedikit lebih besar daripada `PO-SOUND`. | 20 detik |
| 6 | `FRM-06` (`PO-OBJ-VAL`) | Bebas kuantifier tunggal; cepat bila `require_reported_value = true`. | 15 detik |
| 7 | `FRM-07` (`DIAG-TWO-POINTS`) | Mengonfirmasi `PO-OBJ-PREF` tidak vakum ($|F_P\cap F_M|\ge 2$). | 5 detik |

- **Batas global (usulan awal):** total anggaran formal 120 detik per kandidat dan batas memori proses solver 2 GiB (diisolasi pada subproses terpisah agar *OOM* atau *timeout* tidak menjatuhkan proses utama MMVE).
- **Determinisme:** *Random seed* solver dipatok konstan (mis. `seed = 0`), *multi-threading* solver dinonaktifkan secara default agar waktu dan hasil lebih reproduktif, serta batas sumber daya dicatat dalam laporan.

### 1.4 Re-validasi saksi `SAT` secara independen (wajib)

Setiap jawaban `SAT` dari backend formal **diperlakukan sebagai hipotesis**, bukan bukti final, sampai melewati prosedur berikut:

1. **Ekstraksi rasional eksak:** Baca nilai setiap variabel dari model solver sebagai bilangan bulat atau pecahan rasional `numerator/denominator` (tolak aproksimasi desimal tak eksak).
2. **Dekode ke ruang bisnis:** Terapkan pemetaan terbalik $\pi^{-1}$ untuk memperoleh keputusan bisnis $x^*$ (beserta observasi kandidat $y_o^*$ atau pasangan $(x_1^*, x_2^*)$ untuk preferensi).
3. **Evaluasi ganda independen:**
   - Jalankan oracle PSIR (`reference_oracles` / implementasi kontrak) pada $x^*$ dengan `fractions.Fraction`.
   - Jalankan evaluator MIR (independen dari encoder SMT) pada $(z_{\text{map}}^*, y^*)$ dengan `fractions.Fraction`.
   - Untuk `PO-COMP` pada $x^*$ yang melibatkan variabel bantu, pastikan pula verifikasi bahwa tidak ada $y^*$ valid (atau bila $Y=\emptyset$, pastikan evaluator MIR menolak $x^*$).
4. **Klasifikasi akhir:**
   - Bila ketidakcocokan yang diharapkan oleh kewajiban benar-benar terjadi secara eksak $\implies$ status **`FAILED`**, sertakan $x^*$ (dan alasan aturan PSIR/kendala MIR yang dilanggar) di laporan.
   - Bila evaluasi eksak **tidak** mengonfirmasi ketidakcocokan $\implies$ status **`INCONCLUSIVE`** dengan kode internal `ENCODING_MISMATCH` dan laporan kesalahan penerjemah.

---

## 2. Evaluasi kandidat backend formal

Sesuai prinsip *solver-independent* pada [PROJECT_CONTEXT.md](../PROJECT_CONTEXT.md), MMVE **tidak** mengikat representasi MIR atau PSIR ke API satu solver tertentu. Evaluasi berikut membandingkan kandidat backend berdasarkan dokumentasi dan literatur primer (belum ada hasil benchmark empiris lokal; pengukuran runtime dijadwalkan di Fase 7):

| Kriteria | **Z3** [de Moura & Bjørner, 2008] | **cvc5** [Barbosa et al., 2022] | **Adapter SMT-LIB 2.x (CLI generik)** |
| --- | --- | --- | --- |
| **Lisensi** | MIT | BSD-3-Clause | Bergantung binary solver yang dipanggil |
| **Dukungan `QF_LRA`, `QF_LIA`, `QF_LIRA`** | Matang, aritmetika rasional presisi arbitrer. | Matang, aritmetika rasional presisi arbitrer. | Standar lintas solver (Z3, cvc5, Yices, MathSAT). |
| **Dukungan `LRA`, `LIA`, `LIRA` berkuantifier** | Mendukung eliminasi kuantifier linear (`qe` tactic) dan instansiasi; berpotensi `unknown` pada MILP besar. | Mendukung `LRA`/`LIA`/`LIRA` dengan *counterexample-guided quantifier instantiation* (CEGQI). | Portabel via standar SMT-LIB, perilaku bergantung solver. |
| **Ekstraksi model rasional eksak** | Native via API Python (`z3-solver`: `as_fraction()`) dan keluaran SMT-LIB `(get-model)`. | Native via API Python (`cvc5`) dan keluaran SMT-LIB `(get-model)`. | Parsing S-expression keluaran `(get-model)` standar SMT-LIB. |
| **Sertifikat bukti `UNSAT`** | Mendukung log bukti internal Z3 (belum seragam lintas pemeriksa eksternal untuk seluruh taktik). | Mendukung keluaran bukti terstruktur (seperti format Alethe / LFSC) untuk audit eksternal independen. | Bergantung dukungan solver. |
| **Kontrol sumber daya** | Mendukung `timeout` (ms) dan `rlimit` (deterministik terhadap langkah internal). | Mendukung `tlimit` / `rlimit` per kueri. | Batas waktu & memori tingkat OS (subproses). |
| **Risiko *vendor lock-in*** | Sedang jika memakai AST Python Z3 langsung; rendah jika lewat emitter SMT-LIB. | Rendah–sedang. | Sangat rendah (standar terbuka [SMT-LIB](https://smt-lib.org/)). |

### Rekomendasi arsitektur backend *(Usulan Fase 5)*

1. **Lapisan tengah berbasis SMT-LIB 2.6/2.7:** MMVE selalu menghasilkan skrip `.smt2` kanonik terlebih dahulu sebagai artefak audit utama.
2. **Backend primer Fase 6 — Z3 (melalui subproses/adapter terisolasi):** Dipilih sebagai implementasi pertama karena kematangan distribusi Python (`z3-solver`), lisensi MIT, dukungan `rlimit`, dan ekstraksi pecahan rasional eksak.
3. **Backend sekunder (opsional untuk cross-check kritis) — cvc5:** Karena skrip `.smt2` sudah standar (termasuk `to_real` eksplisit), cvc5 dapat dipasang sebagai *cross-checker* independen untuk mengaudit klaim `UNSAT` penting atau menggantikan Z3 bila terjadi `UNKNOWN` pada formula berkuantifier (`LIRA`).

---

## 3. Reproduksibilitas dan jejak audit

Agar setiap klaim `PASSED_FORMALLY_VERIFIED` atau `FAILED` dapat diaudit ulang secara independen, setiap eksekusi formal menyimpan bundel metadata berikut:

- **Identitas masukan:** `problem_id@revision`, `instance_id`, `model_id`, dan hash SHA-256 berkas PSIR, MIR, dan profil verifikasi.
- **Artefak logika:** ID kewajiban (`FRM-*`), strategi reduksi kuantifier, logika SMT-LIB terpilih, dan skrip `.smt2` (atau hash SHA-256 + jalur berkas artefaknya).
- **Lingkungan solver:** Nama backend, versi tepat (mis. `z3 4.x.y`), *flag* baris perintah, *random seed*, serta batas waktu/`rlimit`/memori.
- **Hasil & validasi:** Status mentah backend (`sat`/`unsat`/`unknown`/`timeout`/`error`), waktu eksekusi (ms), saksi rasional mentah (jika `sat`), serta hasil re-validasi oracle PSIR dan evaluator MIR.

---

## 4. Catatan keputusan desain, literatur, dan keterbatasan

### 4.1 Dasar literatur

| Sumber | Kontribusi bagi protokol |
| --- | --- |
| Barrett, Fontaine, & Tinelli, *The SMT-LIB Standard* ([smt-lib.org](https://smt-lib.org/logics.shtml)) | Format pertukaran standar `.smt2`, definisi logika linear, dan semantik `sat`/`unsat`/`unknown`. |
| de Moura & Bjørner, *Z3: An Efficient SMT Solver*, TACAS 2008, LNCS 4963, hlm. 337–340 ([Microsoft Research](https://www.microsoft.com/en-us/research/publication/z3-an-efficient-smt-solver/)) | Kemampuan Z3 untuk teori aritmetika linear, kuantifier, dan generasi model. |
| Barbosa et al., *cvc5: A Versatile and Industrial-Strength SMT Solver*, TACAS 2022, LNCS 13243, hlm. 415–442 ([PDF](https://www-cs.stanford.edu/~preiner/publications/2022/BarbosaBBKLMMMN-TACAS22.pdf)) | Kemampuan cvc5 untuk CEGQI, portabilitas SMT-LIB, dan keluaran bukti untuk cross-checking. |
| Barbosa, *Satisfiability Modulo Theories: A Beginner's Tutorial*, FM 2024 ([PDF](https://hanielbarbosa.com/papers/fm2024.pdf)) | Aturan portabilitas `to_real` pada `QF_LIRA` lintas solver. |

### 4.2 Catatan keputusan desain

| Keputusan | Status, alternatif, dan catatan |
| --- | --- |
| Emitter `.smt2` kanonik + subproses solver terisolasi, dengan Z3 sebagai backend primer dan cvc5 sebagai cross-checker opsional | **Disetujui (Fase 5).** Alternatifnya memanggil API Z3 langsung tanpa `.smt2`, tetapi itu mengurangi portabilitas lintas solver dan menyulitkan audit eksternal. |
| Deteksi otomatis saksi fungsional melalui eliminasi kesetaraan segitiga (`triangular_witness`) sebelum memakai `LRA`/`LIA`/`LIRA` berkuantifier | **Disetujui (Fase 5).** Alternatifnya selalu mewajibkan deklarasi saksi manual di profil verifikasi (lebih merepotkan pengguna) atau langsung mengirim $\exists x\,\forall y$ (lebih rentan *timeout*). |
| Ambang ekspansi domain hingga $|D_Y| \le 64$ dan batas waktu default 5–30 detik per kewajiban | **Disetujui (Fase 5)** (bersifat dapat dikonfigurasi dan akan dikalibrasi secara empiris pada Fase 7). |
| Re-validasi rasional eksak wajib atas setiap model `SAT`, dengan bendera `ENCODING_MISMATCH` jika tidak terkonfirmasi | **Disetujui (sejak Fase 4)**, dirinci prosedurnya di Fase 5. |

### 4.3 Keterbatasan

1. **Trusted Computing Base (TCB):** Bukti `UNSAT` tetap bergantung pada kebenaran encoder PSIR, instansiator MIR, dan soundness solver SMT. Re-validasi saksi melindungi dari *false rejection* (`SAT` palsu), sedangkan *cross-checking* lintas solver (Z3 + cvc5) dan pengujian diferensial/mutasi (di [strategi pengujian](test_strategy.md)) memitigasi risiko *false acceptance* (`UNSAT` palsu).
2. **Skalabilitas `LIRA` berkuantifier:** Model MILP dengan banyak variabel bantu non-fungsional berpotensi besar mencapai *timeout* dan berakhir `INCONCLUSIVE`; protokol ini secara sadar memilih melaporkan `INCONCLUSIVE` daripada menurunkan standar bukti.
