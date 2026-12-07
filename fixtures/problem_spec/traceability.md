# Keterlacakan kebutuhan dan MIR

Matriks merujuk ke spesifikasi dan MIR pada instans Fase 1. ID pada kolom kasus serta pemeriksaan berasal dari [Verification Specification](verification.json). Kolom MIR memakai ID deklarasi dan nama medan agar tautan dapat ditinjau ketika posisi komponen dalam JSON berubah.

## Produksi

[PSIR produksi](production.json) · [MIR produksi](../mir/valid/production.json)

| Kebutuhan atau tujuan | Aturan atau ukuran acuan | Komponen MIR | Pemeriksaan dan kasus |
| --- | --- | --- | --- |
| `PROD-NONNEG` | `nonnegative_quantity` | `production_kg.lower` | `PROD-FEAS`, `negative` |
| `PROD-LIMIT` | `within_product_limit` | `production_kg.upper` dan parameter `limit` | `PROD-FEAS`, `above_product_limit` dan `fractional` |
| `PROD-CAPACITY` | `within_resource_capacity` | `capacity_limit` untuk setiap anggota `resources` | `PROD-FEAS`, `above_capacity` dan `capacity_boundary` |
| `PROD-MARGIN` | `total_margin` | Objektif `objective` dengan arah `max` | `PROD-VALUE`, `fractional` dengan mutasi `shift_reported_margin`. `PROD-PREF`, `production_order` dan `production_tie`. |

`quantity_kg[product]` dipetakan langsung ke `production_kg[product]`, dalam kg. `products` dan `resources` mengisi himpunan dengan nama sama. `capacity_hours[resource]` mengisi `capacity[resource]`. `hours_per_kg[product][resource]` mengisi `usage[resource,product]` dengan urutan kunci dibalik. `max_output_kg[product]` mengisi `limit[product]` dan `margin_idr_per_kg[product]` mengisi `margin[product]`. Asumsi satu periode dan kuantitas dapat dibagi mendasari indeks produk dan domain real.

## Penugasan sif

[PSIR penugasan](shift_assignment.json) · [MIR penugasan](../mir/valid/shift_assignment.json)

| Kebutuhan atau tujuan | Aturan atau ukuran acuan | Komponen MIR | Pemeriksaan dan kasus |
| --- | --- | --- | --- |
| `SHIFT-INTEGRAL` | `whole_assignment` | `assign.domain` | `SHIFT-FEAS`, `fractional_shifts` |
| `SHIFT-AVAILABLE` | `worker_available` | Himpunan `eligible`, dukungan `assign`, dan pemetaan nol di luar dukungan | `SHIFT-FEAS`, `unavailable` dan `low_cost` |
| `SHIFT-COVER` | `one_worker_per_shift` | `cover_shift` untuk setiap anggota `shifts` | `SHIFT-FEAS`, `missing_shift` |
| `SHIFT-ONE` | `at_most_one_shift` | `one_shift_per_worker` untuk setiap anggota `workers` | `SHIFT-FEAS`, `same_worker` |
| `SHIFT-COST` | `total_shift_fee` | Objektif `objective` dengan arah `min` | `SHIFT-VALUE`, `low_cost`. `SHIFT-PREF`, `shift_cost_order`. |

`assignment_share[worker,shift]` dipetakan ke `assign[worker,shift]` pada dukungan kandidat. Koordinat di luar dukungan bernilai nol pada dekode. PSIR memakai ruang pekerja kali sif untuk menilai rencana yang berisi penugasan terlarang. `workers` dan `shifts` mengisi himpunan dengan nama sama. `available_shifts[worker]` dipasangkan dengan pekerjanya untuk membentuk `eligible`. `fee_idr[worker][shift]` mengisi `shift_cost[worker,shift]`. Domain kandidat memakai penugasan utuh sesuai asumsi satu hari.

## Persediaan

[PSIR persediaan](inventory.json) · [MIR persediaan](../mir/valid/inventory.json)

| Kebutuhan, tujuan, atau observasi | Aturan atau ukuran acuan | Komponen MIR | Pemeriksaan dan kasus |
| --- | --- | --- | --- |
| `INV-NONNEG` | `nonnegative_order` | `order_kg.lower` | `INV-FEAS`, `negative_order` |
| `INV-SLOT` | `binary_slot` | `open_slot.domain` | `INV-FEAS`, `fractional_slot` |
| `INV-CLOSED` | `closed_slot_has_no_order` | `order_when_open`, ketika slot bernilai nol | `INV-FEAS`, `closed_slot` |
| `INV-CAPACITY` | `within_order_capacity` | `order_when_open` dan `order_capacity` | `INV-FEAS`, `over_capacity` dan `no_carry` |
| `INV-DEMAND` | `demand_satisfied_on_time` | `initial_balance`, `subsequent_balance`, dan `stock_kg.lower` | `INV-FEAS`, `early_shortage` |
| `INV-COST` | `total_inventory_cost` | Objektif `objective` dengan arah `min` | `INV-VALUE`, `positive_final_stock`. `INV-PREF`, `inventory_cost_order`. |
| `stock_end_kg` | `remaining_stock` | `stock_kg`, `initial_balance`, dan `subsequent_balance` | `INV-STOCK`, `carry` dan `no_carry` dengan mutasi `drop_second_balance`. |

`order_kg[t]` dan `slot_open[t]` dipetakan langsung ke `order_kg[t]` dan `open_slot[t]`. Acuan menghitung `stock_end_kg[t]` dari rencana dan membandingkannya dengan `stock_kg[t]` yang dilaporkan. Daftar kronologis `periods` mengisi anggota `periods` dan membentuk pasangan bertetangga pada `precedence`. `initial_stock_kg` mengisi `initial_stock`. `demand_kg`, `capacity_kg`, `setup_idr`, `purchase_idr_per_kg`, dan `holding_idr_per_kg` masing-masing mengisi `demand`, `order_capacity`, `setup_cost`, `purchase_cost`, dan `holding_cost`. Asumsi penerimaan sebelum permintaan dan pembawaan sisa stok mendasari kedua neraca.

Biaya untuk slot terbuka dengan pesanan nol tercantum dalam aturan acuan dan rumus kandidat. Instans persediaan ini membutuhkan pesanan positif di kedua periode untuk setiap rencana yang layak. Pemeriksaan perilaku atas kasus slot terbuka dengan pesanan nol memerlukan instans tambahan dengan permintaan dan kapasitas yang sesuai.
