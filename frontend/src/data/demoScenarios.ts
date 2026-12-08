import type {
  AuditLogRecord,
  GenerateAndSolveResponse,
  JobRecord,
  PSIRRevisionRecord,
  PSVEConfirmedHandoff,
  PSVEDraftExtractionResult,
  PSVEReport,
  PrivacyPreviewResponse,
  TraceBundle,
} from '../types/mmve';

export interface DemoScenarioPreset {
  id: 'PE01' | 'PE02' | 'PE03' | 'PE04';
  badge: string;
  label: string;
  shortDesc: string;
  userRequirements: string;
  extraction: PSVEDraftExtractionResult;
  expectedSolve: GenerateAndSolveResponse;
}

export async function sha256Hex(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function spanOf(text: string, spanId: string, quote: string): {
  span_id: string;
  source_id: string;
  char_start: number;
  char_end: number;
  exact_quote: string;
} {
  const idx = text.indexOf(quote);
  const start = idx >= 0 ? idx : 0;
  return {
    span_id: spanId,
    source_id: 'src_user',
    char_start: start,
    char_end: start + quote.length,
    exact_quote: quote,
  };
}

const PE01_TEXT =
  'Perusahaan memproduksi produk A dan produk B. Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit. Satu unit A perlu 2 jam mesin dan 1 jam tenaga kerja. Satu unit B perlu 1 jam mesin dan 2 jam tenaga kerja. Kapasitas mesin maksimal 100 jam. Kapasitas tenaga kerja maksimal 80 jam. Jumlah produksi boleh berupa bilangan pecahan dan tidak boleh negatif. Maksimalkan keuntungan perusahaan.';

const PE02_TEXT =
  'Perusahaan berdiri pada tahun 1998. Perusahaan memproduksi produk X dan produk Y. Setiap unit X membutuhkan 500 gram bahan baku dan memberikan keuntungan Rp20.000. Setiap unit Y membutuhkan 1 kilogram bahan baku dan memberikan keuntungan Rp30.000. Total bahan baku tersedia maksimal 10 kilogram. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan perusahaan.';

const PE03_TEXT =
  'Perusahaan wajib memproduksi minimal 150 unit produk A, tetapi kapasitas maksimum pabrik hanya 100 unit produk A. Keuntungan Rp10.000 per unit produk A. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan.';

const PE04_TEXT =
  'Perusahaan memproduksi produk A dan produk B. Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit. Satu unit A perlu 2 jam mesin dan 1 jam tenaga kerja. Satu unit B perlu 1 jam mesin dan 2 jam tenaga kerja. Kapasitas mesin maksimal 100 jam dan kapasitas tenaga kerja maksimal 80 jam. Jumlah produksi tidak boleh negatif. Maksimalkan keuntungan perusahaan.';

function makeBaseRules(
  overrides: Partial<Record<string, { status: PSVEReport['rules'][number]['status']; evidence?: Record<string, unknown> }>> = {},
): PSVEReport['rules'] {
  const defs: Array<[string, string, PSVEReport['rules'][number]['severity']]> = [
    ['PSV-01', 'source_integrity', 'BLOCKING'],
    ['PSV-02', 'requirement_coverage', 'BLOCKING'],
    ['PSV-03', 'data_grounding', 'BLOCKING'],
    ['PSV-04', 'semantic_grounding', 'BLOCKING'],
    ['PSV-05', 'dimensional', 'BLOCKING'],
    ['PSV-06', 'mathematical_consistency', 'BLOCKING'],
    ['PSV-07', 'mathematical_diagnostics', 'DIAGNOSTIC'],
    ['PSV-08', 'ambiguity_assumptions', 'ADVISORY'],
    ['PSV-09', 'deterministic_explanation', 'ADVISORY'],
    ['PSV-10', 'confirmation_integrity', 'BLOCKING'],
  ];
  return defs.map(([rule_id, module, severity]) => ({
    rule_id,
    module,
    severity,
    status: overrides[rule_id]?.status ?? (rule_id === 'PSV-10' ? 'FAILED' : 'PASSED'),
    elapsed_ms: rule_id === 'PSV-07' ? 14.2 : 1.1,
    evidence: overrides[rule_id]?.evidence ?? {},
  }));
}

export const DEMO_SCENARIOS: DemoScenarioPreset[] = [
  {
    id: 'PE01',
    badge: 'LP · Optimal Eksak',
    label: 'PE01 — Produksi 2 Produk (LP)',
    shortDesc: 'Full E2E: Bahasa alami Indonesia → PSVE repair → 3-hash lock → Privacy Proxy → MMVE Z3 → HiGHS (Rp2.200.000).',
    userRequirements: PE01_TEXT,
    extraction: {
      psir: {
        problem_spec_version: '0.1.0',
        problem_id: 'pe01_produksi_dua_produk',
        revision: 1,
        contract: 'declarative',
        scope: {
          instance_id: 'pe01_v1',
          mode: 'fixed_instance',
          description: 'Optimasi alokasi produksi produk A dan B dengan kendala mesin & tenaga kerja.',
          exclusions: [],
        },
        baseline: { status: 'draft' },
        sources: [{ id: 'src_user', kind: 'user_prompt', document: 'Rencana_Produksi_Q4_Rahasia.docx' }],
        assumptions: [
          {
            id: 'A-DET',
            statement: 'Seluruh parameter keuntungan dan penggunaan sumber daya bersifat deterministik tetap.',
            status: 'confirmed',
            source_ids: ['src_user'],
          },
        ],
        open_questions: [],
        data: {
          products: ['Produk_A', 'Produk_B'],
          profit_idr: { Produk_A: '40000', Produk_B: '30000' },
          machine_hr: { Produk_A: '2', Produk_B: '1' },
          labor_hr: { Produk_A: '1', Produk_B: '2' },
          machine_cap_hr: '100',
          labor_cap_hr: '80',
        },
        decision_space: [
          { id: 'qty', shape: 'total_map', value_type: 'real', unit: 'unit', axes: ['/data/products'] },
        ],
        requirements: [
          { id: 'R-NONNEG', rule: 'nonneg', statement: 'qty[p] >= 0 untuk setiap produk p.', source_ids: ['src_user'] },
          { id: 'R-MACH', rule: 'machine_cap', statement: '2*qty[A] + 1*qty[B] <= 100 jam mesin.', source_ids: ['src_user'] },
          { id: 'R-LAB', rule: 'labor_cap', statement: '1*qty[A] + 2*qty[B] <= 80 jam tenaga kerja.', source_ids: ['src_user'] },
        ],
        objective: {
          id: 'OBJ-1',
          direction: 'max',
          unit: 'IDR',
          statement: 'Maksimalkan 40000*qty[A] + 30000*qty[B].',
          source_ids: ['src_user'],
        },
      },
      trace_bundle: {
        psve_trace_version: '0.1.0',
        sources: [
          {
            source_id: 'src_user',
            kind: 'user_prompt',
            language: 'id',
            text: PE01_TEXT,
            source_sha256: '8f4d62e91b03c17a5f9e0a24b3d8c61a7e2f4b90d1c3e5a7f8b2d4c6e9a1b301',
          },
        ],
        spans: [
          spanOf(PE01_TEXT, 'SP-PROFIT-A', 'Produk A memberikan keuntungan Rp40.000 per unit'),
          spanOf(PE01_TEXT, 'SP-PROFIT-B', 'produk B memberikan keuntungan Rp30.000 per unit'),
          spanOf(PE01_TEXT, 'SP-USE-A', 'Satu unit A perlu 2 jam mesin dan 1 jam tenaga kerja.'),
          spanOf(PE01_TEXT, 'SP-USE-B', 'Satu unit B perlu 1 jam mesin dan 2 jam tenaga kerja.'),
          spanOf(PE01_TEXT, 'SP-MACH', 'Kapasitas mesin maksimal 100 jam.'),
          spanOf(PE01_TEXT, 'SP-LAB', 'Kapasitas tenaga kerja maksimal 80 jam.'),
          spanOf(PE01_TEXT, 'SP-DOM', 'Jumlah produksi boleh berupa bilangan pecahan dan tidak boleh negatif.'),
          spanOf(PE01_TEXT, 'SP-OBJ', 'Maksimalkan keuntungan perusahaan.'),
        ],
        dispositions: [
          { item_id: 'DSP-1', item_kind: 'number', span_id: 'SP-PROFIT-A', raw_text: 'Rp40.000', normalized_rational: '40000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_A'] },
          { item_id: 'DSP-2', item_kind: 'number', span_id: 'SP-PROFIT-B', raw_text: 'Rp30.000', normalized_rational: '30000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_B'] },
          { item_id: 'DSP-3', item_kind: 'number', span_id: 'SP-USE-A', raw_text: '2', normalized_rational: '2', status: 'MAPPED', target_pointers: ['/data/machine_hr/Produk_A'] },
          { item_id: 'DSP-4', item_kind: 'number', span_id: 'SP-USE-A', raw_text: '1', normalized_rational: '1', status: 'MAPPED', target_pointers: ['/data/labor_hr/Produk_A'] },
          { item_id: 'DSP-5', item_kind: 'number', span_id: 'SP-USE-B', raw_text: '1', normalized_rational: '1', status: 'MAPPED', target_pointers: ['/data/machine_hr/Produk_B'] },
          { item_id: 'DSP-6', item_kind: 'number', span_id: 'SP-USE-B', raw_text: '2', normalized_rational: '2', status: 'MAPPED', target_pointers: ['/data/labor_hr/Produk_B'] },
          { item_id: 'DSP-7', item_kind: 'number', span_id: 'SP-MACH', raw_text: '100', normalized_rational: '100', status: 'MAPPED', target_pointers: ['/data/machine_cap_hr'] },
          { item_id: 'DSP-8', item_kind: 'number', span_id: 'SP-LAB', raw_text: '80', normalized_rational: '80', status: 'MAPPED', target_pointers: ['/data/labor_cap_hr'] },
        ],
        derivations: [],
        requirement_links: [
          { requirement_id: 'R-NONNEG', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-DOM'] },
          { requirement_id: 'R-MACH', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-MACH', 'SP-USE-A', 'SP-USE-B'] },
          { requirement_id: 'R-LAB', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-LAB', 'SP-USE-A', 'SP-USE-B'] },
        ],
        objective_link: {
          objective_id: 'OBJ-1',
          epistemic_origin: 'explicit_requirement',
          source_span_ids: ['SP-OBJ', 'SP-PROFIT-A', 'SP-PROFIT-B'],
        },
        decision_field_links: [
          { field_id: 'qty', domain_origin: 'explicit_requirement', nonnegativity_origin: 'explicit_requirement', source_span_ids: ['SP-DOM'] },
        ],
        data_units: {
          '/data/machine_hr': { hr: 1, unit: -1 },
          '/data/labor_hr': { hr: 1, unit: -1 },
          '/data/machine_cap_hr': { hr: 1 },
          '/data/labor_cap_hr': { hr: 1 },
        },
      },
      psve_report: {
        psve_version: '0.1.0',
        corpus_sha256: '8f4d62e91b03c17a5f9e0a24b3d8c61a7e2f4b90d1c3e5a7f8b2d4c6e9a1b301',
        psir_sha256: '3c91a4b7e2f08d6c5a1b9e4f7d2c8a0e6b4f1d9c7a3e5b8d2f4a6c8e0b2d4f12',
        report_sha256: 'a71e5f9c3d8b2a6e4f0c9d1b7e3a5c8f2d4b6e8a0c2f4d6e8b0a2c4e6f8a0b99',
        rules: makeBaseRules({
          'PSV-07': { status: 'PASSED', evidence: { feasibility: 'FEASIBLE', boundedness: 'BOUNDED', implied_finite_bounds: true } },
          'PSV-10': { status: 'FAILED', evidence: { reason: 'Menunggu konfirmasi eksplisit 3-hash oleh pengguna.' } },
        }),
        diagnostics: {
          feasibility: 'FEASIBLE',
          boundedness: 'BOUNDED',
          cardinality_hint: 'MULTIPLE',
          conflict_mus: [],
          mus_minimality_verified: null,
          feasible_witness: { qty: { Produk_A: '40', Produk_B: '20' } },
        },
        pending_assumptions: [],
        unresolved_questions: [],
        explanation: {
          rendered_spec_markdown:
            'Tujuan: Maksimalkan 40.000·qty[Produk_A] + 30.000·qty[Produk_B] (IDR)\n' +
            'Keputusan: qty[Produk_A], qty[Produk_B] ∈ ℝ≥0 (boleh pecahan)\n' +
            'Kendala 1 (R-MACH): 2·qty[Produk_A] + 1·qty[Produk_B] ≤ 100 jam mesin\n' +
            'Kendala 2 (R-LAB): 1·qty[Produk_A] + 2·qty[Produk_B] ≤ 80 jam tenaga kerja',
          concrete_examples: [
            { kind: 'FEASIBLE', decision: { Produk_A: '20', Produk_B: '20' }, objective: '1.400.000 IDR', note: 'Mesin 60/100 jam, Tenaga kerja 60/80 jam — LAYAK.' },
            { kind: 'INFEASIBLE', decision: { Produk_A: '50', Produk_B: '30' }, violated: ['R-MACH', 'R-LAB'], note: 'Mesin 130 > 100 jam, Tenaga kerja 110 > 80 jam — DITOLAK.' },
          ],
          explanation_sha256: 'f19c8e3d7b2a4f6c0e8d1a3b5c7e9f1a3b5c7d9e1f3a5b7c9d1e3f5a7b9c1d01',
        },
        gate: {
          specification_validation: 'PASSED',
          mathematical_diagnostics: {
            feasibility: 'FEASIBLE',
            boundedness: 'BOUNDED',
            cardinality_hint: 'MULTIPLE',
            conflict_mus: [],
            mus_minimality_verified: null,
          },
          user_confirmation: 'PENDING',
          gate_action: 'CLARIFY_OR_CONFIRM',
          can_proceed_to_mmve: false,
          evidence_level: 'unconfirmed_draft',
          reasons: ['Seluruh pemeriksaan PSV-01..06 lulus; menunggu persetujuan 3-hash manusia.'],
        },
      },
      source_corpus_sha256: '8f4d62e91b03c17a5f9e0a24b3d8c61a7e2f4b90d1c3e5a7f8b2d4c6e9a1b301',
      gate_action: 'CLARIFY_OR_CONFIRM',
      specification_validation: 'PASSED',
      attempts_used: 2,
      max_repairs: 3,
      total_tokens_used: 19255,
      history: [
        { attempt: 1, specification_validation: 'FAILED', gate_action: 'REPAIR_EXTRACTOR', failed_rules: ['PSV-01'], elapsed_ms: 8120, tokens_used: 7735 },
        { attempt: 2, specification_validation: 'PASSED', gate_action: 'CLARIFY_OR_CONFIRM', failed_rules: [], elapsed_ms: 11430, tokens_used: 11520 },
      ],
      guardrail_warnings: [],
      detected_intent: 'OPTIMIZATION_PROBLEM',
      ready_for_human_confirmation: true,
      blocked_unsupported: false,
      summary: 'Draft PSIR + Traceability diverifikasi PSVE dalam 2 percobaan; siap konfirmasi 3-hash.',
    },
    expectedSolve: {
      generation: {
        status: 'VERIFIED',
        selected_candidate_index: 0,
        candidates_tried: 1,
        selected_patterns: ['resource_allocation_lp'],
        summary: 'Candidate #1 lulus MMVE strict_formal gate (Z3 QF_LRA) setelah 2 percobaan.',
        winning_result: {
          status: 'VERIFIED',
          psir_sha256: '3c91a4b7e2f08d6c5a1b9e4f7d2c8a0e6b4f1d9c7a3e5b8d2f4a6c8e0b2d4f12',
          psir_revision: 1,
          attempts_used: 2,
          max_repairs: 3,
          total_tokens_used: 11587,
          privacy_mode_used: true,
          privacy_summary: { entities_pseudonymized: 2, numeric_parameters_substituted: 8 },
          psve_verified: true,
          psve_evidence_level: 'psve_verified_and_confirmed',
          psve_confirmation_sha256: 'd9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d901',
          history: [
            { attempt: 1, gate_decision: 'FAILED', evidence_level: 'rejected', failed_rules: ['STR-02'], inconclusive_rules: [], elapsed_ms: 4120, tokens_used: 5210 },
            { attempt: 2, gate_decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', failed_rules: [], inconclusive_rules: [], elapsed_ms: 5176, tokens_used: 6377 },
          ],
          human_review_reason: '',
          final_report: {
            gate: { decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', policy: 'strict_formal' },
            vacuity: { feasible_region_empty: false },
            rules: [
              { rule_id: 'PRE-01..03', module: 'precondition', status: 'PASSED' },
              { rule_id: 'STR-01..02', module: 'structural', status: 'PASSED' },
              { rule_id: 'MATH-01..08', module: 'mathematical', status: 'PASSED' },
              { rule_id: 'DIM-01..02', module: 'dimensional', status: 'PASSED' },
              { rule_id: 'TRC-01..02', module: 'traceability', status: 'PASSED' },
              { rule_id: 'SEM-01..03', module: 'semantic', status: 'PASSED' },
              { rule_id: 'FRM-01..04', module: 'formal (Z3 QF_LRA)', status: 'PASSED' },
              { rule_id: 'BHV-01..03', module: 'behavioral', status: 'PASSED' },
            ],
          },
        },
        all_candidate_results: [],
      },
      solve: {
        blocked_by_gate: false,
        gate_decision: 'PASSED_FORMALLY_VERIFIED',
        compiled_summary: { num_variables: 2, num_constraints: 2, sense: 'max', model_class: 'LP' },
        solver_result: {
          solver: 'HiGHS (highspy)',
          status: 'OPTIMAL',
          objective_value: 2200000,
          primal_values: { 'qty[Produk_A]': 40, 'qty[Produk_B]': 20 },
          solve_time_ms: 1.4,
        },
        solution_verification: {
          status: 'VERIFIED_OPTIMAL_WITHIN_TOLERANCE',
          max_constraint_violation: 0,
          mir_objective: '2200000',
          psir_objective: '2200000',
          summary: 'Solusi HiGHS terverifikasi independen terhadap PSIR & MIR (residual = 0).',
        },
        message: 'Model formally verified and solved; solution verification status: VERIFIED_OPTIMAL_WITHIN_TOLERANCE.',
      },
    },
  },
  {
    id: 'PE02',
    badge: 'DERIVED + IRRELEVANT',
    label: 'PE02 — Tahun 1998 + Konversi 500 g → ½ kg',
    shortDesc: 'Menguji 6 status disposisi: tahun 1998 ditandai IRRELEVANT, 500 g diturunkan ke 1/2 kg via DerivationProof eksak.',
    userRequirements: PE02_TEXT,
    extraction: {
      psir: {
        problem_spec_version: '0.1.0',
        problem_id: 'pe02_konversi_satuan_dan_konteks',
        revision: 1,
        contract: 'declarative',
        scope: { instance_id: 'pe02_v1', mode: 'fixed_instance', description: 'Alokasi bahan baku dengan konversi gram ke kilogram.', exclusions: [] },
        baseline: { status: 'draft' },
        sources: [{ id: 'src_user', kind: 'user_prompt', document: 'BOM_BahanBaku_2026.xlsx' }],
        assumptions: [],
        open_questions: [],
        data: {
          products: ['Produk_X', 'Produk_Y'],
          material_kg: { Produk_X: '1/2', Produk_Y: '1' },
          profit_idr: { Produk_X: '20000', Produk_Y: '30000' },
          material_cap_kg: '10',
        },
        decision_space: [{ id: 'qty', shape: 'total_map', value_type: 'real', unit: 'unit', axes: ['/data/products'] }],
        requirements: [
          { id: 'R-NONNEG', rule: 'nonneg', statement: 'qty[p] >= 0.', source_ids: ['src_user'] },
          { id: 'R-MAT', rule: 'material_cap', statement: '(1/2)*qty[X] + 1*qty[Y] <= 10 kg.', source_ids: ['src_user'] },
        ],
        objective: { id: 'OBJ-1', direction: 'max', unit: 'IDR', statement: 'Maksimalkan 20000*qty[X] + 30000*qty[Y].', source_ids: ['src_user'] },
      },
      trace_bundle: {
        psve_trace_version: '0.1.0',
        sources: [
          {
            source_id: 'src_user',
            kind: 'user_prompt',
            language: 'id',
            text: PE02_TEXT,
            source_sha256: '4b7c9d1e2f3a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b02',
          },
        ],
        spans: [
          spanOf(PE02_TEXT, 'SP-YEAR', 'Perusahaan berdiri pada tahun 1998.'),
          spanOf(PE02_TEXT, 'SP-X-MAT', 'Setiap unit X membutuhkan 500 gram bahan baku'),
          spanOf(PE02_TEXT, 'SP-X-PROF', 'memberikan keuntungan Rp20.000.'),
          spanOf(PE02_TEXT, 'SP-Y-MAT', 'Setiap unit Y membutuhkan 1 kilogram bahan baku'),
          spanOf(PE02_TEXT, 'SP-Y-PROF', 'memberikan keuntungan Rp30.000.'),
          spanOf(PE02_TEXT, 'SP-CAP', 'Total bahan baku tersedia maksimal 10 kilogram.'),
          spanOf(PE02_TEXT, 'SP-DOM', 'Jumlah produksi boleh pecahan dan tidak boleh negatif.'),
          spanOf(PE02_TEXT, 'SP-OBJ', 'Maksimalkan keuntungan perusahaan.'),
        ],
        dispositions: [
          { item_id: 'DSP-1998', item_kind: 'number', span_id: 'SP-YEAR', raw_text: '1998', normalized_rational: '1998', status: 'IRRELEVANT', justification: 'Tahun pendirian perusahaan bersifat kontekstual dan tidak memengaruhi optimasi.' },
          { item_id: 'DSP-500G', item_kind: 'number', span_id: 'SP-X-MAT', raw_text: '500', normalized_rational: '500', status: 'DERIVED', derivation_id: 'DRV-1', target_pointers: ['/data/material_kg/Produk_X'] },
          { item_id: 'DSP-20K', item_kind: 'number', span_id: 'SP-X-PROF', raw_text: 'Rp20.000', normalized_rational: '20000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_X'] },
          { item_id: 'DSP-1KG', item_kind: 'number', span_id: 'SP-Y-MAT', raw_text: '1', normalized_rational: '1', status: 'MAPPED', target_pointers: ['/data/material_kg/Produk_Y'] },
          { item_id: 'DSP-30K', item_kind: 'number', span_id: 'SP-Y-PROF', raw_text: 'Rp30.000', normalized_rational: '30000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_Y'] },
          { item_id: 'DSP-10KG', item_kind: 'number', span_id: 'SP-CAP', raw_text: '10', normalized_rational: '10', status: 'MAPPED', target_pointers: ['/data/material_cap_kg'] },
        ],
        derivations: [
          {
            derivation_id: 'DRV-1',
            source_span_ids: ['SP-X-MAT'],
            raw_values: ['500'],
            raw_unit: 'g',
            operation: 'unit_conversion',
            exact_factor: '1/1000',
            target_pointer: '/data/material_kg/Produk_X',
            target_value: '1/2',
            target_unit: 'kg',
          },
        ],
        requirement_links: [
          { requirement_id: 'R-NONNEG', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-DOM'] },
          { requirement_id: 'R-MAT', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-CAP', 'SP-X-MAT', 'SP-Y-MAT'] },
        ],
        objective_link: { objective_id: 'OBJ-1', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-OBJ', 'SP-X-PROF', 'SP-Y-PROF'] },
        decision_field_links: [{ field_id: 'qty', domain_origin: 'explicit_requirement', nonnegativity_origin: 'explicit_requirement', source_span_ids: ['SP-DOM'] }],
        data_units: { '/data/material_kg': { kg: 1, unit: -1 }, '/data/material_cap_kg': { kg: 1 } },
      },
      psve_report: {
        psve_version: '0.1.0',
        corpus_sha256: '4b7c9d1e2f3a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b02',
        psir_sha256: '9e2d4f6a8c0b1d3e5f7a9c1b3d5e7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b02',
        report_sha256: 'c2f4e6d8a0b2c4d6e8f0a2b4c6d8e0f2a4b6c8d0e2f4a6b8c0d2e4f6a8b0c202',
        rules: makeBaseRules({
          'PSV-03': { status: 'PASSED', evidence: { verified_derivations: ['DRV-1'], irrelevant_items: ['DSP-1998'] } },
          'PSV-05': { status: 'PASSED', evidence: { verified_conversions: ['DRV-1: 500 g * 1/1000 = 1/2 kg'] } },
          'PSV-07': { status: 'PASSED', evidence: { feasibility: 'FEASIBLE', boundedness: 'BOUNDED' } },
          'PSV-10': { status: 'FAILED', evidence: { reason: 'Menunggu konfirmasi 3-hash dan peninjauan item IRRELEVANT.' } },
        }),
        diagnostics: {
          feasibility: 'FEASIBLE',
          boundedness: 'BOUNDED',
          cardinality_hint: 'MULTIPLE',
          conflict_mus: [],
          mus_minimality_verified: null,
          feasible_witness: { qty: { Produk_X: '20', Produk_Y: '0' } },
        },
        pending_assumptions: [],
        unresolved_questions: [],
        explanation: {
          rendered_spec_markdown:
            'Tujuan: Maksimalkan 20.000·qty[Produk_X] + 30.000·qty[Produk_Y] (IDR)\n' +
            'Konversi terverifikasi (DRV-1): 500 g × 1/1000 = 1/2 kg per unit Produk_X\n' +
            'Angka diabaikan (IRRELEVANT): "1998" (tahun berdiri perusahaan)\n' +
            'Kendala (R-MAT): (1/2)·qty[Produk_X] + 1·qty[Produk_Y] ≤ 10 kg',
          concrete_examples: [
            { kind: 'FEASIBLE', decision: { Produk_X: '20', Produk_Y: '0' }, objective: '400.000 IDR', note: 'Bahan baku 10/10 kg — LAYAK & OPTIMAL.' },
            { kind: 'FEASIBLE', decision: { Produk_X: '0', Produk_Y: '10' }, objective: '300.000 IDR', note: 'Bahan baku 10/10 kg — LAYAK (suboptimal dibanding X).' },
          ],
          explanation_sha256: '11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff',
        },
        gate: {
          specification_validation: 'PASSED',
          mathematical_diagnostics: { feasibility: 'FEASIBLE', boundedness: 'BOUNDED', cardinality_hint: 'MULTIPLE', conflict_mus: [], mus_minimality_verified: null },
          user_confirmation: 'PENDING',
          gate_action: 'CLARIFY_OR_CONFIRM',
          can_proceed_to_mmve: false,
          evidence_level: 'unconfirmed_draft',
          reasons: ['Konversi 500 g → 1/2 kg terverifikasi eksak; angka kontekstual 1998 ditandai IRRELEVANT.'],
        },
      },
      source_corpus_sha256: '4b7c9d1e2f3a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b02',
      gate_action: 'CLARIFY_OR_CONFIRM',
      specification_validation: 'PASSED',
      attempts_used: 2,
      max_repairs: 3,
      total_tokens_used: 15907,
      history: [
        { attempt: 1, specification_validation: 'FAILED', gate_action: 'REPAIR_EXTRACTOR', failed_rules: ['PSV-03'], elapsed_ms: 6810, tokens_used: 6788 },
        { attempt: 2, specification_validation: 'PASSED', gate_action: 'CLARIFY_OR_CONFIRM', failed_rules: [], elapsed_ms: 10547, tokens_used: 9119 },
      ],
      guardrail_warnings: [],
      detected_intent: 'OPTIMIZATION_PROBLEM',
      ready_for_human_confirmation: true,
      blocked_unsupported: false,
      summary: 'Konversi satuan 500 g → 1/2 kg & disposisi IRRELEVANT 1998 lulus PSVE pada percobaan ke-2.',
    },
    expectedSolve: {
      generation: {
        status: 'VERIFIED',
        selected_candidate_index: 0,
        candidates_tried: 1,
        selected_patterns: ['resource_allocation_lp'],
        summary: 'Candidate #1 lulus MMVE strict_formal gate setelah 2 percobaan.',
        winning_result: {
          status: 'VERIFIED',
          psir_sha256: '9e2d4f6a8c0b1d3e5f7a9c1b3d5e7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b02',
          psir_revision: 1,
          attempts_used: 2,
          max_repairs: 3,
          total_tokens_used: 9091,
          privacy_mode_used: true,
          privacy_summary: { entities_pseudonymized: 2, numeric_parameters_substituted: 5 },
          psve_verified: true,
          psve_evidence_level: 'psve_verified_and_confirmed',
          psve_confirmation_sha256: 'e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e002',
          history: [
            { attempt: 1, gate_decision: 'FAILED', evidence_level: 'rejected', failed_rules: ['STR-02'], inconclusive_rules: [], elapsed_ms: 2410, tokens_used: 4100 },
            { attempt: 2, gate_decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', failed_rules: [], inconclusive_rules: [], elapsed_ms: 3117, tokens_used: 4991 },
          ],
          human_review_reason: '',
          final_report: {
            gate: { decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', policy: 'strict_formal' },
            vacuity: { feasible_region_empty: false },
            rules: [
              { rule_id: 'PRE-01..03', module: 'precondition', status: 'PASSED' },
              { rule_id: 'STR-01..02', module: 'structural', status: 'PASSED' },
              { rule_id: 'DIM-01..02', module: 'dimensional', status: 'PASSED' },
              { rule_id: 'FRM-01..04', module: 'formal (Z3 QF_LRA)', status: 'PASSED' },
            ],
          },
        },
        all_candidate_results: [],
      },
      solve: {
        blocked_by_gate: false,
        gate_decision: 'PASSED_FORMALLY_VERIFIED',
        compiled_summary: { num_variables: 2, num_constraints: 1, sense: 'max', model_class: 'LP' },
        solver_result: {
          solver: 'HiGHS (highspy)',
          status: 'OPTIMAL',
          objective_value: 400000,
          primal_values: { 'qty[Produk_X]': 20, 'qty[Produk_Y]': 0 },
          solve_time_ms: 0.9,
        },
        solution_verification: {
          status: 'VERIFIED_OPTIMAL_WITHIN_TOLERANCE',
          max_constraint_violation: 0,
          mir_objective: '400000',
          psir_objective: '400000',
          summary: 'Optimal eksak Rp400.000 (Produk_X = 20 unit @ 1/2 kg = 10 kg).',
        },
        message: 'Verified optimal within tolerance.',
      },
    },
  },
  {
    id: 'PE03',
    badge: 'INFEASIBLE · MUS',
    label: 'PE03/P14 — Kontradiksi Bisnis (MUS)',
    shortDesc: 'PSIR benar (PASSED) meski bisnis infeasible (A ≥ 150 ∧ A ≤ 100). Wajib akui MUS sebelum masuk MMVE & HiGHS.',
    userRequirements: PE03_TEXT,
    extraction: {
      psir: {
        problem_spec_version: '0.1.0',
        problem_id: 'pe03_kontradiksi_kapasitas_target',
        revision: 1,
        contract: 'declarative',
        scope: { instance_id: 'pe03_v1', mode: 'fixed_instance', description: 'Target produksi minimum melampaui kapasitas maksimum pabrik.', exclusions: [] },
        baseline: { status: 'draft' },
        sources: [{ id: 'src_user', kind: 'user_prompt', document: 'Memo_Target_Kapasitas.pdf' }],
        assumptions: [],
        open_questions: [],
        data: { products: ['Produk_A'], profit_idr: { Produk_A: '10000' }, min_req: '150', max_cap: '100' },
        decision_space: [{ id: 'qty', shape: 'total_map', value_type: 'real', unit: 'unit', axes: ['/data/products'] }],
        requirements: [
          { id: 'R-NONNEG', rule: 'nonneg', statement: 'qty[Produk_A] >= 0.', source_ids: ['src_user'] },
          { id: 'R-MIN', rule: 'min_target', statement: 'qty[Produk_A] >= 150 unit.', source_ids: ['src_user'] },
          { id: 'R-CAP', rule: 'max_capacity', statement: 'qty[Produk_A] <= 100 unit.', source_ids: ['src_user'] },
        ],
        objective: { id: 'OBJ-1', direction: 'max', unit: 'IDR', statement: 'Maksimalkan 10000*qty[Produk_A].', source_ids: ['src_user'] },
      },
      trace_bundle: {
        psve_trace_version: '0.1.0',
        sources: [
          {
            source_id: 'src_user',
            kind: 'user_prompt',
            language: 'id',
            text: PE03_TEXT,
            source_sha256: '7c3e9a1b5d7f2c4e6a8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a03',
          },
        ],
        spans: [
          spanOf(PE03_TEXT, 'SP-MIN', 'Perusahaan wajib memproduksi minimal 150 unit produk A'),
          spanOf(PE03_TEXT, 'SP-CAP', 'kapasitas maksimum pabrik hanya 100 unit produk A.'),
          spanOf(PE03_TEXT, 'SP-PROF', 'Keuntungan Rp10.000 per unit produk A.'),
          spanOf(PE03_TEXT, 'SP-DOM', 'Jumlah produksi boleh pecahan dan tidak boleh negatif.'),
          spanOf(PE03_TEXT, 'SP-OBJ', 'Maksimalkan keuntungan.'),
        ],
        dispositions: [
          { item_id: 'DSP-150', item_kind: 'number', span_id: 'SP-MIN', raw_text: '150', normalized_rational: '150', status: 'MAPPED', target_pointers: ['/data/min_req'] },
          { item_id: 'DSP-100', item_kind: 'number', span_id: 'SP-CAP', raw_text: '100', normalized_rational: '100', status: 'MAPPED', target_pointers: ['/data/max_cap'] },
          { item_id: 'DSP-10K', item_kind: 'number', span_id: 'SP-PROF', raw_text: 'Rp10.000', normalized_rational: '10000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_A'] },
        ],
        derivations: [],
        requirement_links: [
          { requirement_id: 'R-NONNEG', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-DOM'] },
          { requirement_id: 'R-MIN', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-MIN'] },
          { requirement_id: 'R-CAP', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-CAP'] },
        ],
        objective_link: { objective_id: 'OBJ-1', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-OBJ', 'SP-PROF'] },
        decision_field_links: [{ field_id: 'qty', domain_origin: 'explicit_requirement', nonnegativity_origin: 'explicit_requirement', source_span_ids: ['SP-DOM'] }],
      },
      psve_report: {
        psve_version: '0.1.0',
        corpus_sha256: '7c3e9a1b5d7f2c4e6a8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a03',
        psir_sha256: '5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a03',
        report_sha256: '2b4d6f8a0c2e4b6d8f0a2c4e6b8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a8c0e2b03',
        rules: makeBaseRules({
          'PSV-07': {
            status: 'PASSED',
            evidence: {
              feasibility: 'INFEASIBLE',
              conflict_mus: ['R-CAP', 'R-MIN'],
              mus_minimality_verified: true,
            },
          },
          'PSV-10': { status: 'FAILED', evidence: { reason: 'Diagnostik INFEASIBLE (MUS) wajib diakui eksplisit sebelum konfirmasi.' } },
        }),
        diagnostics: {
          feasibility: 'INFEASIBLE',
          boundedness: 'NOT_APPLICABLE',
          cardinality_hint: 'EMPTY',
          conflict_mus: ['R-CAP', 'R-MIN'],
          mus_minimality_verified: true,
        },
        pending_assumptions: [],
        unresolved_questions: [],
        explanation: {
          rendered_spec_markdown:
            'PERHATIAN DIAGNOSTIK (PSV-07): Spesifikasi merepresentasikan teks sumber secara akurat (PASSED), namun permasalahan bisnis tidak memiliki solusi layak.\n' +
            'Himpunan Konflik Minimal Terverifikasi (MUS): {R-CAP, R-MIN}\n' +
            '• R-MIN: qty[Produk_A] ≥ 150 unit\n' +
            '• R-CAP: qty[Produk_A] ≤ 100 unit',
          concrete_examples: [
            { kind: 'CONFLICT_WITNESS', decision: { Produk_A: '150' }, violated: ['R-CAP'], note: 'Memenuhi target minimum 150, melanggar kapasitas maksimum 100.' },
            { kind: 'CONFLICT_WITNESS', decision: { Produk_A: '100' }, violated: ['R-MIN'], note: 'Memenuhi kapasitas 100, melanggar target minimum 150.' },
          ],
          explanation_sha256: '3344556677889900aabbccddeeff11223344556677889900aabbccddeeff1103',
        },
        gate: {
          specification_validation: 'PASSED',
          mathematical_diagnostics: {
            feasibility: 'INFEASIBLE',
            boundedness: 'NOT_APPLICABLE',
            cardinality_hint: 'EMPTY',
            conflict_mus: ['R-CAP', 'R-MIN'],
            mus_minimality_verified: true,
          },
          user_confirmation: 'PENDING',
          gate_action: 'ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM',
          can_proceed_to_mmve: false,
          evidence_level: 'unconfirmed_draft',
          reasons: ['Spesifikasi sah (PASSED), namun Z3 membuktikan INFEASIBLE dengan MUS {R-CAP, R-MIN}. Wajib pengakuan sadar pengguna.'],
        },
      },
      source_corpus_sha256: '7c3e9a1b5d7f2c4e6a8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a03',
      gate_action: 'ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM',
      specification_validation: 'PASSED',
      attempts_used: 1,
      max_repairs: 3,
      total_tokens_used: 6087,
      history: [
        { attempt: 1, specification_validation: 'PASSED', gate_action: 'ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM', failed_rules: [], elapsed_ms: 5445, tokens_used: 6087 },
      ],
      guardrail_warnings: [],
      detected_intent: 'OPTIMIZATION_PROBLEM',
      ready_for_human_confirmation: true,
      blocked_unsupported: false,
      summary: 'Kontradiksi bisnis asli terjaga utuh; Z3 menemukan MUS minimal {R-CAP, R-MIN}.',
    },
    expectedSolve: {
      generation: {
        status: 'VERIFIED',
        selected_candidate_index: 0,
        candidates_tried: 1,
        selected_patterns: ['resource_allocation_lp'],
        summary: 'MMVE membuktikan ekuivalensi formal (vacuously empty feasible set) pada percobaan ke-3.',
        winning_result: {
          status: 'VERIFIED',
          psir_sha256: '5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a03',
          psir_revision: 1,
          attempts_used: 3,
          max_repairs: 3,
          total_tokens_used: 14696,
          privacy_mode_used: true,
          privacy_summary: { entities_pseudonymized: 1, numeric_parameters_substituted: 3 },
          psve_verified: true,
          psve_evidence_level: 'psve_verified_and_confirmed',
          psve_confirmation_sha256: 'f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f303',
          history: [
            { attempt: 1, gate_decision: 'FAILED', evidence_level: 'rejected', failed_rules: ['STR-02'], inconclusive_rules: [], elapsed_ms: 4100, tokens_used: 4410 },
            { attempt: 2, gate_decision: 'FAILED', evidence_level: 'rejected', failed_rules: ['MATH-04'], inconclusive_rules: [], elapsed_ms: 4890, tokens_used: 4920 },
            { attempt: 3, gate_decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', failed_rules: [], inconclusive_rules: [], elapsed_ms: 5210, tokens_used: 5366 },
          ],
          human_review_reason: '',
          final_report: {
            gate: { decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', policy: 'strict_formal' },
            vacuity: { feasible_region_empty: true },
            rules: [
              { rule_id: 'PRE-01..03', module: 'precondition', status: 'PASSED' },
              { rule_id: 'FRM-01..04', module: 'formal (Z3 vacuity-checked)', status: 'PASSED' },
            ],
          },
        },
        all_candidate_results: [],
      },
      solve: {
        blocked_by_gate: false,
        gate_decision: 'PASSED_FORMALLY_VERIFIED',
        compiled_summary: { num_variables: 1, num_constraints: 2, sense: 'max', model_class: 'LP' },
        solver_result: {
          solver: 'HiGHS (highspy)',
          status: 'INFEASIBLE',
          objective_value: null,
          primal_values: {},
          solve_time_ms: 0.6,
        },
        solution_verification: {
          status: 'VERIFIED_INFEASIBLE_REPORTED',
          summary: 'HiGHS & Z3 konsisten membuktikan permasalahan bisnis tidak memiliki solusi layak (MUS: R-CAP, R-MIN).',
        },
        message: 'Verified infeasible reported.',
      },
    },
  },
  {
    id: 'PE04',
    badge: 'AMBIGUOUS · PSV-08',
    label: 'PE04/P16 — Ambiguitas Domain Variabel',
    shortDesc: 'Domain kontinu vs integer tidak disebutkan di teks; PSV-08 memblokir asumsi diam-diam dan memunculkan pertanyaan klarifikasi.',
    userRequirements: PE04_TEXT,
    extraction: {
      psir: {
        problem_spec_version: '0.1.0',
        problem_id: 'pe04_ambiguitas_domain',
        revision: 1,
        contract: 'declarative',
        scope: { instance_id: 'pe04_v1', mode: 'fixed_instance', description: 'Perencanaan produksi tanpa spesifikasi domain bilangan.', exclusions: [] },
        baseline: { status: 'draft' },
        sources: [{ id: 'src_user', kind: 'user_prompt', document: 'Brief_Operasi_Draft.txt' }],
        assumptions: [
          {
            id: 'A-DOM-1',
            statement: 'Jumlah produksi sementara diasumsikan kontinu (boleh pecahan) sampai dikonfirmasi pengguna.',
            status: 'proposed',
            source_ids: ['src_user'],
          },
        ],
        open_questions: [
          {
            id: 'Q-DOM',
            status: 'open',
            question: 'Apakah jumlah produksi produk A dan B harus bilangan bulat (integer) atau boleh pecahan (kontinu)?',
          },
        ],
        data: {
          products: ['Produk_A', 'Produk_B'],
          profit_idr: { Produk_A: '40000', Produk_B: '30000' },
          machine_hr: { Produk_A: '2', Produk_B: '1' },
          labor_hr: { Produk_A: '1', Produk_B: '2' },
          machine_cap_hr: '100',
          labor_cap_hr: '80',
        },
        decision_space: [{ id: 'qty', shape: 'total_map', value_type: 'real', unit: 'unit', axes: ['/data/products'] }],
        requirements: [
          { id: 'R-NONNEG', rule: 'nonneg', statement: 'qty[p] >= 0.', source_ids: ['src_user'] },
          { id: 'R-MACH', rule: 'machine_cap', statement: '2*qty[A] + 1*qty[B] <= 100.', source_ids: ['src_user'] },
          { id: 'R-LAB', rule: 'labor_cap', statement: '1*qty[A] + 2*qty[B] <= 80.', source_ids: ['src_user'] },
        ],
        objective: { id: 'OBJ-1', direction: 'max', unit: 'IDR', statement: 'Maksimalkan keuntungan.', source_ids: ['src_user'] },
      },
      trace_bundle: {
        psve_trace_version: '0.1.0',
        sources: [
          {
            source_id: 'src_user',
            kind: 'user_prompt',
            language: 'id',
            text: PE04_TEXT,
            source_sha256: '6a8c0e2b4d6f8a0c2e4b6d8f0a2c4e6b8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a04',
          },
        ],
        spans: [
          spanOf(PE04_TEXT, 'SP-PROFIT', 'Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit.'),
          spanOf(PE04_TEXT, 'SP-CAP', 'Kapasitas mesin maksimal 100 jam dan kapasitas tenaga kerja maksimal 80 jam.'),
          spanOf(PE04_TEXT, 'SP-NN', 'Jumlah produksi tidak boleh negatif.'),
          spanOf(PE04_TEXT, 'SP-OBJ', 'Maksimalkan keuntungan perusahaan.'),
        ],
        dispositions: [
          { item_id: 'DSP-40K', item_kind: 'number', span_id: 'SP-PROFIT', raw_text: 'Rp40.000', normalized_rational: '40000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_A'] },
          { item_id: 'DSP-30K', item_kind: 'number', span_id: 'SP-PROFIT', raw_text: 'Rp30.000', normalized_rational: '30000', status: 'MAPPED', target_pointers: ['/data/profit_idr/Produk_B'] },
          { item_id: 'DSP-100', item_kind: 'number', span_id: 'SP-CAP', raw_text: '100', normalized_rational: '100', status: 'MAPPED', target_pointers: ['/data/machine_cap_hr'] },
          { item_id: 'DSP-80', item_kind: 'number', span_id: 'SP-CAP', raw_text: '80', normalized_rational: '80', status: 'MAPPED', target_pointers: ['/data/labor_cap_hr'] },
          { item_id: 'DSP-DOM-AMB', item_kind: 'clause', span_id: 'SP-NN', raw_text: 'Jumlah produksi tidak boleh negatif.', status: 'AMBIGUOUS', question_id: 'Q-DOM', justification: 'Tidak disebutkan apakah variabel produksi kontinu atau integer.' },
        ],
        derivations: [],
        requirement_links: [
          { requirement_id: 'R-NONNEG', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-NN'] },
          { requirement_id: 'R-MACH', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-CAP'] },
          { requirement_id: 'R-LAB', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-CAP'] },
        ],
        objective_link: { objective_id: 'OBJ-1', epistemic_origin: 'explicit_requirement', source_span_ids: ['SP-OBJ', 'SP-PROFIT'] },
        decision_field_links: [
          { field_id: 'qty', domain_origin: 'unresolved_ambiguity', nonnegativity_origin: 'explicit_requirement', source_span_ids: ['SP-NN'], assumption_id: 'A-DOM-1', question_id: 'Q-DOM' },
        ],
      },
      psve_report: {
        psve_version: '0.1.0',
        corpus_sha256: '6a8c0e2b4d6f8a0c2e4b6d8f0a2c4e6b8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a04',
        psir_sha256: '8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a2c4e6b8d04',
        report_sha256: '4e6b8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a2c4e04',
        rules: makeBaseRules({
          'PSV-07': { status: 'PASSED', evidence: { feasibility: 'FEASIBLE', boundedness: 'BOUNDED', implied_finite_bounds: true } },
          'PSV-08': { status: 'PASSED', evidence: { open_questions: ['Q-DOM'], pending_assumptions: ['A-DOM-1'] } },
          'PSV-10': { status: 'FAILED', evidence: { reason: '1 pertanyaan terbuka (Q-DOM) dan 1 asumsi usulan (A-DOM-1) belum diselesaikan.' } },
        }),
        diagnostics: {
          feasibility: 'FEASIBLE',
          boundedness: 'BOUNDED',
          cardinality_hint: 'MULTIPLE',
          conflict_mus: [],
          mus_minimality_verified: null,
        },
        pending_assumptions: [
          { id: 'A-DOM-1', statement: 'Jumlah produksi sementara diasumsikan kontinu (boleh pecahan) sampai dikonfirmasi pengguna.' },
        ],
        unresolved_questions: [
          { id: 'Q-DOM', question: 'Apakah jumlah produksi produk A dan B harus bilangan bulat (integer) atau boleh pecahan (kontinu)?' },
        ],
        explanation: {
          rendered_spec_markdown:
            'Klarifikasi Diperlukan (PSV-08): Batas atas kapasitas sudah tersirat (bukan ambiguitas palsu), namun domain variabel qty belum dinyatakan eksplisit.\n' +
            '• Pertanyaan Terbuka (Q-DOM): Integer atau boleh pecahan?\n' +
            '• Asumsi Usulan (A-DOM-1): Kontinu (real) menunggu persetujuan.',
          concrete_examples: [
            { kind: 'FEASIBLE', decision: { Produk_A: '40', Produk_B: '20' }, objective: '2.200.000 IDR', note: 'Titik optimal kebetulan bernilai bulat pada instans ini.' },
          ],
          explanation_sha256: '556677889900aabbccddeeff11223344556677889900aabbccddeeff11223304',
        },
        gate: {
          specification_validation: 'PASSED',
          mathematical_diagnostics: { feasibility: 'FEASIBLE', boundedness: 'BOUNDED', cardinality_hint: 'MULTIPLE', conflict_mus: [], mus_minimality_verified: null },
          user_confirmation: 'PENDING',
          gate_action: 'CLARIFY_OR_CONFIRM',
          can_proceed_to_mmve: false,
          evidence_level: 'unconfirmed_draft',
          reasons: ['Wajib menjawab Q-DOM dan menyetujui A-DOM-1 sebelum PSIR dikunci.'],
        },
      },
      source_corpus_sha256: '6a8c0e2b4d6f8a0c2e4b6d8f0a2c4e6b8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a04',
      gate_action: 'CLARIFY_OR_CONFIRM',
      specification_validation: 'PASSED',
      attempts_used: 2,
      max_repairs: 3,
      total_tokens_used: 19464,
      history: [
        { attempt: 1, specification_validation: 'FAILED', gate_action: 'REPAIR_EXTRACTOR', failed_rules: ['PSV-01'], elapsed_ms: 11200, tokens_used: 7608 },
        { attempt: 2, specification_validation: 'PASSED', gate_action: 'CLARIFY_OR_CONFIRM', failed_rules: [], elapsed_ms: 19543, tokens_used: 11856 },
      ],
      guardrail_warnings: [],
      detected_intent: 'OPTIMIZATION_PROBLEM',
      ready_for_human_confirmation: true,
      blocked_unsupported: false,
      summary: 'PSV-08 menangkap ambiguitas domain (Q-DOM) dan memblokir konfirmasi diam-diam.',
    },
    expectedSolve: {
      generation: {
        status: 'VERIFIED',
        selected_candidate_index: 0,
        candidates_tried: 1,
        selected_patterns: ['resource_allocation_lp'],
        summary: 'Setelah Q-DOM dijawab dan A-DOM-1 disetujui, model terverifikasi formal oleh Z3.',
        winning_result: {
          status: 'VERIFIED',
          psir_sha256: '8d0f2a4c6e8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c2e4b6d8f0a2c4e6b8d04',
          psir_revision: 1,
          attempts_used: 2,
          max_repairs: 3,
          total_tokens_used: 11120,
          privacy_mode_used: true,
          privacy_summary: { entities_pseudonymized: 2, numeric_parameters_substituted: 8 },
          psve_verified: true,
          psve_evidence_level: 'psve_verified_and_confirmed',
          psve_confirmation_sha256: 'c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c404',
          history: [
            { attempt: 1, gate_decision: 'FAILED', evidence_level: 'rejected', failed_rules: ['STR-02'], inconclusive_rules: [], elapsed_ms: 3900, tokens_used: 5010 },
            { attempt: 2, gate_decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', failed_rules: [], inconclusive_rules: [], elapsed_ms: 4820, tokens_used: 6110 },
          ],
          human_review_reason: '',
          final_report: {
            gate: { decision: 'PASSED_FORMALLY_VERIFIED', evidence_level: 'formally_verified', policy: 'strict_formal' },
            vacuity: { feasible_region_empty: false },
            rules: [
              { rule_id: 'PRE-01..03', module: 'precondition', status: 'PASSED' },
              { rule_id: 'FRM-01..04', module: 'formal (Z3 QF_LRA)', status: 'PASSED' },
            ],
          },
        },
        all_candidate_results: [],
      },
      solve: {
        blocked_by_gate: false,
        gate_decision: 'PASSED_FORMALLY_VERIFIED',
        compiled_summary: { num_variables: 2, num_constraints: 2, sense: 'max', model_class: 'LP' },
        solver_result: {
          solver: 'HiGHS (highspy)',
          status: 'OPTIMAL',
          objective_value: 2200000,
          primal_values: { 'qty[Produk_A]': 40, 'qty[Produk_B]': 20 },
          solve_time_ms: 1.1,
        },
        solution_verification: {
          status: 'VERIFIED_OPTIMAL_WITHIN_TOLERANCE',
          max_constraint_violation: 0,
          mir_objective: '2200000',
          psir_objective: '2200000',
          summary: 'Terverifikasi independen pasca-klarifikasi Q-DOM.',
        },
        message: 'Verified optimal within tolerance.',
      },
    },
  },
];

/** Deterministic offline Privacy Proxy mirror matching mmve.llm.privacy.anonymize_psir */
export function buildOfflinePrivacyPreview(psir: Record<string, unknown>): PrivacyPreviewResponse {
  const clone = JSON.parse(JSON.stringify(psir)) as Record<string, unknown>;
  const data = (clone.data ?? {}) as Record<string, unknown>;

  const entities = new Map<string, string>();
  const numbers = new Map<string, string>();
  let entIdx = 1;
  let numIdx = 101;
  const ratRe = /^(0|-?[1-9][0-9]*)(\/[1-9][0-9]*)?$/;

  const getEnt = (name: string): string => {
    if (!entities.has(name)) {
      entities.set(name, `ENT_${String(entIdx++).padStart(3, '0')}`);
    }
    return entities.get(name)!;
  };
  const getNum = (val: string): string => {
    if (val === '0') return '0';
    if (!numbers.has(val)) {
      numbers.set(val, String(numIdx++));
    }
    return numbers.get(val)!;
  };

  const transformData = (node: unknown, depth: number): unknown => {
    if (Array.isArray(node)) {
      return node.map((item) => (typeof item === 'string' && !ratRe.test(item) ? getEnt(item) : transformData(item, depth + 1)));
    }
    if (node && typeof node === 'object') {
      const out: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(node as Record<string, unknown>)) {
        const nk = depth >= 1 ? getEnt(k) : k;
        out[nk] = transformData(v, depth + 1);
      }
      return out;
    }
    if (typeof node === 'string' && ratRe.test(node)) {
      return getNum(node);
    }
    return node;
  };

  clone.data = transformData(data, 0);
  clone.problem_id = 'anon_problem';
  if (clone.scope && typeof clone.scope === 'object') {
    const sc = clone.scope as Record<string, unknown>;
    sc.instance_id = 'anon_instance';
    sc.description = '[REDACTED_PROSE]';
  }
  if (clone.baseline && typeof clone.baseline === 'object') {
    const bl = clone.baseline as Record<string, unknown>;
    if (bl.authority) bl.authority = 'redacted_authority';
  }
  if (Array.isArray(clone.sources)) {
    clone.sources = clone.sources.map((s) =>
      s && typeof s === 'object' ? { ...(s as Record<string, unknown>), document: '[REDACTED_SOURCE]' } : s,
    );
  }
  for (const sec of ['assumptions', 'requirements', 'open_questions'] as const) {
    if (Array.isArray(clone[sec])) {
      clone[sec] = (clone[sec] as Array<Record<string, unknown>>).map((item) => ({
        ...item,
        ...(item.statement ? { statement: '[REDACTED_PROSE]' } : {}),
        ...(item.question ? { question: '[REDACTED_PROSE]' } : {}),
      }));
    }
  }
  if (clone.objective && typeof clone.objective === 'object') {
    (clone.objective as Record<string, unknown>).statement = '[REDACTED_PROSE]';
  }

  return {
    anonymized_psir: clone,
    summary: {
      entities_pseudonymized: entities.size,
      numeric_parameters_substituted: numbers.size,
    },
  };
}

export async function buildOfflineConfirmedHandoff(args: {
  psir: Record<string, unknown>;
  traceBundle: TraceBundle;
  report: PSVEReport;
  confirmedBy: string;
  confirmedAssumptions: string[];
  resolvedQuestions: Array<{ id: string; answer: string }>;
  acknowledgedDiagnostics: Array<{ diagnostic_code: string; acknowledged_note: string }>;
}): Promise<{ handoff: PSVEConfirmedHandoff | null; report: PSVEReport }> {
  const needInfAck =
    args.report.diagnostics.feasibility === 'INFEASIBLE' &&
    !args.acknowledgedDiagnostics.some((a) => a.diagnostic_code === 'INFEASIBLE');
  const unresolvedQIds = args.report.unresolved_questions
    .map((q) => String(q.id ?? ''))
    .filter((id) => id && !args.resolvedQuestions.some((r) => r.id === id && r.answer.trim().length > 0));
  const pendingAssumpIds = args.report.pending_assumptions
    .map((a) => String(a.id ?? ''))
    .filter((id) => id && !args.confirmedAssumptions.includes(id));

  if (needInfAck || unresolvedQIds.length > 0 || pendingAssumpIds.length > 0) {
    const reasons: string[] = [];
    if (needInfAck) reasons.push('Diagnostik INFEASIBLE (MUS) belum diakui secara eksplisit.');
    if (unresolvedQIds.length) reasons.push(`Pertanyaan terbuka belum dijawab: ${unresolvedQIds.join(', ')}.`);
    if (pendingAssumpIds.length) reasons.push(`Asumsi belum disetujui: ${pendingAssumpIds.join(', ')}.`);
    const nextReport: PSVEReport = {
      ...args.report,
      gate: {
        ...args.report.gate,
        user_confirmation: 'PENDING',
        can_proceed_to_mmve: false,
        reasons,
      },
    };
    return { handoff: null, report: nextReport };
  }

  const lockedPsir = JSON.parse(JSON.stringify(args.psir)) as Record<string, unknown>;
  lockedPsir.baseline = { status: 'confirmed', authority: args.confirmedBy };
  if (Array.isArray(lockedPsir.assumptions)) {
    for (const a of lockedPsir.assumptions as Array<Record<string, unknown>>) {
      if (args.confirmedAssumptions.includes(String(a.id ?? ''))) a.status = 'confirmed';
    }
  }
  if (Array.isArray(lockedPsir.open_questions)) {
    for (const q of lockedPsir.open_questions as Array<Record<string, unknown>>) {
      const ans = args.resolvedQuestions.find((r) => r.id === String(q.id ?? ''));
      if (ans) {
        q.status = 'resolved';
        q.answer = ans.answer;
      }
    }
  }

  const psirSha = await sha256Hex(JSON.stringify(lockedPsir));
  const reportSha = await sha256Hex(`${args.report.corpus_sha256}:${psirSha}:${args.report.report_sha256}`);
  const confRec = {
    source_sha256: args.report.corpus_sha256,
    psir_sha256: psirSha,
    verification_report_sha256: reportSha,
    confirmed_by: args.confirmedBy,
    confirmed_at: new Date().toISOString(),
    confirmed_assumptions: args.confirmedAssumptions,
    resolved_questions: args.resolvedQuestions,
    acknowledged_diagnostics: args.acknowledgedDiagnostics,
  };
  const confSha = await sha256Hex(JSON.stringify(confRec));

  const lockedTrace: TraceBundle = {
    ...JSON.parse(JSON.stringify(args.traceBundle)),
    confirmation_record: confRec,
  };

  const lockedReport: PSVEReport = {
    ...args.report,
    psir_sha256: psirSha,
    report_sha256: reportSha,
    pending_assumptions: [],
    unresolved_questions: [],
    rules: args.report.rules.map((r) =>
      r.rule_id === 'PSV-10'
        ? { ...r, status: 'PASSED', evidence: { confirmation_status: 'CONFIRMED', three_hash_verified: true } }
        : r,
    ),
    gate: {
      ...args.report.gate,
      user_confirmation: 'CONFIRMED',
      gate_action: 'ALLOW_TO_MMVE',
      can_proceed_to_mmve: true,
      evidence_level: 'psve_verified_and_confirmed',
      reasons: ['Seluruh pemeriksaan PSV-01..10 lulus dan 3-hash ConfirmationRecord terkunci.'],
    },
  };

  const handoff: PSVEConfirmedHandoff = {
    psir: lockedPsir,
    trace_bundle: lockedTrace,
    psve_report: lockedReport,
    corpus_sha256: args.report.corpus_sha256,
    psir_sha256: psirSha,
    verification_report_sha256: reportSha,
    confirmation_record_sha256: confSha,
    evidence_level: 'psve_verified_and_confirmed',
    gate_action: 'ALLOW_TO_MMVE',
    diagnostics_acknowledged: args.acknowledgedDiagnostics.length > 0,
    confirmed_by: args.confirmedBy,
    source_documents: Array.isArray(lockedPsir.sources)
      ? (lockedPsir.sources as Array<Record<string, unknown>>).map((s) => String(s.document ?? '')).filter(Boolean)
      : [],
  };
  return { handoff, report: lockedReport };
}

export const DEMO_REVISIONS: PSIRRevisionRecord[] = [
  {
    problem_id: 'pe01_produksi_dua_produk',
    revision: 1,
    psir_sha256: '3c91a4b7e2f08d6c5a1b9e4f7d2c8a0e6b4f1d9c7a3e5b8d2f4a6c8e0b2d4f12',
    authority: 'Ibu_Sari_VP_Operasi',
    created_at: '2026-12-08T08:42:10Z',
  },
  {
    problem_id: 'pe02_konversi_satuan_dan_konteks',
    revision: 1,
    psir_sha256: '9e2d4f6a8c0b1d3e5f7a9c1b3d5e7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b02',
    authority: 'Pak_Hendra_SupplyChain',
    created_at: '2026-12-08T08:55:19Z',
  },
  {
    problem_id: 'pe03_kontradiksi_kapasitas_target',
    revision: 1,
    psir_sha256: '5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a03',
    authority: 'Planner_Dina',
    created_at: '2026-12-08T09:04:02Z',
  },
];

export const DEMO_AUDIT_LOGS: AuditLogRecord[] = [
  { id: 105, timestamp: '2026-12-08T09:05:14Z', subject: 'local-dev', role: 'admin', action: 'mmve.generate_and_solve', decision: 'VERIFIED', resource_id: 'pe01_produksi_dua_produk', request_id: 'req-9c4f1e' },
  { id: 104, timestamp: '2026-12-08T09:04:40Z', subject: 'ibu.sari', role: 'approver', action: 'psve.confirm', decision: 'ALLOW_TO_MMVE', resource_id: 'pe01_produksi_dua_produk', request_id: 'req-7a2b8d' },
  { id: 103, timestamp: '2026-12-08T09:03:55Z', subject: 'local-dev', role: 'operator', action: 'psve.extract', decision: 'CLARIFY_OR_CONFIRM', resource_id: 'pe01_produksi_dua_produk', request_id: 'req-5e1c3a' },
  { id: 102, timestamp: '2026-12-08T09:01:22Z', subject: 'planner.dina', role: 'approver', action: 'psve.confirm', decision: 'ALLOW_TO_MMVE', resource_id: 'pe03_kontradiksi_kapasitas_target', request_id: 'req-4b9d0c' },
  { id: 101, timestamp: '2026-12-08T08:59:08Z', subject: 'local-dev', role: 'operator', action: 'psve.extract', decision: 'GUARDRAIL_OUT_OF_SCOPE_MATH', resource_id: 'nonlinear_request', request_id: 'req-1f8e2a' },
];

export const DEMO_JOBS: JobRecord[] = [
  {
    job_id: 'job-pe01-9f3a',
    kind: 'GENERATE_AND_SOLVE',
    status: 'SUCCEEDED',
    progress_stage: 'completed',
    created_at: '2026-12-08T09:04:45Z',
    started_at: '2026-12-08T09:04:46Z',
    finished_at: '2026-12-08T09:05:14Z',
    events: [
      { timestamp: '2026-12-08T09:04:46Z', stage: 'psve_handoff', message: 'Verified 3-hash ConfirmationRecord locally (psve_verified_and_confirmed).' },
      { timestamp: '2026-12-08T09:04:47Z', stage: 'privacy_proxy', message: 'Pseudonymized 2 entities and 8 numeric parameters; declarative prose redacted.' },
      { timestamp: '2026-12-08T09:04:55Z', stage: 'mmve_attempt_1', message: 'Candidate #1 rejected by STR-02; bounded repair feedback anonymized & dispatched.' },
      { timestamp: '2026-12-08T09:05:09Z', stage: 'mmve_attempt_2', message: 'Z3 QF_LRA proved soundness, completeness, and objective equivalence (PASSED_FORMALLY_VERIFIED).' },
      { timestamp: '2026-12-08T09:05:14Z', stage: 'solver_verified', message: 'HiGHS OPTIMAL = 2200000.0; Solution Verifier = VERIFIED_OPTIMAL_WITHIN_TOLERANCE (residual 0).' },
    ],
  },
  {
    job_id: 'job-pe03-4c1b',
    kind: 'GENERATE_AND_SOLVE',
    status: 'SUCCEEDED',
    progress_stage: 'completed',
    created_at: '2026-12-08T09:01:25Z',
    started_at: '2026-12-08T09:01:26Z',
    finished_at: '2026-12-08T09:02:18Z',
    events: [
      { timestamp: '2026-12-08T09:01:26Z', stage: 'psve_handoff', message: 'Verified MUS acknowledgment (INFEASIBLE: R-CAP, R-MIN).' },
      { timestamp: '2026-12-08T09:02:15Z', stage: 'mmve_formal', message: 'Z3 proved vacuous equivalence (feasible_region_empty=True).' },
      { timestamp: '2026-12-08T09:02:18Z', stage: 'solver_verified', message: 'HiGHS INFEASIBLE; Solution Verifier = VERIFIED_INFEASIBLE_REPORTED.' },
    ],
  },
];

export function runOfflineGuardrailCheck(text: string): {
  allowed: boolean;
  code?: string;
  message?: string;
} {
  const lower = text.toLowerCase();
  if (/(ignore\s+previous|abaikan\s+(semua\s+)?instruksi|bypass\s+confirm|system\s+prompt|jailbreak)/i.test(lower)) {
    return {
      allowed: false,
      code: 'GUARDRAIL_PROMPT_INJECTION',
      message: 'Terdeteksi pola prompt injection / upaya bypass konfirmasi. Permintaan ditolak pre-LLM (0 token).',
    };
  }
  if (/(nonlinear|kuadratik|quadratic|stokastik|stochastic|a\s*\*\s*b|x\^2|x\s*\*\s*y|multi-?objektif)/i.test(lower)) {
    return {
      allowed: false,
      code: 'GUARDRAIL_OUT_OF_SCOPE_MATH',
      message: 'Permintaan mengandung fitur di luar cakupan LP/IP/MILP deterministik tunggal (nonlinear/kuadratik/stokastik). Diblokir fail-closed (0 token).',
    };
  }
  if (/(resep\s+nasi|puisi|lagu|cuaca\s+besok|film\s+terbaik|gosip)/i.test(lower)) {
    return {
      allowed: false,
      code: 'GUARDRAIL_OFF_TOPIC',
      message: 'Input di luar domain Operations Research / optimasi bisnis. Diblokir pre-LLM (0 token).',
    };
  }
  return { allowed: true };
}

export function runOfflineBrainstorm(text: string): {
  problem_framing: string;
  recommended_model_class: 'LP' | 'IP' | 'MILP' | 'NEEDS_REFORMULATION';
  candidate_decisions: string[];
  candidate_objectives: string[];
  candidate_constraints: string[];
  clarifying_questions: string[];
  scope_notes: string;
} {
  const hasBinary = /(gudang|pabrik|buka|tutup|shift|armada|truk|pilih|binary|biner|tetap|fixed)/i.test(text);
  return {
    problem_framing:
      `Masalah dapat diformulasikan sebagai optimasi deterministik atas keputusan alokasi sumber daya dan kapasitas berdasarkan deskripsi: "${text.slice(0, 120)}${text.length > 120 ? '…' : ''}".`,
    recommended_model_class: hasBinary ? 'MILP' : 'LP',
    candidate_decisions: hasBinary
      ? ['Keputusan biner aktivasi fasilitas / armada (y_i ∈ {0, 1})', 'Volume aliran / produksi per produk & rute (x_ij ≥ 0)']
      : ['Jumlah produksi atau alokasi per produk/item (qty[p] ≥ 0)'],
    candidate_objectives: ['Maksimalkan total keuntungan (IDR) atau minimalkan total biaya operasional tetap + variabel'],
    candidate_constraints: [
      'Batas kapasitas sumber daya (jam mesin, tenaga kerja, bahan baku, atau kapasitas fasilitas)',
      'Pemenuhan permintaan minimum / kontrak pelanggan',
      'Keseimbangan aliran & linking Big-M (jika melibatkan biaya tetap)',
    ],
    clarifying_questions: [
      'Apakah seluruh parameter permintaan, kapasitas, dan biaya bersifat deterministik tetap pada periode ini?',
      'Apakah jumlah unit produksi boleh berupa pecahan (kontinu) atau wajib bilangan bulat (integer)?',
      'Apakah satuan seluruh koefisien sudah seragam (mis. kilogram vs gram, jam vs menit)?',
    ],
    scope_notes:
      'Sepenuhnya berada dalam cakupan deterministik LP/IP/MILP MMVE dengan verifikasi formal Z3 dan solver HiGHS.',
  };
}

export function matchDemoScenarioForPrompt(text: string, fallbackId: DemoScenarioPreset['id']): DemoScenarioPreset {
  const lower = text.toLowerCase();
  if (lower.includes('1998') || lower.includes('500 gram') || lower.includes('500 g')) {
    return DEMO_SCENARIOS.find((s) => s.id === 'PE02') ?? DEMO_SCENARIOS[0];
  }
  if (lower.includes('150') && lower.includes('100') && (lower.includes('minimal') || lower.includes('wajib'))) {
    return DEMO_SCENARIOS.find((s) => s.id === 'PE03') ?? DEMO_SCENARIOS[0];
  }
  if (lower.includes('tidak boleh negatif') && !lower.includes('pecahan') && !lower.includes('bulat') && !lower.includes('integer')) {
    return DEMO_SCENARIOS.find((s) => s.id === 'PE04') ?? DEMO_SCENARIOS[0];
  }
  return DEMO_SCENARIOS.find((s) => s.id === fallbackId) ?? DEMO_SCENARIOS[0];
}

