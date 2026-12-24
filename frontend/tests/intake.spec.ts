import { createHash } from 'node:crypto';
import { test, expect, type Route } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const caseId = '11111111-1111-4111-8111-111111111111';
const org = '22222222-2222-4222-8222-222222222222';
const mkId = (n: number) =>
  `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`;
const ids = [3, 4, 5, 6].map(mkId);
const docx =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const sources = ['draft.docx', 'inventory.txt', 'text.pdf', 'scan.pdf'].map(
  (filename, i) => ({
    filename,
    role: i === 0 ? 'draft' : i === 1 ? 'inventory' : 'exhibit',
    document_id: ids[i]!,
    version_id: ids[i]!,
    sha256: 'a'.repeat(64),
    byte_length: 12,
    media_type: i === 0 ? docx : i === 1 ? 'text/plain' : 'application/pdf',
    page_count: i >= 2 ? 1 : null,
    processing: i === 3 ? 'partial' : 'preserved',
  }),
);

type ReceiptRows = Map<string, (typeof sources)[number]>;
function verifiedUpload(
  route: Route,
  source: (typeof sources)[number],
  receipts?: ReceiptRows,
) {
  const bytes = route.request().postDataBuffer()!;
  const row = {
    ...source,
    sha256: createHash('sha256').update(bytes).digest('hex'),
    byte_length: bytes.length,
    readback: 'verified',
  };
  receipts?.set(row.version_id, row);
  return row;
}

function intake(
  complete = true,
  overrideSources = sources,
  receipts?: ReceiptRows,
) {
  return {
    schema: 'caseproof-workspace-intake-v1',
    case_id: caseId,
    brief_id: complete ? overrideSources[0]!.version_id : null,
    bundle_signature: complete ? 'b'.repeat(64) : null,
    sources: complete
      ? overrideSources.map((s) => ({
          readback: 'verified',
          ...(receipts?.get(s.version_id) ?? s),
        }))
      : [],
    entries: complete
      ? [{ label: 'stuk', number: '1', source_version_id: null, pages: [] }]
      : [],
    confirmation_id: null,
    inventory_complete: false,
    readback_complete: complete,
    total_pdf_pages: complete
      ? overrideSources
          .filter((s) => s.role === 'exhibit')
          .reduce((n, s) => n + (s.page_count ?? 0), 0)
      : 0,
    max_total_dossier_pages: 1000,
  };
}

test.beforeEach(async ({ page }) => {
  await page.route('**/intake/matters/*/preflight/*', (route) =>
    route.fulfill({ json: { pages: 1, proof: 'a'.repeat(64) } }),
  );
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-intake' };
  });
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route('**/intake/organizations', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-create-orgs-v1',
        organizations: [{ org_id: org, name: 'Synthetic organization' }],
      },
    }),
  );
});

async function connect(page: import('@playwright/test').Page, path: string) {
  await page.goto(path);
  await page.getByRole('button', { name: 'Connect session' }).click();
}

