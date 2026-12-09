import { useMemo } from 'react';
import type { DispositionRecord, SourceSpan } from '../types/mmve';

interface SpanHighlighterProps {
  text: string;
  sourceSha256: string;
  spans: SourceSpan[];
  dispositions: DispositionRecord[];
  conflictSpanIds?: string[];
  selectedSpanId: string | null;
  onSelectSpan: (spanId: string) => void;
}

interface TextSegment {
  text: string;
  span?: SourceSpan;
  tone?: 'default' | 'derived' | 'irrelevant' | 'ambiguous' | 'conflict';
}

export function SpanHighlighter({
  text,
  sourceSha256,
  spans,
  dispositions,
  conflictSpanIds = [],
  selectedSpanId,
  onSelectSpan,
}: SpanHighlighterProps) {
  const segments = useMemo<TextSegment[]>(() => {
    if (!text) return [];
    const dispBySpan = new Map<string, DispositionRecord[]>();
    for (const d of dispositions) {
      const list = dispBySpan.get(d.span_id) ?? [];
      list.push(d);
      dispBySpan.set(d.span_id, list);
    }
    const conflictSet = new Set(conflictSpanIds);

    // Resolve non-overlapping character ranges ordered by char_start
    const valid = spans
      .filter((s) => s.char_start >= 0 && s.char_end > s.char_start && s.char_end <= text.length)
      .sort((a, b) => a.char_start - b.char_start || b.char_end - a.char_end);

    const chosen: SourceSpan[] = [];
    let cursor = 0;
    for (const sp of valid) {
      if (sp.char_start >= cursor) {
        chosen.push(sp);
        cursor = sp.char_end;
      }
    }

    const out: TextSegment[] = [];
    let pos = 0;
    for (const sp of chosen) {
      if (sp.char_start > pos) {
        out.push({ text: text.slice(pos, sp.char_start) });
      }
      const linked = dispBySpan.get(sp.span_id) ?? [];
      let tone: TextSegment['tone'] = 'default';
      if (conflictSet.has(sp.span_id)) tone = 'conflict';
      else if (linked.some((d) => d.status === 'AMBIGUOUS')) tone = 'ambiguous';
      else if (linked.some((d) => d.status === 'DERIVED')) tone = 'derived';
      else if (linked.some((d) => d.status === 'IRRELEVANT')) tone = 'irrelevant';

      out.push({ text: text.slice(sp.char_start, sp.char_end), span: sp, tone });
      pos = sp.char_end;
    }
    if (pos < text.length) {
      out.push({ text: text.slice(pos) });
    }
    return out;
  }, [text, spans, dispositions, conflictSpanIds]);

  return (
    <div className="stack-sm">
      <div className="row-between">
        <span className="field-label" style={{ marginBottom: 0 }}>
          Teks Asli Anda (klik bagian berwarna untuk melihat detailnya)
        </span>
        <span className="chip chip-neutral mono" title={sourceSha256}>
          Kode Asli: {sourceSha256.slice(0, 10)}…
        </span>
      </div>

      <div className="source-doc-box" aria-label="Teks kebutuhan asli dengan penanda warna">
        {segments.map((seg, idx) => {
          if (!seg.span) {
            return <span key={idx}>{seg.text}</span>;
          }
          const sp = seg.span;
          const isActive = selectedSpanId === sp.span_id;
          const toneClass = seg.tone && seg.tone !== 'default' ? seg.tone : '';
          return (
            <mark
              key={sp.span_id}
              role="button"
              tabIndex={0}
              className={`span-mark ${toneClass} ${isActive ? 'active' : ''}`}
              title={`Kutipan [${sp.char_start}..${sp.char_end}]`}
              onClick={() => onSelectSpan(sp.span_id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelectSpan(sp.span_id);
                }
              }}
            >
              {seg.text}
            </mark>
          );
        })}
      </div>

      <div className="row-gap" style={{ fontSize: 12, color: 'var(--md-on-surface-muted)' }}>
        <span className="chip chip-primary">Dipakai Hitung</span>
        <span className="chip chip-success">Hasil Konversi</span>
        <span className="chip chip-neutral">Tidak Dipakai</span>
        <span className="chip chip-warning">Perlu Kejelasan</span>
        <span className="chip chip-error">Aturan Bertabrakan</span>
      </div>
    </div>
  );
}
