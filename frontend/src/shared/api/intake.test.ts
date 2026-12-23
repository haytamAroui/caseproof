import capacity from './capacity-policy.json';
import { expect, it } from 'vitest';
import {
  parseIntake,
  parseCreated,
  parseOrganizations,
  parseSourceUploadReceipt,
} from './intake';

const id = '11111111-1111-4111-8111-111111111111';
const docx =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

function makeSources(exhibitCount: number) {
  const mkId = (n: number) =>
    `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`;
  return [
    {
      role: 'draft' as const,
      filename: 'draft.docx',
      document_id: mkId(1),
      version_id: mkId(1),
      sha256: 'a'.repeat(64),
      byte_length: 12,
      media_type: docx,
      processing: 'preserved' as const,
    },
    {
      role: 'inventory' as const,
      filename: 'inventory.txt',
      document_id: mkId(2),
      version_id: mkId(2),
      sha256: 'b'.repeat(64),
      byte_length: 12,
      media_type: 'text/plain',
      processing: 'preserved' as const,
    },
    ...Array.from({ length: exhibitCount }, (_, idx) => ({
      role: 'exhibit' as const,
      filename: `piece_${idx + 1}.pdf`,
      document_id: mkId(idx + 3),
      version_id: mkId(idx + 3),
      sha256: String(idx % 10).repeat(64),
      byte_length: 12,
      media_type: 'application/pdf',
      page_count: 1,
      processing: 'text_extracted' as const,
    })),
  ];
}

it('rejects foreign, nil, duplicate and unknown intake contracts', () => {
  const empty = {
    schema: 'caseproof-workspace-intake-v1',
    case_id: id,
    sources: [],
    entries: [],
    readback_complete: false,
    inventory_complete: false,
  };
  expect(parseIntake(empty, id).readback_complete).toBe(false);
  expect(() =>
    parseIntake(
      { ...empty, case_id: '22222222-2222-4222-8222-222222222222' },
      id,
    ),
  ).toThrow();
  expect(() =>
    parseIntake({ ...empty, readback_complete: true }, id),
  ).toThrow();
  expect(() => parseIntake({ ...empty, schema: 'future' }, id)).toThrow();
  expect(() =>
    parseCreated(
      { schema: 'caseproof-workspace-created-v1', case_id: id, request_id: id },
      'other',
    ),
  ).toThrow();
  expect(() =>
    parseOrganizations({
      schema: 'caseproof-workspace-create-orgs-v1',
      organizations: [
        { org_id: id, name: 'Synthetic' },
        { org_id: id, name: 'Duplicate' },
      ],
    }),
  ).toThrow();
});

it('accepts 1, 10 and 50 exhibits and rejects 0, 51 or foreign source_bindings', () => {
  for (const count of [1, 10, 50]) {
    const sources = makeSources(count);
    const parsed = parseIntake(
      {
        schema: 'caseproof-workspace-intake-v1',
        case_id: id,
        brief_id: sources[0]!.version_id,
        bundle_signature: 'c'.repeat(64),
        sources: sources.map((s) => ({ ...s, readback: 'verified' })),
        entries: [
          {
            label: 'piece',
            number: '1',
            source_version_id: null,
            source_bindings: [
              {
                source_version_id: sources[2]!.version_id,
                part_order: 1,
                pdf_page_start: 1,
                pdf_page_end: 1,
              },
            ],
            pages: [],
          },
        ],
        readback_complete: true,
        inventory_complete: false,
      },
      id,
    );
    expect(parsed.sources).toHaveLength(count + 2);
  }
  const zero = makeSources(0);
  expect(() =>
    parseIntake(
      {
        schema: 'caseproof-workspace-intake-v1',
        case_id: id,
        brief_id: zero[0]!.version_id,
        bundle_signature: 'c'.repeat(64),
        sources: zero,
        entries: [],
        readback_complete: true,
        inventory_complete: false,
      },
      id,
    ),
  ).toThrow();
  const one = makeSources(1);
  expect(() =>
    parseIntake(
      {
        schema: 'caseproof-workspace-intake-v1',
        case_id: id,
        brief_id: one[0]!.version_id,
        bundle_signature: 'c'.repeat(64),
        sources: one,
        entries: [
          {
            label: 'piece',
            number: '1',
            source_version_id: null,
            source_bindings: [
              {
                source_version_id: '99999999-1111-4111-8111-111111111111',
                part_order: 1,
              },
            ],
            pages: [],
          },
        ],
        readback_complete: true,
        inventory_complete: false,
      },
      id,
    ),
  ).toThrow();
  const receiptSource = one[2]!;
  expect(
    parseSourceUploadReceipt(
      {
        schema: 'caseproof-workspace-source-upload-v1',
        case_id: id,
        source: { ...receiptSource, readback: 'verified' },
        total_pdf_pages: 1,
        readback_complete: false,
      },
      id,
      receiptSource,
    ).source.readback,
  ).toBe('verified');
});