test('create through returned organization, staged upload recovery, inventory and readback', async ({
  page,
}) => {
  const uploadedVersions = new Set<string>();
  const receipts: ReceiptRows = new Map();
  let failOnceVersion: string | null = ids[3]!;
  let byteUploads = 0;
  let saved: Record<string, unknown> | null = null;

  await page.route('**/intake/matters', async (route) => {
    const data = route.request().postDataJSON() as { request_id: string };
    await route.fulfill({
      json: {
        schema: 'caseproof-workspace-created-v1',
        case_id: caseId,
        request_id: data.request_id,
      },
    });
  });
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: saved
        ? {
            ...intake(),
            entries: saved.entries,
            confirmation_id: saved.request_id,
            inventory_complete: true,
          }
        : intake(uploadedVersions.size === sources.length, sources, receipts),
    }),
  );
  await page.route(`**/intake/matters/${caseId}/manifests`, (route) => {
    const req = route.request().postDataJSON() as {
      files: { filename: string; sha256: string; byte_length: number }[];
    };
    return route.fulfill({
      json: {
        ...intake(false),
        sources: sources.map((s) => {
          const sent = req.files.find((f) => f.filename === s.filename);
          return {
            ...s,
            sha256: sent?.sha256 ?? s.sha256,
            byte_length: sent?.byte_length ?? s.byte_length,
            readback: uploadedVersions.has(s.version_id)
              ? 'verified'
              : 'unknown',
            processing: 'unavailable',
          };
        }),
      },
    });
  });
  await page.route(
    `**/intake/matters/${caseId}/sources/*/*/bytes`,
    async (route) => {
      byteUploads++;
      const url = route.request().url();
      const match = url.match(/\/sources\/([^/]+)\/([^/]+)\/bytes$/);
      const versionId = match?.[2] ?? '';
      if (versionId === failOnceVersion) {
        failOnceVersion = null;
        await route.abort('failed');
        return;
      }
      uploadedVersions.add(versionId);
      const src = sources.find((s) => s.version_id === versionId)!;
      await route.fulfill({
        json: {
          schema: 'caseproof-workspace-source-upload-v1',
          case_id: caseId,
          source: verifiedUpload(route, src, receipts),
          total_pdf_pages: 2,
          readback_complete: uploadedVersions.size === sources.length,
        },
      });
    },
  );
  await page.route('**/dossier/confirmation', async (route) => {
    saved = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      json: { request_id: saved.request_id, reviewer_id: org },
    });
  });

  await connect(page, '/workspace/matters/new');
  await expect(
    page.getByRole('heading', { name: 'Create a private matter' }),
  ).toBeVisible();
  await page.getByLabel('Organization', { exact: true }).selectOption(org);
  await page.getByLabel('Matter title').fill('Synthetic matter');
  await page
    .getByRole('button', { name: 'Create matter', exact: true })
    .click();
  await expect(
    page.getByRole('heading', { name: 'Preserve the source bundle' }),
  ).toBeVisible();

  await page.getByLabel('DOCX draft', { exact: true }).setInputFiles({
    name: sources[0]!.filename,
    mimeType: sources[0]!.media_type,
    buffer: Buffer.from('synthetic original'),
  });
  await page.getByLabel('UTF-8 inventory', { exact: true }).setInputFiles({
    name: sources[1]!.filename,
    mimeType: sources[1]!.media_type,
    buffer: Buffer.from('synthetic original'),
  });
  await page.locator('input[name="exhibits"]').setInputFiles(
    sources.slice(2).map((s) => ({
      name: s.filename,
      mimeType: s.media_type,
      buffer: Buffer.from('synthetic original'),
    })),
  );
  await page
    .getByRole('button', { name: 'Preserve or reconcile originals' })
    .click();
  await expect(
    page.getByText('No completed intake receipt was received.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(byteUploads).toBe(4);
  // Retrying uploads ONLY the 1 failed file (scan.pdf), skipping the 3 already verified.
  await page
    .getByRole('button', { name: 'Preserve or reconcile originals' })
    .click();
  await expect(
    page.getByText('All originals passed fresh authorized hash readback.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(byteUploads).toBe(5);

  await page
    .getByRole('link', { name: 'Review inventory and page mappings' })
    .click();
  await page.getByLabel('Preserved exhibit').selectOption(ids[2]!);
  await page
    .getByRole('button', { name: 'Add alternative source binding' })
    .first()
    .click();
  await expect(page.getByLabel('Preserved exhibit')).toHaveCount(1);
  await expect(page.getByLabel('Candidate binding')).toHaveValue('1');
  await page
    .getByRole('button', {
      name: 'Remove alternative binding for stuk 1',
      exact: true,
    })
    .last()
    .click();
  await expect(page.getByLabel('Preserved exhibit')).toHaveCount(1);
  await page.getByLabel('Page label', { exact: true }).fill('12');
  await page.getByLabel('Physical PDF page', { exact: true }).fill('1');
  await page
    .getByLabel('Mapping rationale')
    .fill('Inspected synthetic page label');
  await page.getByRole('button', { name: 'Add inspected mapping' }).click();
  await page.getByRole('link', { name: 'Back to sources' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Stay here' }).click();
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await page.getByRole('checkbox').check();
  await page
    .getByRole('button', { name: 'Save inventory confirmation' })
    .click();
  await expect(
    page.getByText('Inventory confirmation saved and freshly read back.', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Run explicit check' }),
  ).toBeEnabled();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.screenshot({
    path: 'test-results/f3-inventory-desktop.png',
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.getByRole('button', { name: 'End session', exact: true }).click();
  await expect(
    page.getByRole('heading', { name: 'Confirm inventory' }),
  ).toHaveCount(0);
});

test('ten-exhibit simultaneous upload shows per-file progress and passes axe', async ({
  page,
}) => {
  const tenSources = [
    sources[0]!,
    sources[1]!,
    ...Array.from({ length: 10 }, (_, idx) => ({
      filename: `piece_${idx + 1}.pdf`,
      role: 'exhibit' as const,
      document_id: mkId(10 + idx),
      version_id: mkId(10 + idx),
      sha256: String(idx % 10).repeat(64),
      byte_length: 16,
      media_type: 'application/pdf',
      page_count: 30,
      processing: 'text_extracted' as const,
    })),
  ];
  const uploaded = new Set<string>();
  const receipts: ReceiptRows = new Map();
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: intake(uploaded.size === tenSources.length, tenSources, receipts),
    }),
  );
  await page.route(`**/intake/matters/${caseId}/manifests`, (route) => {
    const req = route.request().postDataJSON() as {
      files: { filename: string; sha256: string; byte_length: number }[];
    };
    return route.fulfill({
      json: {
        ...intake(false, tenSources),
        sources: tenSources.map((s) => {
          const sent = req.files.find((f) => f.filename === s.filename);
          return {
            ...s,
            sha256: sent?.sha256 ?? s.sha256,
            byte_length: sent?.byte_length ?? s.byte_length,
            readback: 'unknown',
            processing: 'unavailable',
          };
        }),
      },
    });
  });
  await page.route(
    `**/intake/matters/${caseId}/sources/*/*/bytes`,
    async (route) => {
      const match = route
        .request()
        .url()
        .match(/\/sources\/([^/]+)\/([^/]+)\/bytes$/);
      const vid = match?.[2] ?? '';
      uploaded.add(vid);
      const src = tenSources.find((s) => s.version_id === vid)!;
      await route.fulfill({
        json: {
          schema: 'caseproof-workspace-source-upload-v1',
          case_id: caseId,
          source: verifiedUpload(route, src, receipts),
          total_pdf_pages: uploaded.size * 30,
          readback_complete: uploaded.size === tenSources.length,
        },
      });
    },
  );
  await connect(page, `/workspace/matters/${caseId}/sources`);
  await page.getByLabel('DOCX draft', { exact: true }).setInputFiles({
    name: 'draft.docx',
    mimeType: docx,
    buffer: Buffer.from('synthetic draft'),
  });
  await page.getByLabel('UTF-8 inventory', { exact: true }).setInputFiles({
    name: 'inventory.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Piece 1'),
  });
  await page.locator('input[name="exhibits"]').setInputFiles(
    tenSources.slice(2).map((s) => ({
      name: s.filename,
      mimeType: 'application/pdf',
      buffer: Buffer.from(`synthetic ${s.filename}`),
    })),
  );
  await expect(
    page.getByText('Selected: 10 / 50 PDF exhibit(s)'),
  ).toBeVisible();
  await page
    .getByRole('button', { name: 'Preserve or reconcile originals' })
    .click();
  await expect(
    page.getByText('All originals passed fresh authorized hash readback.', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(page.getByText('Total PDF pages: 300 / 1000')).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test('a same-version HTTP 200 with a wrong digest is not verified; retry only the unresolved file', async ({
  page,
}) => {
  const bytes = Buffer.from('synthetic receipt binding');
  const rows = sources.map((source) => ({
    ...source,
    sha256: createHash('sha256').update(bytes).digest('hex'),
    byte_length: bytes.length,
  }));
  const preserved = new Set<string>();
  const posts: string[] = [];
  let corrupt = true;
  let finalReads = 0;
  await page.route(`**/intake/matters/${caseId}`, (route) => {
    const complete = preserved.size === rows.length;
    const finalRows =
      complete && ++finalReads === 1
        ? rows.map((s, i) => (i === 3 ? { ...s, sha256: 'e'.repeat(64) } : s))
        : rows;
    return route.fulfill({ json: intake(complete, finalRows) });
  });
  await page.route(`**/intake/matters/${caseId}/manifests`, (route) =>
    route.fulfill({
      json: {
        ...intake(preserved.size === rows.length, rows),
        sources: rows.map((s) => ({
          ...s,
          readback: preserved.has(s.version_id) ? 'verified' : 'unknown',
        })),
      },
    }),
  );
  await page.route(`**/intake/matters/${caseId}/sources/*/*/bytes`, (route) => {
    const row = rows.find((s) =>
      route.request().url().endsWith(`/${s.document_id}/${s.version_id}/bytes`),
    )!;
    const source = verifiedUpload(route, row);
    posts.push(row.filename);
    if (row.filename === 'scan.pdf' && corrupt) {
      source.sha256 = 'f'.repeat(64);
      corrupt = false;
    } else {
      preserved.add(row.version_id);
    }
    return route.fulfill({
      json: {
        schema: 'caseproof-workspace-source-upload-v1',
        case_id: caseId,
        source,
        total_pdf_pages: 2,
        readback_complete: preserved.size === rows.length,
      },
    });
  });
  await connect(page, `/workspace/matters/${caseId}/sources`);
  const files = rows.map((s) => ({
    name: s.filename,
    mimeType: s.media_type,
    buffer: bytes,
  }));
  await page.getByLabel('DOCX draft', { exact: true }).setInputFiles(files[0]!);
  await page
    .getByLabel('UTF-8 inventory', { exact: true })
    .setInputFiles(files[1]!);
  await page.locator('input[name="exhibits"]').setInputFiles(files.slice(2));
  const submit = page.getByRole('button', {
    name: 'Preserve or reconcile originals',
  });
  await submit.click();
  await expect(
    page.getByText('No completed intake receipt was received.', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole('heading', { name: 'Upload progress (3 / 4)' }),
  ).toBeVisible();
  await expect(
    page
      .getByRole('region', { name: 'Registered original status' })
      .getByRole('row')
      .filter({ hasText: 'scan.pdf' }),
  ).toContainText('failed');
  expect(posts).toHaveLength(4);
  await submit.click();
  await expect.poll(() => finalReads).toBe(1);
  await expect(submit).toBeEnabled();
  await expect(
    page.getByText('No completed intake receipt was received.', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByText('All originals passed fresh authorized hash readback.', {
      exact: false,
    }),
  ).toHaveCount(0);
  await submit.click(); // fresh verified registration avoids any new write
  await expect(
    page.getByText('All originals passed fresh authorized hash readback.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(posts.slice(4)).toEqual(['scan.pdf']);
});

test('inventory displays anomalies, advisory suggestion apply, and multi-PDF part mappings', async ({
  page,
}) => {
  const partSources = [
    sources[0]!,
    sources[1]!,
    {
      ...sources[2]!,
      filename: 'piece_1_part1.pdf',
      page_count: 5,
    },
    {
      ...sources[3]!,
      filename: 'piece_1_part2.pdf',
      page_count: 6,
    },
    {
      ...sources[2]!,
      document_id: mkId(99),
      version_id: mkId(99),
      filename: 'unexpected.pdf',
      page_count: 2,
    },
  ];
  let saved: Record<string, unknown> | null = null;
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: {
        ...intake(true, partSources),
        entries: saved
          ? saved.entries
          : [
              {
                label: 'piece',
                number: '1',
                source_version_id: null,
                pages: [],
              },
              {
                label: 'piece',
                number: '2',
                source_version_id: null,
                pages: [],
              },
            ],
        confirmation_id: saved ? saved.request_id : null,
        inventory_complete: false,
        matching: {
          schema: 'caseproof-intake-matching-v1',
          candidates: [
            {
              label: 'piece',
              number: '1',
              inventory_description: 'Contrat principal',
              match_kind: 'multi_pdf_exhibit_candidate',
              confidence: 'medium',
              basis: 'filename_multipart_suffix',
              suggested_bindings: [
                { source_version_id: ids[2]!, part_order: 1 },
                { source_version_id: ids[3]!, part_order: 2 },
              ],
              confirmed: false,
            },
            {
              label: 'piece',
              number: '2',
              inventory_description: 'Facture manquante',
              match_kind: 'unmatched',
              confidence: 'low',
              basis: 'no_filename_match',
              suggested_bindings: [],
              confirmed: false,
            },
          ],
          missing_exhibits: [
            {
              label: 'piece',
              number: '2',
              inventory_description: 'Facture manquante',
            },
          ],
          duplicate_exhibits: {
            duplicate_content: [
              {
                sha256: 'a'.repeat(64),
                version_ids: [ids[2]!, mkId(99)],
                filenames: ['piece_1_part1.pdf', 'unexpected.pdf'],
              },
            ],
            duplicate_inventory_entries: [
              {
                label: 'piece',
                number: '1',
                occurrences: 2,
                descriptions: ['Contrat', 'Contrat bis'],
              },
            ],
          },
          unexpected_exhibits: [
            {
              version_id: mkId(99),
              filename: 'unexpected.pdf',
              sha256: 'a'.repeat(64),
            },
          ],
          total_pdf_pages: 13,
          max_total_dossier_pages: 1000,
          advisory_notice: 'Advisory only.',
        },
      },
    }),
  );
  await page.route('**/dossier/confirmation', async (route) => {
    saved = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({ json: { request_id: saved.request_id } });
  });
  await connect(page, `/workspace/matters/${caseId}/inventory`);
  await expect(
    page.getByText('Missing exhibits:', { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText('Duplicate PDF content (same SHA-256):', { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText('Duplicate inventory entries:', { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText('Unexpected uploaded PDFs:', { exact: false }),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Apply suggested binding' }).click();
  await expect(
    page.getByText('This exhibit spans 2 ordered PDF parts.'),
  ).toBeVisible();
  const piece1 = page.getByRole('group', { name: 'piece 1', exact: true });
  await piece1.getByLabel('Exhibit PDF part').selectOption(ids[3]!);
  await piece1.getByLabel('Page label', { exact: true }).fill('3');
  await piece1.getByLabel('Physical PDF page').fill('2');
  await piece1
    .getByLabel('Mapping rationale')
    .fill('Verified page 3 printed in part 2');
  await piece1.getByRole('button', { name: 'Add inspected mapping' }).click();
  await expect(
    page.getByText('printed 3 → piece_1_part2.pdf PDF 2:', { exact: false }),
  ).toBeVisible();
  await page
    .getByRole('button', { name: 'Save inventory confirmation' })
    .click();
  await expect(
    page.getByText('Inventory confirmation saved and freshly read back.', {
      exact: false,
    }),
  ).toBeVisible();
  const entries = (
    saved as { entries: { pages: { source_version_id?: string }[] }[] } | null
  )?.entries;
  expect(entries?.[0]?.pages?.[0]?.source_version_id).toBe(ids[3]);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test('denied intake clears private forms and stale confirmation never shows saved', async ({
  page,
}) => {
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({ json: intake() }),
  );
  await page.route('**/dossier/confirmation', (route) =>
    route.fulfill({ status: 409, json: { error: 'stale' } }),
  );
  await connect(page, `/workspace/matters/${caseId}/inventory`);
  await page
    .getByRole('button', { name: 'Save inventory confirmation' })
    .click();
  await expect(
    page.getByText(
      'Confirmation was rejected, stale or has an unknown outcome.',
      { exact: false },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Run explicit check' }),
  ).toBeDisabled();
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({ status: 404, json: { error: 'masked' } }),
  );
  await page
    .getByRole('button', { name: 'Refresh inventory', exact: true })
    .click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /Discard/i })
    .click();
  await expect(
    page.getByRole('button', { name: 'Sign in', exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel('Preserved exhibit')).toHaveCount(0);
});

test('definite validation rejection permits correction with a new operation', async ({
  page,
}) => {
  let saved: {
    request_id: string;
    entries: unknown[];
    inventory_complete: boolean;
  } | null = null;
  let attempts = 0;
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: saved
        ? {
            ...intake(),
            confirmation_id: saved.request_id,
            entries: saved.entries,
            inventory_complete: saved.inventory_complete,
          }
        : intake(),
    }),
  );
  await page.route('**/dossier/confirmation', async (route) => {
    attempts++;
    if (attempts === 1)
      await route.fulfill({ status: 422, json: { error: 'invalid_request' } });
    else {
      saved = route.request().postDataJSON() as typeof saved;
      await route.fulfill({ json: { request_id: saved?.request_id } });
    }
  });
  await connect(page, `/workspace/matters/${caseId}/inventory`);
  await page
    .getByRole('button', { name: 'Save inventory confirmation' })
    .click();
  await expect(
    page.getByText('The confirmation failed validation.', { exact: false }),
  ).toBeVisible();
  await page.getByLabel('Preserved exhibit').selectOption(ids[2]!);
  await page
    .getByRole('button', { name: 'Add alternative source binding' })
    .first()
    .click();
  await expect(page.getByLabel('Preserved exhibit')).toHaveCount(1);
  await expect(page.getByLabel('Candidate binding')).toHaveValue('1');
  await page
    .getByRole('button', {
      name: 'Remove alternative binding for stuk 1',
      exact: true,
    })
    .last()
    .click();
  await expect(page.getByLabel('Preserved exhibit')).toHaveCount(1);
  await page
    .getByRole('button', { name: 'Save inventory confirmation' })
    .click();
  await expect(
    page.getByText('Inventory confirmation saved and freshly read back.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(attempts).toBe(2);
});

test('registered originals show independent unknown and signed verified readbacks before recovery', async ({
  page,
}) => {
  const partial = {
    ...intake(false),
    bundle_signature: 'b'.repeat(64),
    sources: sources.map((source, index) => ({
      ...source,
      readback:
        index === 0
          ? 'verified'
          : index === 2
            ? 'integrity_mismatch'
            : 'unknown',
      processing: 'unavailable',
    })),
  };
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({ json: partial }),
  );
  await connect(page, `/workspace/matters/${caseId}/sources`);
  await expect(
    page.getByRole('region', { name: 'Registered original status' }),
  ).toBeVisible();
  const readbackCells = page
    .getByRole('region', { name: 'Registered original status' })
    .locator('tbody tr td:nth-child(4)');
  await expect(readbackCells.filter({ hasText: /^verified$/ })).toHaveCount(1);
  await expect(readbackCells.filter({ hasText: /^unknown$/ })).toHaveCount(2);
  await expect(
    readbackCells.filter({ hasText: /^integrity mismatch$/ }),
  ).toHaveCount(1);
  await expect(
    page.getByRole('link', { name: 'Review inventory and page mappings' }),
  ).toHaveCount(0);
  await expect(
    page.getByRole('button', { name: 'Preserve or reconcile originals' }),
  ).toBeVisible();
});

test('Roman printed page and detector miss remain review-needed after durable confirmation', async ({
  page,
}) => {
  let saved: Record<string, unknown> | null = null;
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: saved
        ? {
            ...intake(),
            sources: sources.map((s) => ({
              ...s,
              readback: 'verified',
              page_count: s.role === 'exhibit' ? 6 : null,
            })),
            entries: saved.entries,
            exceptions: saved.exceptions,
            inventory_complete: false,
            confirmation_id: saved.request_id,
          }
        : {
            ...intake(),
            sources: sources.map((s) => ({
              ...s,
              readback: 'verified',
              page_count: s.role === 'exhibit' ? 6 : null,
            })),
          },
    }),
  );
  await page.route('**/dossier/confirmation', async (route) => {
    saved = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({ json: { request_id: saved.request_id } });
  });
  await connect(page, `/workspace/matters/${caseId}/inventory`);
  await page.getByLabel('Preserved exhibit').selectOption(ids[2]!);
  await page.getByLabel('Page label', { exact: true }).fill('IC');
  await page.getByLabel('Physical PDF page').fill('6');
  await page
    .getByLabel('Mapping rationale')
    .fill('Inspected real printed label');
  await page.getByRole('button', { name: 'Add inspected mapping' }).click();
  await expect(
    page.getByText('Use a unique literal numeric or canonical Roman label', {
      exact: false,
    }),
  ).toBeVisible();
  await page.getByLabel('Page label', { exact: true }).fill('iv');
  await page.getByRole('button', { name: 'Add inspected mapping' }).click();
  await expect(
    page.getByText('printed iv → PDF 6:', { exact: false }),
  ).toBeVisible();
  await page.locator('.inventory-exceptions-disclosure > summary').click();
  await page.getByLabel('Exact inventory excerpt').fill('Annex 9');
  await page
    .getByLabel('Reason for human review')
    .fill('Detector missed a literal source reference');
  await page
    .getByRole('button', { name: 'Add review-needed exception' })
    .click();
  await expect(page.getByRole('checkbox')).toBeDisabled();
  await page
    .getByRole('button', { name: 'Save inventory confirmation' })
    .click();
  await expect(
    page.getByText('Inventory confirmation saved and freshly read back.', {
      exact: false,
    }),
  ).toBeVisible();
  const confirmation = saved as Record<string, unknown> | null;
  expect(confirmation?.['inventory_complete']).toBe(false);
  expect(
    (confirmation?.['exceptions'] as { review_state: string }[])[0]
      ?.review_state,
  ).toBe('review_needed');
  expect(
    (
      confirmation?.['entries'] as {
        pages: { label: string; pdf_page: number }[];
      }[]
    )[0]?.pages[0],
  ).toMatchObject({
    label: 'iv',
    pdf_page: 6,
  });
});

test('oversized inventory is refused before any browser write', async ({
  page,
}) => {
  let writes = 0;
  await page.route('**/intake/matters/' + caseId, (route) =>
    route.fulfill({ json: intake(false) }),
  );
  await page.route('**/intake/matters/' + caseId + '/manifests', (route) => {
    writes++;
    return route.fulfill({ json: intake(false) });
  });
  await page.route(
    '**/intake/matters/' + caseId + '/sources/*/*/bytes',
    (route) => {
      writes++;
      return route.fulfill({ status: 500 });
    },
  );

  await connect(page, '/workspace/matters/' + caseId + '/sources');
  await page.getByLabel('DOCX draft', { exact: true }).setInputFiles({
    name: sources[0]!.filename,
    mimeType: sources[0]!.media_type,
    buffer: Buffer.from('synthetic original'),
  });
  await page.getByLabel('UTF-8 inventory', { exact: true }).setInputFiles({
    name: sources[1]!.filename,
    mimeType: sources[1]!.media_type,
    buffer: Buffer.alloc(1_048_577, 65),
  });
  await page.locator('input[name="exhibits"]').setInputFiles(
    sources.slice(2).map((s) => ({
      name: s.filename,
      mimeType: s.media_type,
      buffer: Buffer.from('synthetic original'),
    })),
  );
  await page
    .getByRole('button', { name: 'Preserve or reconcile originals' })
    .click();
  await expect(
    page.getByText('No completed intake receipt was received.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(writes).toBe(0);
});

test('rights-enforced staged upload reveals source rights panels without signing out', async ({
  page,
}) => {
  let rightsRecorded = false;
  const receipts: ReceiptRows = new Map();
  let byteCalls = 0;
  const reservedView = {
    ...intake(false),
    sources: sources.map((s) => ({
      ...s,
      readback: 'unknown',
      processing: 'preserved',
    })),
  };
  await page.route('**/intake/matters/' + caseId, (route) =>
    route.fulfill({ json: intake(rightsRecorded, sources, receipts) }),
  );
  await page.route('**/intake/matters/' + caseId + '/manifests', (route) => {
    const req = route.request().postDataJSON() as {
      files: { filename: string; sha256: string; byte_length: number }[];
    };
    return route.fulfill({
      json: {
        ...reservedView,
        sources: reservedView.sources.map((s) => {
          const sent = req.files.find((f) => f.filename === s.filename);
          return {
            ...s,
            sha256: sent?.sha256 ?? s.sha256,
            byte_length: sent?.byte_length ?? s.byte_length,
          };
        }),
      },
    });
  });
  await page.route(`**/intake/matters/${caseId}/sources/*/*/bytes`, (route) => {
    byteCalls++;
    if (!rightsRecorded) {
      return route.fulfill({ status: 404, json: { error: 'rights_missing' } });
    }
    const match = route
      .request()
      .url()
      .match(/\/sources\/([^/]+)\/([^/]+)\/bytes$/);
    const vid = match?.[2] ?? '';
    const src = sources.find((s) => s.version_id === vid)!;
    return route.fulfill({
      json: {
        schema: 'caseproof-workspace-source-upload-v1',
        case_id: caseId,
        source: verifiedUpload(route, src, receipts),
        total_pdf_pages: 2,
        readback_complete: true,
      },
    });
  });
  await page.route('**/rights', (route) => {
    const match = route
      .request()
      .url()
      .match(/versions\/([^/]+)\/rights$/);
    const versionId = match?.[1] ?? '';
    return route.fulfill({
      json: {
        schema: 'caseproof-source-rights-v1',
        case_id: caseId,
        document_id:
          sources.find((s) => s.version_id === versionId)?.document_id ?? '',
        version_id: versionId,
        recorded: {
          policy_status: 'missing',
          policy_version: 0,
          authorization_reference_present: false,
          process: false,
          export: false,
          indexForSearch: false,
          useAcrossMatters: false,
        },
        effective: {
          policy_status: 'missing',
          policy_version: 0,
          authorization_reference_present: false,
          process: false,
          export: false,
          indexForSearch: false,
          useAcrossMatters: false,
        },
        effective_parent_policy_versions: [],
        effective_block_reason: null,
        inherited_from_version_id: null,
        recorded_by_user_id: null,
        recorded_at: null,
      },
    });
  });

  await connect(page, '/workspace/matters/' + caseId + '/sources');
  await page.getByLabel('DOCX draft', { exact: true }).setInputFiles({
    name: sources[0]!.filename,
    mimeType: sources[0]!.media_type,
    buffer: Buffer.from('synthetic original'),
  });
  await page.getByLabel('UTF-8 inventory', { exact: true }).setInputFiles({
    name: sources[1]!.filename,
    mimeType: sources[1]!.media_type,
    buffer: Buffer.from('synthetic original'),
  });
  await page.locator('input[name="exhibits"]').setInputFiles(
    sources.slice(2).map((s) => ({
      name: s.filename,
      mimeType: s.media_type,
      buffer: Buffer.from('synthetic original'),
    })),
  );
  await page
    .getByRole('button', { name: 'Preserve or reconcile originals' })
    .click();
  await expect(
    page.getByText(
      'Originals are reserved. Record processing and export rights',
      { exact: false },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Sign in', exact: true }),
  ).toHaveCount(0);
  await expect(page.locator('.source-rights-toggle')).toHaveCount(4);
  expect(byteCalls).toBe(1);

  rightsRecorded = true;
  await page
    .getByRole('button', { name: 'Preserve or reconcile originals' })
    .click();
  await expect(
    page.getByText('All originals passed fresh authorized hash readback.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(byteCalls).toBe(5);
});

for (const mode of ['complete', 'rights-lost'] as const) {
  test(`staged upload runs bounded concurrency after single-probe rights check: ${mode}`, async ({
    page,
  }) => {
    const twelveSources = [
      sources[0]!,
      sources[1]!,
      ...Array.from({ length: 10 }, (_, idx) => ({
        filename: `concurrent_${idx + 1}.pdf`,
        role: 'exhibit' as const,
        document_id: mkId(30 + idx),
        version_id: mkId(30 + idx),
        sha256: String(idx % 10).repeat(64),
        byte_length: 20,
        media_type: 'application/pdf',
        page_count: 1,
        processing: 'text_extracted' as const,
      })),
    ];
    const capacityProof =
      '1700000000:' + Array(10).fill('1').join(',') + ':' + 'a'.repeat(64);
    let rightsReady = false;
    let inFlight = 0;
    let maxInFlight = 0;
    let byteCalls = 0;
    const uploaded = new Set<string>();
    const receipts: ReceiptRows = new Map();

    await page.route(`**/intake/matters/${caseId}`, (route) =>
      route.fulfill({
        json: intake(
          uploaded.size === twelveSources.length,
          twelveSources,
          receipts,
        ),
      }),
    );
    await page.route(`**/intake/matters/${caseId}/manifests`, (route) => {
      const req = route.request().postDataJSON() as {
        files: { filename: string; sha256: string; byte_length: number }[];
      };
      return route.fulfill({
        json: {
          ...intake(false, twelveSources),
          capacity_proof: capacityProof,
          sources: twelveSources.map((s) => {
            const sent = req.files.find((f) => f.filename === s.filename);
            return {
              ...s,
              sha256: sent?.sha256 ?? s.sha256,
              byte_length: sent?.byte_length ?? s.byte_length,
              readback: 'unknown',
              processing: 'unavailable',
            };
          }),
        },
      });
    });
    await page.route(
      `**/intake/matters/${caseId}/sources/*/*/bytes`,
      async (route) => {
        byteCalls++;
        if (!rightsReady) {
          await route.fulfill({
            status: 403,
            json: { error: 'rights_missing' },
          });
          return;
        }
        const requestNumber = byteCalls;
        const isExhibit = twelveSources.some(
          (s) =>
            s.role === 'exhibit' &&
            route.request().url().includes(s.version_id),
        );
        if (isExhibit) {
          expect(route.request().headers()['x-caseproof-page-proofs']).toBe(
            capacityProof,
          );
        }
        inFlight++;
        if (inFlight > maxInFlight) maxInFlight = inFlight;
        if (mode === 'rights-lost' && requestNumber === 3) {
          inFlight--;
          await route.fulfill({
            status: 403,
            json: { error: 'rights_revoked' },
          });
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 100));
        const match = route
          .request()
          .url()
          .match(/\/sources\/([^/]+)\/([^/]+)\/bytes$/);
        const vid = match?.[2] ?? '';
        uploaded.add(vid);
        const src = twelveSources.find((s) => s.version_id === vid)!;
        inFlight--;
        await route.fulfill({
          json: {
            schema: 'caseproof-workspace-source-upload-v1',
            case_id: caseId,
            source: verifiedUpload(route, src, receipts),
            total_pdf_pages: uploaded.size,
            readback_complete: uploaded.size === twelveSources.length,
          },
        });
      },
    );
    await page.route('**/rights', (route) => {
      const match = route
        .request()
        .url()
        .match(/versions\/([^/]+)\/rights$/);
      const versionId = match?.[1] ?? '';
      return route.fulfill({
        json: {
          schema: 'caseproof-source-rights-v1',
          case_id: caseId,
          document_id:
            twelveSources.find((s) => s.version_id === versionId)
              ?.document_id ?? '',
          version_id: versionId,
          recorded: {
            policy_status: 'missing',
            policy_version: 0,
            authorization_reference_present: false,
            process: false,
            export: false,
            indexForSearch: false,
            useAcrossMatters: false,
          },
          effective: {
            policy_status: 'missing',
            policy_version: 0,
            authorization_reference_present: false,
            process: false,
            export: false,
            indexForSearch: false,
            useAcrossMatters: false,
          },
          effective_parent_policy_versions: [],
          effective_block_reason: null,
          inherited_from_version_id: null,
          recorded_by_user_id: null,
          recorded_at: null,
        },
      });
    });

    await connect(page, `/workspace/matters/${caseId}/sources`);
    await page.getByLabel('DOCX draft', { exact: true }).setInputFiles({
      name: 'draft.docx',
      mimeType: docx,
      buffer: Buffer.from('synthetic draft'),
    });
    await page.getByLabel('UTF-8 inventory', { exact: true }).setInputFiles({
      name: 'inventory.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('Piece 1'),
    });
    await page.locator('input[name="exhibits"]').setInputFiles(
      twelveSources.slice(2).map((s) => ({
        name: s.filename,
        mimeType: 'application/pdf',
        buffer: Buffer.from(`synthetic ${s.filename}`),
      })),
    );
    await page
      .getByRole('button', { name: 'Preserve or reconcile originals' })
      .click();
    await expect(
      page.getByText(
        'Originals are reserved. Record processing and export rights',
        { exact: false },
      ),
    ).toBeVisible();
    expect(byteCalls).toBe(1);

    rightsReady = true;
    await page
      .getByRole('button', { name: 'Preserve or reconcile originals' })
      .click();
    if (mode === 'rights-lost') {
      await expect(
        page.getByText(
          'Originals are reserved. Record processing and export rights',
          { exact: false },
        ),
      ).toBeVisible();
      // One rejected rights probe, one successful probe, at most six in flight;
      // no new calls once the runtime sees revocation, and no global success banner.
      expect(byteCalls).toBeGreaterThanOrEqual(3);
      expect(byteCalls).toBeLessThanOrEqual(8);
      await expect(
        page.getByText('All originals passed fresh authorized hash readback.', {
          exact: false,
        }),
      ).toHaveCount(0);
      return;
    }
    await expect(
      page.getByText('All originals passed fresh authorized hash readback.', {
        exact: false,
      }),
    ).toBeVisible();
    expect(byteCalls).toBe(13);
    expect(maxInFlight).toBeGreaterThan(1);
    expect(maxInFlight).toBeLessThanOrEqual(6);
  });
}

for (const mode of [
  'recover',
  'repeat',
  'generic',
  'mixed-status',
  'drift',
  'incomplete',
] as const) {
  test(`final signed read does not replay registration or upload: ${mode}`, async ({
    page,
  }) => {
    const bytes = Buffer.from('synthetic final read');
    const rows = sources.map((s) => ({
      ...s,
      byte_length: bytes.length,
      sha256: createHash('sha256').update(bytes).digest('hex'),
    }));
    let registrations = 0;
    let uploads = 0;
    let finals = 0;
    await page.route(`**/intake/matters/${caseId}`, (route) => {
      if (uploads !== rows.length)
        return route.fulfill({ json: intake(false) });
      finals++;
      if (mode === 'incomplete')
        return route.fulfill({
          json: { ...intake(true, rows), readback_complete: false },
        });
      if (finals === 1 || mode === 'repeat')
        return route.fulfill({
          status: mode === 'mixed-status' ? 409 : 503,
          headers:
            mode === 'generic' ? {} : { 'X-CaseProof-Readback': 'temporary' },
          json: { detail: 'Unavailable' },
        });
      return route.fulfill({
        json: intake(
          true,
          mode === 'drift'
            ? rows.map((s, i) =>
                i === 3 ? { ...s, sha256: 'e'.repeat(64) } : s,
              )
            : rows,
        ),
      });
    });
    await page.route(`**/intake/matters/${caseId}/manifests`, (route) => {
      registrations++;
      return route.fulfill({
        json: {
          ...intake(false),
          sources: rows.map((s) => ({ ...s, readback: 'unknown' })),
        },
      });
    });
    await page.route(
      `**/intake/matters/${caseId}/sources/*/*/bytes`,
      (route) => {
        const row = rows.find((s) =>
          route
            .request()
            .url()
            .endsWith(`/${s.document_id}/${s.version_id}/bytes`),
        )!;
        uploads++;
        return route.fulfill({
          json: {
            schema: 'caseproof-workspace-source-upload-v1',
            case_id: caseId,
            source: verifiedUpload(route, row),
            total_pdf_pages: 2,
            readback_complete: uploads === rows.length,
          },
        });
      },
    );
    await connect(page, `/workspace/matters/${caseId}/sources`);
    const files = rows.map((s) => ({
      name: s.filename,
      mimeType: s.media_type,
      buffer: bytes,
    }));
    await page
      .getByLabel('DOCX draft', { exact: true })
      .setInputFiles(files[0]!);
    await page
      .getByLabel('UTF-8 inventory', { exact: true })
      .setInputFiles(files[1]!);
    await page.locator('input[name="exhibits"]').setInputFiles(files.slice(2));
    await page
      .getByRole('button', { name: 'Preserve or reconcile originals' })
      .click();
    const success = page.getByText(
      'All originals passed fresh authorized hash readback.',
      { exact: false },
    );
    if (mode === 'recover') await expect(success).toBeVisible();
    else {
      await expect(
        page.getByText('No completed intake receipt was received.', {
          exact: false,
        }),
      ).toBeVisible();
      await expect(success).toHaveCount(0);
    }
    expect(finals).toBe(
      mode === 'generic' || mode === 'mixed-status' || mode === 'incomplete'
        ? 1
        : 2,
    );
    expect(uploads).toBe(rows.length);
    expect(registrations).toBe(1);
  });
}

test('same-name different bytes are refused and explicit replacement changes the manifest digest without reusing progress', async ({
  page,
}) => {
  const manifests: Array<{ filename: string; sha256: string }[]> = [];
  await page.route('**/v2/workspace/intake/matters/' + caseId, (route) =>
    route.fulfill({ json: intake(false) }),
  );
  await page.route(
    '**/v2/workspace/intake/matters/' + caseId + '/manifests',
    async (route) => {
      manifests.push(route.request().postDataJSON().files);
      await route.fulfill({ status: 422, json: { error: 'synthetic_stop' } });
    },
  );
  await connect(page, '/workspace/matters/' + caseId + '/sources');
  await page.getByLabel('DOCX draft', { exact: true }).setInputFiles({
    name: 'draft.docx',
    mimeType: docx,
    buffer: Buffer.from('DOCX'),
  });
  await page.getByLabel('UTF-8 inventory', { exact: true }).setInputFiles({
    name: 'inventory.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('Pièce 1\nPièce 2'),
  });
  const input = page.locator('input[name="exhibits"]');
  const first = Buffer.from('%PDF-1.4\nA');
  const replacement = Buffer.from('%PDF-1.4\nB');
  await input.setInputFiles([
    { name: 'same.pdf', mimeType: 'application/pdf', buffer: first },
    {
      name: 'other.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.4\nOTHER'),
    },
  ]);
  await expect(
    page.getByText('Selected: 2 / 50 PDF exhibit(s)', { exact: false }),
  ).toBeVisible();
  await input.setInputFiles({
    name: 'same.pdf',
    mimeType: 'application/pdf',
    buffer: replacement,
  });
  await expect(
    page.getByText(/Different contents use the same filename: same.pdf/),
  ).toBeVisible();
  const preserve = page.getByRole('button', {
    name: 'Preserve or reconcile originals',
  });
  await preserve.click();
  await expect.poll(() => manifests.length).toBe(1);
  await expect(preserve).toBeEnabled();
  expect(manifests[0]?.find((f) => f.filename === 'same.pdf')?.sha256).toBe(
    createHash('sha256').update(first).digest('hex'),
  );
  await page
    .getByRole('button', { name: 'Remove same.pdf', exact: true })
    .click();
  await input.setInputFiles({
    name: 'same.pdf',
    mimeType: 'application/pdf',
    buffer: replacement,
  });
  await expect(
    page.getByRole('row').filter({ hasText: 'same.pdf' }),
  ).toContainText('Queued');
  await preserve.click();
  await expect.poll(() => manifests.length).toBe(2);
  expect(manifests[1]?.filter((f) => f.filename === 'same.pdf')).toHaveLength(
    1,
  );
  expect(manifests[1]?.find((f) => f.filename === 'same.pdf')?.sha256).toBe(
    createHash('sha256').update(replacement).digest('hex'),
  );
});
