# Formalisasi kebenaran model matematis

Rancangan Fase 4 · 7 Desember 2026

Dokumen ini memformalkan kebenaran formulasi kandidat [MIR 0.1.0](mir_specification.md) terhadap [spesifikasi masalah formal (PSIR 0.1.0)](problem_specification.md) dalam cakupan LP, IP, dan MILP deterministik dari [metamodel Fase 1](mathematical_model_metamodel.md). Fokusnya adalah definisi *proof obligations*, proyeksi variabel bantu, cakupan parameter, semantik numerik, pemisahan kebenaran formulasi dari sifat solusi, serta teori logika dan batas jaminan verifikasi.

---

## 1. Ruang keputusan, instansiasi, dan relasi pemetaan

Untuk satu instans dengan data tetap $\theta$, spesifikasi masalah (PSIR) yang telah terkonfirmasi mendefinisikan:

- **Ruang keputusan bisnis** $X$ yang dibangun dari medan pada `decision_space` beserta tipe dan satuannya.
- **Predikat kelayakan acuan** $P(x;\theta)$ pada $x\in X$, yang merupakan konjungsi seluruh aturan wajib pada `requirements`, sehingga himpunan layak acuan adalah
  $$F_P(\theta) = \{\, x \in X \mid P(x;\theta) \,\}.$$
- **Ukuran objektif acuan** $f_P(\cdot;\theta): F_P(\theta)\to\mathbb{R}$ beserta arah optimasi $\sigma_P\in\{\min,\max\}$ dan indikator pelaporan nilai `require_reported_value`.
- **Observasi turunan** $o_P(\cdot;\theta): F_P(\theta)\to O$ untuk setiap besaran pada `observations` (misalnya `stock_end_kg` pada contoh persediaan).

Di sisi kandidat, sebuah dokumen MIR 0.1.0 yang telah lulus validasi skema dan semantik statis diinstansiasi menjadi ruang koordinat $Z$, domain variabel $D_Z$, batas eksplisit, sistem kendala afin $M(z;\theta)$, objektif afin $f_M(z;\theta)$, dan arah $\sigma_M\in\{\min,\max\}$.

Karena kandidat dapat memakai struktur indeks berbeda (misalnya hanya pasangan yang diizinkan) atau menambahkan variabel internal dan observasi, pemetaan keputusan $\pi$ mempartisi koordinat kandidat menjadi $z = (z_{\text{map}}, y)$ dengan $y\in Y$ sebagai vektor variabel bantu atau observasi, lalu mendefinisikan relasi pemetaan $\Gamma_\pi(x, z_{\text{map}})$:

| Mode pemetaan | Definisi formal relasi $\Gamma_\pi(x, z_{\text{map}})$ | Peran dalam proyeksi |
| --- | --- | --- |
| `direct` | Korespondensi satu-satu $x_k = z_k$ pada setiap kunci deklarasi dengan konversi satuan eksak (jika dinyatakan) dan kompatibilitas domain. | Koordinat keputusan inti. |
| `zero_outside_support` | Untuk setiap kunci $k$ pada sumbu bisnis, $x_k = z_k$ bila $k\in S_M$ (dukungan kandidat) dan $x_k = 0$ bila $k\notin S_M$. | Menolak keputusan bisnis bernilai tak nol di luar dukungan kandidat. |
| `derived_observation` | Koordinat kandidat $y_o$ merupakan bagian dari $y\in Y$ dan tidak membentuk identitas $x\in X$; dibandingkan terpisah terhadap $o_P(x;\theta)$. | Diproyeksikan untuk kelayakan, diuji terpisah melalui `PO-OBS`. |
| `auxiliary` *(disetujui Fase 4)* | Variabel internal kandidat (mis. *slack*, *epigraph*, biner aktivasi tambahan) yang tidak dipetakan ke `decision_space` maupun `observations`. | Diproyeksikan melalui $\exists y\in Y$ untuk kelayakan. |

Gabungkan kelayakan instans kandidat dengan relasi pemetaan menjadi predikat terangkat:

$$\hat{M}(x, y; \theta) \equiv \exists z_{\text{map}}:\ \Gamma_\pi(x, z_{\text{map}}) \wedge M(z_{\text{map}}, y; \theta).$$

Untuk pemetaan deterministik (`direct` dan `zero_outside_support`), $z_{\text{map}}$ ditentukan secara tunggal oleh $x$, sehingga $\hat{M}(x, y;\theta)$ dapat ditulis langsung tanpa kuantifier tambahan atas $z_{\text{map}}$. Himpunan layak kandidat pada ruang keputusan bisnis $X$ didefinisikan sebagai **proyeksi** ke $X$:

$$F_M(\theta) = \operatorname{proj}_X(\hat{M}) = \{\, x \in X \mid \exists y \in Y:\ \hat{M}(x, y; \theta) \,\}.$$

---

## 2. Formalisasi kebenaran formulasi dan proof obligations

Untuk menyatukan arah optimasi `min` dan `max` secara ringkas, definisikan faktor tanda $s(\min) = +1$ dan $s(\max) = -1$, lalu bentuk skor minimisasi ternormalisasi:

$$\tilde{f}_P(x;\theta) = s(\sigma_P)\, f_P(x;\theta), \qquad \tilde{f}_M(x, y;\theta) = s(\sigma_M)\, f_M(x, y;\theta).$$

Dengan konvensi ini, $x_1$ lebih disukai secara ketat daripada $x_2$ menurut spesifikasi jika dan hanya jika $\tilde{f}_P(x_1;\theta) < \tilde{f}_P(x_2;\theta)$, dan seri (*tie*) jika dan hanya jika $\tilde{f}_P(x_1;\theta) = \tilde{f}_P(x_2;\theta)$.

### 2.1 Prasyarat sebelum proof obligations dijalankan

Proof obligations pada bagian ini hanya sah menghasilkan bukti `PASSED` jika seluruh prasyarat berikut terpenuhi:

1. **Baseline spesifikasi terkonfirmasi:** PSIR berstatus `baseline.status = "confirmed"`, tidak memiliki `open_questions` berstatus `open`, dan seluruh `assumptions` berstatus `confirmed`. Jika belum, hasil verifikasi wajib `INCONCLUSIVE`.
2. **Keabsahan dokumen MIR:** Kandidat lulus seluruh pemeriksaan skema dan semantik statis [MIR 0.1.0](mir_specification.md#6-pemeriksaan-dan-versi-kontrak).
3. **Kesesuaian pemetaan dan satuan:** Setiap medan `decision_space` memiliki pemetaan valid dengan tipe dan dimensi satuan yang kompatibel; jika satuan objektif berbeda tetapi kompatibel secara dimensi, faktor konversi rasional eksak $\kappa > 0$ harus dinyatakan eksplisit.

### 2.2 Katalog proof obligations

Setiap proof obligation dirumuskan dalam bentuk **formula pencarian pelanggaran (refutation)**. Hasil `UNSAT` membuktikan tidak adanya pelanggaran dalam cakupan dan pengkodean yang dinyatakan; hasil `SAT` menghasilkan kandidat contoh penyangkal yang **wajib** divalidasi ulang dengan evaluator eksak.

#### A. Soundness, completeness, dan kesetaraan himpunan layak

- **Soundness** ($F_M(\theta) \subseteq F_P(\theta)$ — kandidat tidak menerima keputusan yang dilarang spesifikasi):
  $$\Phi_{\text{sound}}(\theta) \equiv \exists x \in X,\ \exists y \in Y:\ \hat{M}(x, y; \theta) \wedge \neg P(x; \theta).$$
  Perhatikan bahwa sekalipun terdapat variabel bantu $y\in Y$, $\Phi_{\text{sound}}$ **tetap eksistensial murni** (bebas alternasi kuantifier) karena $(\exists y\,\hat{M}(x,y)) \wedge \neg P(x) \iff \exists y\,(\hat{M}(x,y)\wedge\neg P(x))$.

- **Completeness** ($F_P(\theta) \subseteq F_M(\theta)$ — kandidat tidak menolak keputusan yang diperbolehkan spesifikasi):
  $$\Phi_{\text{comp}}(\theta) \equiv \exists x \in X:\ P(x; \theta) \wedge \forall y \in Y:\ \neg \hat{M}(x, y; \theta).$$
  Berbeda dari soundness, keberadaan variabel bantu umum $y\in Y$ menimbulkan **alternasi kuantifier** $\exists x\,\forall y$. Dalam praktik pemodelan LP/IP/MILP, terdapat tiga kasus reduksi penting yang menghilangkan atau menyederhanakan alternasi ini:
  1. **Tanpa variabel bantu** ($Y = \emptyset$, seperti contoh produksi dan penugasan sif): $\Phi_{\text{comp}}$ menyusut menjadi formula bebas kuantifier $\exists x\in X:\ P(x;\theta) \wedge \neg\hat{M}(x;\theta)$.
  2. **Variabel bantu terdefinisi fungsional** ($y = g(x;\theta)$, seperti `stock_kg` pada contoh persediaan di mana $s_1 = s_0 + q_1 - d_1$ dan $s_2 = s_1 + q_2 - d_2$): jika terdapat fungsi saksi rasional-afin $g(x;\theta)$, maka ketidakpuasan formula bebas kuantifier
     $$\Phi_{\text{comp-witness}}(\theta) \equiv \exists x \in X:\ P(x; \theta) \wedge \neg \hat{M}(x, g(x;\theta); \theta)$$
     adalah **syarat cukup** untuk completeness. Bila dipadukan dengan ketunggalan $y$ (`PO-OBS` atau bukti $\forall x, y: \hat{M}(x,y)\implies y = g(x)$), kondisi tersebut menjadi **syarat perlu dan cukup**.
  3. **Variabel bantu berdomain hingga kecil** (misalnya sejumlah kecil variabel biner $y \in \{0,1\}^k$): $\forall y\in\{0,1\}^k:\ \neg\hat{M}(x,y)$ dapat dikembangkan menjadi konjungsi hingga berukuran $2^k$, namun pendekatan ini cepat meledak secara eksponensial sehingga dibatasi oleh kebijakan sumber daya.

- **Feasible Region Equivalence** ($F_M(\theta) = F_P(\theta)$): terpenuhi jika dan hanya jika `PO-SOUND` dan `PO-COMP` keduanya `UNSAT`.

#### B. Kesesuaian observasi turunan

Bila kandidat melaporkan koordinat $y_o$ yang dipetakan dengan mode `derived_observation` ke observasi acuan $o_P(x;\theta)$:

$$\Phi_{\text{obs}}(\theta) \equiv \exists x \in X,\ \exists y \in Y:\ P(x;\theta) \wedge \hat{M}(x, y;\theta) \wedge y_o \neq o_P(x;\theta).$$

Formula ini bersifat eksistensial murni. Jika `UNSAT`, setiap pasangan $(x,y)$ yang layak pada spesifikasi dan kandidat dijamin melaporkan observasi yang persis sama dengan acuan.

#### C. Kesesuaian objektif

Perbandingan objektif dilakukan pada irisan himpunan layak $F(\theta) = F_P(\theta) \cap F_M(\theta)$. Bila variabel bantu $y$ muncul di dalam $f_M(x, y; \theta)$, MMVE membedakan dua rezim perumusan:

**Rezim 1 — Objektif deterministik terhadap $x$** (seperti `inventory`, di mana stok $s_t$ ditentukan tunggal oleh rencana $(q, y)$):

1. **Determinisme objektif atas variabel bantu** (`PO-OBJ-DET`):
   $$\Phi_{\text{obj-det}}(\theta) \equiv \exists x\in X,\ \exists y_1, y_2\in Y:\ P(x;\theta)\wedge \hat{M}(x,y_1;\theta)\wedge \hat{M}(x,y_2;\theta)\wedge f_M(x,y_1;\theta)\neq f_M(x,y_2;\theta).$$
   Jika `UNSAT`, nilai objektif kandidat terdefinisi tunggal untuk setiap $x\in F(\theta)$.

2. **Kesetaraan preferensi dan seri** (`PO-OBJ-PREF`):
   Urutan preferensi dan seri dipertahankan bila untuk setiap $x_1, x_2\in F(\theta)$ berlaku $\operatorname{sgn}(\tilde{f}_P(x_1)-\tilde{f}_P(x_2)) = \operatorname{sgn}(\tilde{f}_M(x_1,y_1)-\tilde{f}_M(x_2,y_2))$. Formula pelanggarannya bersifat eksistensial murni:
   $$\begin{aligned}
   \Phi_{\text{pref}}(\theta) \equiv \exists x_1, x_2\in X,\ \exists y_1, y_2\in Y:\ & P(x_1;\theta)\wedge \hat{M}(x_1,y_1;\theta)\wedge P(x_2;\theta)\wedge \hat{M}(x_2,y_2;\theta) \\
   & \wedge \Big[\big(\tilde{f}_P(x_1;\theta) < \tilde{f}_P(x_2;\theta) \wedge \tilde{f}_M(x_1,y_1;\theta) \ge \tilde{f}_M(x_2,y_2;\theta)\big) \\
   & \quad \vee \big(\tilde{f}_P(x_1;\theta) = \tilde{f}_P(x_2;\theta) \wedge \tilde{f}_M(x_1,y_1;\theta) \neq \tilde{f}_M(x_2,y_2;\theta)\big)\Big].
   \end{aligned}$$
   *(Kasus $\tilde{f}_P(x_1) > \tilde{f}_P(x_2) \wedge \tilde{f}_M(x_1,y_1) \le \tilde{f}_M(x_2,y_2)$ tercakup oleh simetri pertukaran $(x_1,y_1)\leftrightarrow(x_2,y_2)$.)*
   Transformasi afin positif $\tilde{f}_M = \alpha \tilde{f}_P + \beta$ dengan $\alpha > 0$ membuat $\Phi_{\text{pref}}$ bernilai `UNSAT` karena mempertahankan urutan dan seri.

3. **Kesetaraan nilai objektif yang dilaporkan** (`PO-OBJ-VAL`, wajib saat `objective.require_reported_value = true`):
   Dengan faktor konversi satuan $\kappa > 0$ (bernilai $1$ bila satuan sama),
   $$\Phi_{\text{val}}(\theta) \equiv \exists x\in X,\ \exists y\in Y:\ P(x;\theta)\wedge \hat{M}(x,y;\theta)\wedge \kappa\, f_M(x,y;\theta) \neq f_P(x;\theta).$$
   Perhatikan bahwa `PO-OBJ-VAL` bersama kesesuaian arah ($\sigma_M = \sigma_P$) secara logis mengimplikasikan `PO-OBJ-DET` dan `PO-OBJ-PREF`, tetapi **tidak sebaliknya** (contohnya pergeseran konstanta $+1$ rupiah pada mutasi `shift_reported_margin`).

**Rezim 2 — Objektif *epigraph* / proyeksi optimal** *(disetujui Fase 4 untuk linearisasi seperti nilai mutlak atau minimax, mis. $\min t$ dengan $t \ge x$ dan $t \ge -x$)*:

Pada formulasi *epigraph*, satu keputusan $x$ sengaja memiliki banyak nilai $y$ yang layak (mis. $t > |x|$), namun optimasi atas $y$ memaksa nilai efektif $f_M^{\text{eff}}(x) = \operatorname{opt}_{\sigma_M}\{ f_M(x,y;\theta) \mid \hat{M}(x,y;\theta) \}$. Untuk kasus ini `PO-OBJ-DET` tidak berlaku, dan kesetaraan nilai objektif efektif dipecah menjadi dua kewajiban:

- **Keabsahan batas** (`PO-OBJ-EPI-BOUND`, eksistensial murni): tidak ada pasangan layak yang menghasilkan skor lebih baik dari nilai acuan:
  $$\Phi_{\text{epi-bound}}(\theta) \equiv \exists x\in X,\ \exists y\in Y:\ P(x;\theta)\wedge \hat{M}(x,y;\theta)\wedge \kappa\,\tilde{f}_M(x,y;\theta) < \tilde{f}_P(x;\theta).$$
- **Ketercapaian nilai** (`PO-OBJ-EPI-ATTAIN`, mengandung $\exists x\,\forall y$ kecuali tersedia saksi $y = g(x)$): untuk setiap $x\in F_P(\theta)$, terdapat $y$ layak yang mencapai nilai acuan:
  $$\Phi_{\text{epi-attain}}(\theta) \equiv \exists x\in X:\ P(x;\theta)\wedge \forall y\in Y:\ \big(\hat{M}(x,y;\theta) \implies \kappa\,\tilde{f}_M(x,y;\theta) > \tilde{f}_P(x;\theta)\big).$$

#### D. Diagnosis vacuity (kewajiban pendamping)

Jika $F(\theta) = \emptyset$, maka `PO-OBS`, `PO-OBJ-DET`, `PO-OBJ-PREF`, dan `PO-OBJ-VAL` seluruhnya `UNSAT` secara vakum (*vacuously true*). Demikian pula jika $|F(\theta)| = 1$, maka `PO-OBJ-PREF` selalu `UNSAT` secara vakum bahkan ketika arah objektif terbalik. Oleh karena itu, laporan verifikasi wajib menyertakan dua diagnosis pendamping:

- `DIAG-NONEMPTY`: $\exists x,y:\ P(x;\theta)\wedge \hat{M}(x,y;\theta)$ (memeriksa apakah $F(\theta)\neq\emptyset$).
- `DIAG-TWO-POINTS`: $\exists x_1,y_1,x_2,y_2:\ P(x_1)\wedge \hat{M}(x_1,y_1)\wedge P(x_2)\wedge \hat{M}(x_2,y_2)\wedge x_1\neq x_2$ (memeriksa apakah perbandingan preferensi non-vakum).

| ID Kewajiban | Makna yang dibuktikan jika `UNSAT` | Struktur kuantifier | Kondisi aktif |
| --- | --- | --- | --- |
| `PO-SOUND` | $F_M(\theta) \subseteq F_P(\theta)$ | $\exists x,\exists y$ (bebas alternasi) | Selalu wajib |
| `PO-COMP` | $F_P(\theta) \subseteq F_M(\theta)$ | $\exists x\,\forall y$ (atau $\exists x$ bila $Y=\emptyset$ / ada saksi $g(x)$) | Selalu wajib |
| `PO-OBS` | $y_o = o_P(x)$ pada $F(\theta)$ | $\exists x,\exists y$ | Jika ada `derived_observation` |
| `PO-OBJ-DET` | $f_M(x,y)$ tunggal untuk tiap $x\in F(\theta)$ | $\exists x,\exists y_1,\exists y_2$ | Jika $y$ muncul di $f_M$ (Rezim 1) |
| `PO-OBJ-PREF` | Urutan preferensi dan seri setara pada $F(\theta)$ | $\exists x_1,y_1,x_2,y_2$ | Selalu wajib (Rezim 1) |
| `PO-OBJ-VAL` | $\kappa f_M(x,y) = f_P(x)$ pada $F(\theta)$ | $\exists x,\exists y$ | Jika `require_reported_value = true` |
| `PO-OBJ-EPI-BOUND` / `ATTAIN` | $\operatorname{opt}_y \kappa\tilde{f}_M(x,y) = \tilde{f}_P(x)$ | $\exists x,y$ / $\exists x\,\forall y$ | Jika memakai variabel *epigraph* (Rezim 2) |
| `DIAG-NONEMPTY` / `TWO-POINTS` | Mendeteksi apakah bukti objektif/observasi vakum | $\exists$ | Selalu dilaporkan bersama hasil |

---

## 3. Proyeksi variabel bantu, cakupan parameter, dan semantik numerik

### 3.1 Proyeksi variabel bantu

Dalam pemrograman integer dan linear, menambahkan variabel bantu (*extended formulation*) adalah teknik standar untuk merepresentasikan struktur lintas periode, fungsi linear sepotong-sepotong, atau relasi logis, di mana himpunan layak yang sebenarnya adalah proyeksi polihedron/himpunan campuran ke ruang keputusan asli [Conforti, Cornuéjols, & Zambelli, 2014].

Membandingkan ruang $(x,y)$ secara langsung dengan $x$ tidak sah karena dua alasan:

1. **Kesalahan penolakan (false rejection):** Sebuah kandidat yang sah bisa menambahkan variabel *slack* atau status internal yang tidak ada di PSIR; tidak adanya pemetaan satu-satu bukan berarti kandidat salah.
2. **Kesalahan penerimaan atau ketidaklengkapan saksi:** Menguji hanya satu nilai $y$ tetap pada suatu $x$ dapat menyembunyikan pelanggaran soundness (jika ada $y'$ lain yang membuat $(x,y')$ diterima kandidat padahal $x\notin F_P$), atau keliru menolak completeness (jika $y$ yang dicoba tidak memenuhi $\hat{M}(x,y)$ padahal ada $y'$ lain yang memenuhi).

Karena itu, MMVE memisahkan secara eksplisit:

- **Proyeksi kelayakan** melalui $\exists y\in Y$ pada $F_M = \operatorname{proj}_X(\hat{M})$,
- **Keterikatan observasi** melalui `PO-OBS` ketika variabel bantu tersebut juga berperan sebagai keluaran terukur (`derived_observation`),
- **Efek pada objektif** melalui `PO-OBJ-DET` (untuk variabel status deterministik) atau pasangan `PO-OBJ-EPI-*` (untuk variabel *epigraph*).

Pada contoh persediaan (`inventory`), `stock_kg` adalah variabel tambahan dibandingkan keputusan bisnis `(order_kg, slot_open)`. Pada kandidat dasar, persamaan `initial_balance` dan `subsequent_balance` menentukan `stock_kg` secara tunggal dari `(order_kg, slot_open)`, sehingga proyeksi $\exists s$ dapat diverifikasi tanpa alternasi kuantifier memakai saksi $g(q)$ sekaligus diuji ketunggalannya dengan `PO-OBS`. Ketika `subsequent_balance` dihapus (`drop_second_balance`), `stock_kg[P2]` kehilangan keterikatan fungsionalnya, yang segera memicu kegagalan pada `PO-SOUND`, `PO-OBS`, dan `PO-OBJ-DET`.

### 3.2 Cakupan parameter

Setiap klaim kebenaran wajib menyatakan **tingkat cakupan parameternya** secara eksplisit:

| Tingkat cakupan | Apa yang tetap dan apa yang bervariasi | Konsekuensi matematis dan logika | Status di MMVE |
| --- | --- | --- | --- |
| **Tingkat 1 — Instans tetap** ($\theta = \theta_0$) | Himpunan indeks berhingga dan seluruh nilai parameter tetap pada $\theta_0$. | Seluruh ekspresi MIR dan aturan PSIR tereduksi menjadi atom linear berkoefisien rasional konkret. Bukti **hanya** berlaku untuk `instance_id` tersebut. | **Disetujui** (cakupan awal). |
| **Tingkat 2 — Struktur indeks tetap, parameter simbolik** ($\theta \in \Theta$) | Himpunan indeks tetap; nilai parameter bervariasi dalam wilayah asumsi $\Theta$ (mis. $d_t \ge 0, C_t > 0$). | Bila parameter hanya muncul secara aditif (ruas kanan $b$ atau konstanta $d_t$), formula tetap linear (`LRA`/`LIA`/`LIRA`). Namun jika parameter simbolik mengalikan variabel keputusan (mis. $m_i x_i$ atau $C_t y_t$), muncul suku **bilinear** $\theta_k x_j$, yang keluar dari aritmetika linear ke `NRA` atau `NIA`/`NIRA`. | **Usulan riset lanjutan** (di luar cakupan awal; membutuhkan deklarasi wilayah $\Theta$). |
| **Tingkat 3 — Himpunan indeks arbitrer** ($\forall N \in \mathbb{N}$) | Ukuran himpunan indeks bervariasi (mis. horizon $T=\{1,\dots,N\}$ untuk semua $N$). | Memerlukan induksi matematis atau teori *array*/fungsi tak terinterpretasi dengan kuantifier; tidak dapat diputuskan secara otomatis secara umum oleh SMT linear. | **Di luar cakupan MMVE awal.** |

Implikasi praktis untuk laporan verifikasi: klaim pada Tingkat 1 tidak boleh ditulis sebagai *"model terbukti benar untuk semua data"*, melainkan *"terbukti setara terhadap spesifikasi `problem_id@revision` pada instans tetap `instance_id`"*.

### 3.3 Semantik numerik

MMVE membedakan dua dunia numerik agar tidak terjadi pencampuran bukti eksak dengan aproksimasi numerik:

1. **Semantik eksak verifier (PSIR, MIR, dan proof obligations):**
   - Seluruh koefisien dan konstanta adalah bilangan rasional eksak $\mathbb{Q}$.
   - Domain variabel keputusan adalah `real` ($\mathbb{R}$), `integer` ($\mathbb{Z}$), dan `binary` ($\{0,1\}\subset\mathbb{Z}$).
   - **Sifat saksi rasional (*rational witness property*):** Dalam aritmetika linear berkoefisien rasional (`QF_LRA`, `QF_LIA`, `QF_LIRA`), setiap formula yang *satisfiable* atas $\mathbb{R}^p \times \mathbb{Z}^q$ selalu memiliki model saksi di $\mathbb{Q}^p \times \mathbb{Z}^q$ (karena simpul atau titik interior sel polihedral rasional selalu memiliki koordinat rasional). Konsekuensinya, setiap contoh penyangkal yang ditemukan backend SMT eksak dapat direpresentasikan secara eksak sebagai string rasional `numerator/denominator` dan divalidasi ulang oleh oracle tanpa galat pembulatan.

2. **Semantik aproksimasi solver optimasi (Fase 9, dibedakan sejak Fase 4):**
   - Solver LP/MILP industri pada umumnya bekerja dengan *floating-point* IEEE-754 serta memakai toleransi kelayakan primal $\varepsilon_p$, dual $\varepsilon_d$, integritas $\varepsilon_{\text{int}}$, dan *MIP gap* relatif $\varepsilon_{\text{gap}}$.
   - Akibatnya, solusi yang dilaporkan `OPTIMAL` oleh solver belum tentu memenuhi $P(x;\theta)$ secara eksak (bisa melanggar kendala atau integritas sebesar $\le \varepsilon$), dan sebaliknya instans yang terverifikasi benar secara eksak tetap bisa mengalami ketidakstabilan numerik (*ill-conditioning*) saat dikompilasi ke solver.
   - Karena itu, verifikasi formulasi eksak di MMVE (Fase 4–6) tidak menggantikan verifikasi solusi independen pasca-solver (Fase 9).

---

## 4. Pemisahan kebenaran formulasi, kelayakan, keterbatasan, dan optimalitas

Keempat konsep berikut bersifat **independen secara matematis** dan tidak boleh saling dipertukarkan:

| Konsep | Objek yang dinilai | Definisi formal | Contoh hubungan lintas konsep |
| --- | --- | --- | --- |
| **Kebenaran formulasi** | Pasangan $(M, P)$ | $F_M = F_P$ beserta kesesuaian observasi dan objektif terhadap $P$. | Relasi kesetaraan semantik antara kandidat dan spesifikasi; tidak menentukan apakah $F_P$ kosong atau terbatas. |
| **Kelayakan (*feasibility*)** | Satu formulasi ($F_P$ atau $F_M$) | $F_M \neq \emptyset$ (layak) vs $F_M = \emptyset$ (*infeasible*). | Model **benar** bisa *infeasible* bila $P$ sendiri kontradiktif (mis. $d_1=10, s_0=1, C_1=5$, atau baris $0=1$ pada [integer_empty_sum.json](../fixtures/mir/valid/integer_empty_sum.json)). Model **salah** bisa tetap layak. |
| **Keterbatasan (*boundedness*)** | Pasangan $(F_M, \tilde{f}_M)$ | $\inf_{x\in F_M} \tilde{f}_M(x) > -\infty$ (terbatas) vs $-\infty$ (*unbounded*). | Model **benar** bisa *unbounded* jika $P$ memang tidak menetapkan batas atas (menjadi sinyal untuk meninjau ulang $P$, bukan bukti $M$ menyimpang dari $P$). |
| **Optimalitas (*optimality*)** | Satu solusi $x^*\in F_M$ terhadap $M$ | $x^*\in F_M$ dan $\forall x\in F_M:\ \tilde{f}_M(x^*)\le \tilde{f}_M(x)$. | Solusi optimal dari model yang **salah** bisa tidak layak bagi $P$, suboptimal bagi $P$, atau bahkan **kebetulan sama** dengan solusi optimal $P$ meski formulasinya tidak *sound*! |

### Mengapa kesamaan solusi optimal bukan bukti kebenaran formulasi

Dua contoh konkret dari fixture proyek ini menunjukkan ketajaman pemisahan tersebut (diverifikasi dengan aritmetika rasional eksak):

1. **Mutasi `widen_limit_A` pada produksi (LP):** Mengubah batas atas produk A dari $3$ kg menjadi $4$ kg membuat model **tidak *sound*** (menerima keputusan terlarang $(4,0)$). Namun karena titik optimal sejati berada di perpotongan kapasitas mesin dan tenaga kerja $(8/3, 8/3)$ dengan margin $\text{Rp}\,56\,000/3 \approx \text{Rp}\,18\,666{,}67$, batas $x_A\le 3$ tidak aktif di titik optimal. Akibatnya, solver tetap mengembalikan solusi optimal yang persis sama $(8/3, 8/3)$! Kesamaan solusi optimal menyembunyikan bug formulasi yang langsung muncul jika margin berubah atau keputusan $(4,0)$ dievaluasi.
2. **Mutasi `relax_binary_assign` pada penugasan sif (IP):** Merelaksasi `assign` dari `binary` menjadi `real` pada $[0,1]$ tetap menghasilkan solusi optimal biner `(B, morning), (A, evening)` dengan biaya $\text{Rp}\,3\,000$ pada solver LP simpul karena sifat *total unimodularity* matriks penugasan bipartit. Namun formulasi tetap **tidak *sound*** karena himpunan layaknya menerima rencana pecahan $x_{ws} = 1/2$ untuk keempat pasangan (biaya $\text{Rp}\,5\,000$).

Sebaliknya, pada **`tighten_limit_A`** ($u_A = 2$), model **tetap *sound***, layak, dan terbatas, tetapi **tidak *complete***: keputusan layak $(5/2, 5/2)$ dan titik optimal sejati $(8/3, 8/3)$ terpotong, sehingga solusi optimal kandidat turun menjadi $(2,3)$ dengan margin $\text{Rp}\,17\,000$. Pada **`drop_activation`** di persediaan, model menjadi tidak *sound* dan menghasilkan solusi "optimal" semu $q=(2,4), y=(0,0), s=(0,0)$ berbiaya $\text{Rp}\,12\,000$ — jauh lebih murah daripada optimal sejati $\text{Rp}\,23\,000$, tetapi ilegal karena memesan saat slot tertutup.

---

## 5. Teori logika, decidability, batas sumber daya, dan semantik `UNKNOWN`

### 5.1 Pemetaan ke teori logika SMT-LIB

Berdasarkan standar [SMT-LIB](https://smt-lib.org/logics.shtml), setiap kombinasi kelas model MIR dan bentuk *proof obligation* dipetakan ke logika terkecil yang mencukupi:

| Kelas MIR & bentuk kewajiban | Logika SMT-LIB | Decidability teoritis | Karakteristik kompleksitas & praktik | Status dukungan MMVE |
| --- | --- | --- | --- | --- |
| LP (`real`), bebas alternasi (`PO-SOUND`, `PO-OBJ-*`, `PO-COMP` tanpa aux / dengan saksi) | `QF_LRA` | **Decidable** | Konjungsi tunggal polinomial; dengan struktur Boolean dari $\neg P(x)$ menjadi NP-complete [Kroening & Strichman, 2016]. | **Target utama Fase 5–6** |
| IP / biner (`integer`/`binary`), bebas alternasi | `QF_LIA` | **Decidable** | NP-complete (aritmetika linear integer bebas kuantifier). | **Target utama Fase 5–6** |
| MILP (`real` + `integer`/`binary`), bebas alternasi | `QF_LIRA` | **Decidable** | NP-complete (kombinasi Simplex rasional dan percabangan/potongan integer). | **Target utama Fase 5–6** |
| LP dengan alternasi kuantifier $\exists x\,\forall y$ (`PO-COMP` / `PO-OBJ-EPI-ATTAIN` umum) | `LRA` | **Decidable** | Eliminasi kuantifier linear real (Fourier–Motzkin / *virtual substitution*); kasus terburuk eksponensial ganda. | **Didukung terbatas** (utamakan reduksi saksi bila ada) |
| IP dengan alternasi kuantifier $\exists x\,\forall y$ | `LIA` | **Decidable** | Aritmetika Presburger / metode Cooper; kompleksitas kasus terburuk sangat tinggi pada banyak variabel. | **Didukung terbatas** (rentan *timeout*) |
| MILP dengan alternasi kuantifier $\exists x\,\forall y$ | `LIRA` | **Decidable** | Eliminasi kuantifier campuran real–integer [Weispfenning, 1999]; secara praktis sangat rentan *timeout* untuk ukuran non-trivial. | **Didukung terbatas** (wajib batas sumber daya ketat) |
| Parametrik bilinear kontinu saja ($\theta_k x_j$, $x_j\in\mathbb{R}$) | `QF_NRA` / `NRA` | **Decidable** | *Cylindrical Algebraic Decomposition*; eksponensial ganda [Barbosa, 2024]. | **Di luar cakupan awal** |
| Parametrik bilinear integer/campuran ($\theta_k x_j$, $x_j\in\mathbb{Z}$) | `QF_NIA` / `NIA` / `NIRA` | **Undecidable** | Terkait Masalah Kesepuluh Hilbert (Matiyasevich); tidak ada prosedur keputusan umum yang lengkap [Barbosa, 2024]. | **Di luar cakupan** (hanya *bounded search* / pengujian) |
| Himpunan indeks berukuran arbitrer ($\forall N$) | Logika tingkat lanjut / induksi | **Undecidable** secara umum | Tidak terwakili sebagai instans berhingga MIR 0.1.0. | **Di luar cakupan awal** |

*Catatan standar SMT-LIB:* Pada spesifikasi formal `QF_LIRA` standar SMT-LIB, beberapa implementasi mensyaratkan konversi eksplisit `to_real` saat mencampur suku `Int` dan `Real` dalam satu penjumlahan linear [Barbosa, 2024]. Adapter Fase 5–6 harus menghasilkan `to_real` secara eksplisit agar portabel lintas solver SMT.

### 5.2 Batas sumber daya dan kontrak hasil tri-state

*Decidable* secara teoritis **tidak** berarti cepat atau selalu selesai dalam batas waktu nyata. Setiap pemanggilan backend formal wajib dibatasi oleh anggaran waktu (*timeout*), batas memori, dan batas langkah solver, serta dipetakan secara ketat sebagai berikut:

| Hasil backend | Tindakan wajib MMVE | Status akhir kewajiban |
| --- | --- | --- |
| `UNSAT` | Catat logika, versi backend, instans, asumsi, dan status `DIAG-NONEMPTY`/`DIAG-TWO-POINTS`. | `PASSED` *(dalam cakupan dan pengkodean yang dinyatakan; tandai jika vakum)* |
| `SAT` + model $w$ | **Validasi ulang independen:** konversi $w$ ke rasional eksak, evaluasi $P(x;\theta)$ lewat oracle PSIR dan $\hat{M}(x,y;\theta)$ lewat evaluator MIR. | `FAILED` jika ketidakcocokan terkonfirmasi oleh evaluasi eksak; jika **tidak** terkonfirmasi, hasilkan `INCONCLUSIVE` dengan bendera *encoding mismatch* (cacat pada penerjemah MMVE). |
| `UNKNOWN`, *timeout*, *memout*, logika tidak didukung, atau PSIR belum `confirmed` | Jangan lakukan promosi status dan jangan menebak hasil. Laporkan alasan dan cakupan bukti parsial (mis. hasil pengujian eksplisit bila ada) secara terpisah. | `INCONCLUSIVE` |

**Aturan keras (invarian keamanan):**
1. Status `UNKNOWN` **tidak pernah** dianggap bukti kebenaran dan **tidak pernah** dipetakan ke `PASSED`.
2. Lolos pengujian pada himpunan kasus hingga (seperti 21 kasus pada Fase 3) dilaporkan sebagai bukti pengujian (*testing evidence*), **bukan** bukti universal `UNSAT`.
3. Contoh penyangkal dari `SAT` tidak pernah dipercaya mentah-mentah sebelum lulus pemeriksaan ulang aritmetika rasional eksak terhadap oracle dan evaluator MIR.

---

## 6. Contoh positif dan negatif pada fixture proyek

Tabel berikut merangkum perilaku *proof obligations* pada tiga instans tetap Fase 1–3 beserta seluruh mutasi pada [verification.json](../fixtures/problem_spec/verification.json) dan dua kasus batas tambahan. Seluruh nilai numerik dan contoh penyangkal di bawah ini telah diperiksa dengan aritmetika rasional eksak.

### 6.1 Contoh positif (seluruh kewajiban relevan `UNSAT`, non-vakum)

| Kandidat & PSIR | Logika target | `PO-SOUND` | `PO-COMP` | `PO-OBS` | `PO-OBJ-PREF` | `PO-OBJ-VAL` | Catatan ruang & proyeksi |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [production.json](../fixtures/mir/valid/production.json) | `QF_LRA` | `UNSAT` | `UNSAT` | `N/A` | `UNSAT` | `UNSAT` | $Y=\emptyset$, pemetaan `direct`, optimal $(8/3, 8/3)$, margin $\text{Rp}\,56\,000/3$. |
| [shift_assignment.json](../fixtures/mir/valid/shift_assignment.json) | `QF_LIA` | `UNSAT` | `UNSAT` | `N/A` | `UNSAT` | `UNSAT` | $Y=\emptyset$, pemetaan `zero_outside_support`, optimal `(B,morning),(A,evening)` biaya $\text{Rp}\,3\,000$. |
| [inventory.json](../fixtures/mir/valid/inventory.json) | `QF_LIRA` | `UNSAT` | `UNSAT` *(saksi $g(q)$)* | `UNSAT` | `UNSAT` | `UNSAT` | $y=(s_1,s_2)$ terdefinisi tunggal oleh neraca; `PO-OBJ-DET` juga `UNSAT`; optimal $q=(2,4), y=(1,1)$ biaya $\text{Rp}\,23\,000$. |

### 6.2 Contoh negatif (kewajiban yang memicu `SAT` beserta saksi eksak)

| Kasus / Mutasi | Kewajiban yang gagal (`SAT`) | Contoh penyangkal eksak | Kewajiban yang tetap `UNSAT` (dan mengapa penting) |
| --- | --- | --- | --- |
| `production`: `widen_limit_A` ($u_A=4$) | `PO-SOUND` | $x=(4,0)$: diterima $M$, ditolak $P$ (`PROD-LIMIT`). | `PO-COMP`, `PO-OBJ-PREF`, `PO-OBJ-VAL` tetap `UNSAT`; solusi optimal tetap $(8/3,8/3)$. |
| `production`: `tighten_limit_A` ($u_A=2$) | `PO-COMP` | $x=(5/2,5/2)$: diterima $P$, ditolak $M$. | `PO-SOUND`, `PO-OBJ-PREF`, `PO-OBJ-VAL` tetap `UNSAT`. |
| `production`: `shift_reported_margin` ($+1$ Rp) | `PO-OBJ-VAL` | $x=(5/2,5/2)$: $f_M=\text{Rp}\,17\,501 \neq f_P=\text{Rp}\,17\,500$. | `PO-SOUND`, `PO-COMP`, dan **`PO-OBJ-PREF`** tetap `UNSAT` (preferensi & seri tidak berubah). |
| `shift_assignment`: `relax_binary_assign` | `PO-SOUND` | $x_{ws}=1/2\ \forall(w,s)\in E$: diterima $M$, ditolak $P$ (`SHIFT-INTEGRAL`). | `PO-COMP` tetap `UNSAT`; solusi LP simpul masih sama dengan optimal IP. |
| `inventory`: `drop_activation` | `PO-SOUND` | $q=(2,4), y=(1,0)$ dengan $s=(0,0)$: diterima $M$, ditolak $P$ (`INV-CLOSED`). | `PO-COMP` dan `PO-OBS` pada $F$ tetap `UNSAT`. |
| `inventory`: `reverse_goal` (`max`) | `PO-OBJ-PREF` | Pasangan `no_carry` ($\text{Rp}\,23\,000$) vs `carry` ($\text{Rp}\,25\,000$): arah preferensi terbalik. | `PO-SOUND`, `PO-COMP`, `PO-OBS`, dan **`PO-OBJ-VAL`** (nilai mentah sama) tetap `UNSAT`. |
| `inventory`: `drop_second_balance` | `PO-SOUND`, `PO-OBS`, `PO-OBJ-DET`, `PO-OBJ-VAL` | `PO-SOUND`: $q=(2,0),y=(1,0),s=(0,0)$ melanggar `INV-DEMAND`. `PO-OBS`/`PO-OBJ-DET`: pada `no_carry`, $s=(0,1)$ diterima $M$ dengan stok $1\neq 0$ dan biaya $\text{Rp}\,24\,000\neq \text{Rp}\,23\,000$. | `PO-COMP` tetap `UNSAT` (menghapus kendala hanya memperluas himpunan layak). |
| *Konseptual:* Spesifikasi *infeasible* ($d_1=10, s_0=1, C_1=5$) dengan $M$ yang setara | Tidak ada kegagalan formulasi (`PO-SOUND` & `PO-COMP` `UNSAT`) | — | `DIAG-NONEMPTY` = `UNSAT` ($F_P=F_M=\emptyset$): laporan wajib menandai **himpunan layak kosong / bukti objektif vakum**, bukan mengklaim model siap dipakai tanpa peninjauan kebutuhan. |
| *Konseptual:* Baseline PSIR berstatus `draft` / pertanyaan `INV-Q1` masih `open` | Tidak dijalankan sebagai bukti | — | Seluruh kewajiban menghasilkan **`INCONCLUSIVE`** karena prasyarat konfirmasi belum terpenuhi. |

*Catatan batas verifikasi contoh:* Seluruh contoh penyangkal konkret dan nilai objektif pada tabel di atas diverifikasi dengan aritmetika rasional eksak, sedangkan hasil `UNSAT` universal pada Tabel 6.1 merupakan hasil analisis matematis atas formulasi instans dan belum dieksekusi oleh backend SMT terotomatisasi (dijadwalkan pada Fase 5–6).

---

## 7. Catatan keputusan desain, literatur, dan keterbatasan

### 7.1 Dasar literatur

| Sumber | Kontribusi bagi Fase 4 |
| --- | --- |
| Barrett, Fontaine, & Tinelli, *The SMT-LIB Standard* ([Logics](https://smt-lib.org/logics.shtml), [spesifikasi logika](https://smt-lib.org/logics-all.shtml)) | Definisi resmi logika `QF_LRA`, `QF_LIA`, `QF_LIRA`, `LRA`, `LIA`, `LIRA`, `NRA`, dan `NIA` beserta kontrak hasil `sat`/`unsat`/`unknown`. |
| Barbosa, *Satisfiability Modulo Theories: A Beginner's Tutorial*, FM 2024 ([PDF](https://hanielbarbosa.com/papers/fm2024.pdf)) | Karakteristik `QF_LRA`/`QF_LIA`/`QF_LIRA`, keharusan kehati-hatian pencampuran tipe `Int`/`Real`, decidability `QF_NRA`, dan undecidability `QF_NIA`. |
| Weispfenning, *Mixed Real-Integer Linear Quantifier Elimination*, ISSAC 1999, hlm. 129–136 | Decidability eliminasi kuantifier pada aritmetika linear campuran real–integer (`LIRA`) yang mendasari proyeksi umum $\exists x\,\forall y$. |
| Kroening & Strichman, *Decision Procedures: An Algorithmic Point of View*, edisi ke-2, Springer (2016) | Prosedur keputusan untuk aritmetika linear, kombinasi teori, dan formula berkuantifier dalam verifikasi otomatis. |
| Conforti, Cornuéjols, & Zambelli, *Integer Programming*, Springer (2014) & *Extended Formulations in Combinatorial Optimization* ([PDF](https://www.andrew.cmu.edu/user/gc0v/webpub/ExtendedFormulation.pdf)) | Teori formulasi diperluas (*extended formulations*) dan proyeksi ke ruang keputusan asli. |
| Huth & Ryan, *Logic in Computer Science: Modelling and Reasoning about Systems*, edisi ke-2 (2004) | Fondasi validitas, satisfiability, refutasi melalui negasi, dan hubungan antara bukti formal dan model penyangkal. |

### 7.2 Catatan keputusan desain

| Keputusan | Status, alternatif, dan catatan |
| --- | --- |
| Fokus awal pada **instans tetap** (Tingkat 1: `QF_LRA`, `QF_LIA`, `QF_LIRA`) | **Disetujui (sejak Fase 1).** Alternatif verifikasi parametrik penuh (Tingkat 2) memunculkan suku bilinear $\theta_k x_j$ yang keluar dari aritmetika linear ke `NRA`/`NIA`. |
| Memisahkan `PO-OBJ-PREF` (urutan dan seri) dari `PO-OBJ-VAL` (nilai eksak) | **Disetujui (Fase 4).** Alternatifnya hanya memeriksa nilai eksak, tetapi itu akan menolak reformulasi yang sah seperti penghapusan konstanta aditif saat pelaporan nilai tidak diwajibkan. |
| Membedakan Rezim 1 (objektif deterministik atas $y$ lewat `PO-OBJ-DET`) dan Rezim 2 (*epigraph* lewat `PO-OBJ-EPI-BOUND` + `ATTAIN`) | **Disetujui (Fase 4).** Alternatifnya menyamakan semua variabel bantu sebagai *epigraph* (selalu memaksa $\exists x\,\forall y$), padahal kasus seperti `inventory` jauh lebih sederhana jika variabel status terdefinisi fungsional. |
| Menambahkan mode `auxiliary` pada pemetaan keputusan di luar `derived_observation` | **Disetujui (Fase 4)** (akan diselaraskan ke kontrak Verification Specification di Fase 5). Memungkinkan variabel *slack*/biner internal tanpa memaksanya muncul sebagai observasi PSIR. |
| Memprioritaskan reduksi bebas kuantifier (saksi fungsional $y=g(x)$) sebelum memanggil `LRA`/`LIA`/`LIRA` berkuantifier | **Disetujui (Fase 4).** Alternatifnya langsung mengirim $\exists x\,\forall y$ ke SMT solver, yang jauh lebih berisiko *timeout* pada MILP. |
| Mewajibkan `DIAG-NONEMPTY`, `DIAG-TWO-POINTS`, dan re-validasi rasional eksak atas setiap saksi `SAT` | **Disetujui (Fase 4).** Mencegah klaim *vacuous pass* dan melindungi dari bug penerjemahan ke backend SMT. |

### 7.3 Keterbatasan dan pertanyaan terbuka menuju Fase 5

1. **Penerjemahan PSIR ke logika formal:** Pada Fase 3, aturan PSIR dievaluasi oleh oracle prosedural per kontrak domain (`production`, `shift_assignment`, `inventory`). Fase 5 perlu menetapkan bagaimana setiap kontrak domain (atau bahasa ekspresi spesifikasi yang lebih umum) dikodekan menjadi formula SMT-LIB yang dapat diaudit dan diuji kesesuaiannya terhadap oracle prosedural.
2. **Penemuan saksi fungsional $y=g(x)$:** Untuk `PO-COMP` pada model dengan variabel bantu deterministik (mis. `stock_kg`), Fase 5 perlu menentukan apakah saksi $g(x)$ diturunkan otomatis dari kendala kesetaraan berantai (*triangular equality elimination*) atau dinyatakan secara eksplisit pada profil verifikasi.
3. **Batas ukuran instans dan anggaran sumber daya:** Ambang batas *timeout*, memori, dan fallback dari verifikasi formal ke pengujian perilaku akan dirancang pada protokol verifikasi Fase 5 dan dievaluasi secara empiris pada Fase 7.
4. **Batas jaminan fundamental:** Bahkan ketika seluruh *proof obligations* Fase 4 berstatus `UNSAT` dan non-vakum, bukti tersebut hanya menjamin kesesuaian kandidat MIR terhadap spesifikasi formal PSIR pada instans, asumsi, dan semantik eksak yang dinyatakan — bukan bahwa PSIR sudah menangkap seluruh realitas bisnis atau bahwa solver *floating-point* bebas dari galat numerik.