it('cannot promote unverified or differently bound source receipts to verified', () => {
  const expected = makeSources(1)[2]!;
  const valid = {
    schema: 'caseproof-workspace-source-upload-v1',
    case_id: id,
    source: { ...expected, readback: 'verified' },
    total_pdf_pages: 1,
    readback_complete: false,
  };
  for (const change of [
    { readback: 'unknown' },
    { readback: 'integrity_mismatch' },
    { readback: undefined },
    { sha256: 'f'.repeat(64) },
    { byte_length: expected.byte_length + 1 },
    { media_type: 'text/plain' },
    { role: 'inventory' },
    { filename: 'other.pdf' },
    { version_id: id },
    { document_id: id },
  ]) {
    expect(() =>
      parseSourceUploadReceipt(
        { ...valid, source: { ...valid.source, ...change } },
        id,
        expected,
      ),
    ).toThrow();
  }
  expect(() =>
    parseSourceUploadReceipt(
      { ...valid, case_id: expected.document_id },
      id,
      expected,
    ),
  ).toThrow();
});

it('requires an explicitly verified final bundle containing exactly the registered originals, in any order', () => {
  const rows = makeSources(2).map((s) => ({
    ...s,
    readback: 'verified' as const,
  }));
  const complete = {
    schema: 'caseproof-workspace-intake-v1',
    case_id: id,
    brief_id: rows[0]!.version_id,
    bundle_signature: 'c'.repeat(64),
    sources: [...rows].reverse(),
    entries: [],
    readback_complete: true,
    inventory_complete: false,
  };
  expect(parseIntake(complete, id, rows).sources).toHaveLength(rows.length);
  expect(() =>
    parseIntake(
      {
        ...complete,
        sources: [
          ...rows.slice(0, -1),
          { ...rows.at(-1), document_id: rows[0]!.document_id },
        ],
      },
      id,
    ),
  ).toThrow();
  for (const change of [
    { readback: 'unknown' },
    { readback: 'integrity_mismatch' },
    { readback: undefined },
    { document_id: id },
    { version_id: id },
    { sha256: 'f'.repeat(64) },
    { byte_length: 999 },
  ]) {
    expect(() =>
      parseIntake(
        {
          ...complete,
          sources: [...rows.slice(0, -1), { ...rows.at(-1), ...change }],
        },
        id,
        rows,
      ),
    ).toThrow();
  }
  expect(() =>
    parseIntake({ ...complete, sources: rows.slice(0, -1) }, id, rows),
  ).toThrow();
});

it('shares multi-exhibit v2 intake and inline-aligned export caps from Python', () => {
  expect(capacity.schema).toBe('caseproof-capacity-envelope-v2');
  expect(capacity.approval).toBe('development_only_not_pilot_approved');
  expect(capacity.min_exhibits).toBe(1);
  expect(capacity.max_exhibits).toBe(50);
  expect(capacity.min_source_count).toBe(3);
  expect(capacity.max_source_count).toBe(52);
  expect(capacity.max_source_bytes).toBe(52_428_800);
  expect(capacity.max_intake_bytes).toBe(500_000_000);
  expect(capacity.max_inventory_bytes).toBe(1_048_576);
  expect(capacity.max_pdf_pages_per_source).toBe(300);
  expect(capacity.max_total_dossier_pages).toBe(1_000);
  expect(capacity.max_export_json_bytes).toBe(2_000_000);
  expect(capacity.max_export_markdown_bytes).toBe(2_000_000);
  expect(capacity.max_export_docx_bytes).toBe(5_242_880);
});
