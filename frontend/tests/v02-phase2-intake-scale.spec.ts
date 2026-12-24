import { test, expect } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefId = '00000001-1111-4111-8111-111111111111';
const mkId = (n: number) =>
  `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`;
const docxMime =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

function build52Sources() {
  const draft = {
    filename: 'conclusions.docx',
    role: 'draft' as const,
    document_id: briefId,
    version_id: briefId,
    sha256: 'a'.repeat(64),
    byte_length: 4096,
    media_type: docxMime,
    page_count: null,
    readback: 'verified' as const,
    processing: 'preserved' as const,
  };
  const inventory = {
    filename: 'bordereau.txt',
    role: 'inventory' as const,
    document_id: mkId(2),
    version_id: mkId(2),
    sha256: 'b'.repeat(64),
    byte_length: 2048,
    media_type: 'text/plain',
    page_count: null,
    readback: 'verified' as const,
    processing: 'preserved' as const,
  };
  const exhibits = Array.from({ length: 50 }, (_, idx) => {
    const n = idx + 1;
    const id = mkId(n + 2);
    return {
      filename: `exhibit-${String(n).padStart(2, '0')}.pdf`,
      role: 'exhibit' as const,
      document_id: id,
      version_id: id,
      sha256: n.toString(16).padStart(64, '0'),
      byte_length: 8192 + n,
      media_type: 'application/pdf',
      page_count: 20,
      readback: 'verified' as const,
      processing: n % 10 === 0 ? ('partial' as const) : ('preserved' as const),
    };
  });
  return [draft, inventory, ...exhibits];
}

function build50Entries(sources: ReturnType<typeof build52Sources>) {
  const exhibits = sources.filter((s) => s.role === 'exhibit');
  return exhibits.map((src, idx) => ({
    label: 'piece' as const,
    number: String(idx + 1),
    source_version_id: idx === 49 ? null : src.version_id,
    pages: [],
  }));
}

function rightsResponse(
  docId: string,
  versionId: string,
  policyStatus: 'missing' | 'present' = 'missing',
) {
  const proj = {
    policy_status: policyStatus,
    policy_version: policyStatus === 'present' ? 1 : 0,
    origin: policyStatus === 'present' ? 'CLIENT_UPLOAD' : null,
    classification: policyStatus === 'present' ? 'CLIENT_CONFIDENTIAL' : null,
    authorization_reference_present: policyStatus === 'present',
    process: false,
    export: false,
    indexForSearch: false,
    useAcrossMatters: false,
  };
  return {
    schema: 'caseproof-source-rights-v1',
    case_id: caseId,
    document_id: docId,
    version_id: versionId,
    effective: proj,
    recorded: proj,
    effective_block_reason: policyStatus === 'missing' ? 'self_missing' : null,
    recorded_by_user_id: null,
    recorded_at: null,
    inherited_from_version_id: null,
    effective_parent_policy_versions: [],
  };
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-phase2' };
  });
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route('**/deep-review/consent-policy', (route) =>
    route.fulfill({ status: 404, json: { detail: 'not_enabled' } }),
  );
});

test('52-original Sources view keeps sticky CTA visible, mounts at most 1 rights drawer, and guards dirty switch with accessible dialog', async ({
  page,
}) => {
  const sources = build52Sources();
  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-intake-v1',
        case_id: caseId,
        brief_id: briefId,
        bundle_signature: 'c'.repeat(64),
        sources,
        entries: build50Entries(sources),
        confirmation_id: null,
        inventory_complete: false,
        readback_complete: true,
        total_pdf_pages: 1000,
        max_total_dossier_pages: 1000,
      },
    }),
  );
  await page.route(
    `**/v2/matters/${caseId}/sources/*/versions/*/rights`,
    (r) => {
      const match = r
        .request()
        .url()
        .match(/\/sources\/([^/]+)\/versions\/([^/]+)\/rights/);
      return r.fulfill({
        json: rightsResponse(match?.[1] ?? briefId, match?.[2] ?? briefId),
      });
    },
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/workspace/matters/${caseId}/sources`);
  await page.getByRole('button', { name: 'Connect session' }).click();

  await expect(
    page.getByRole('heading', {
      name: 'Registered originals and signed readback (52)',
    }),
  ).toBeVisible();

  // Sticky next-action bar stays within initial viewport height.
  const stickyBar = page.getByRole('region', { name: 'Next action' });
  await expect(stickyBar).toBeVisible();
  const initialBox = await stickyBar.boundingBox();
  expect(initialBox).not.toBeNull();
  expect(initialBox!.y + initialBox!.height).toBeLessThanOrEqual(900);

  // Open row 1 rights drawer, edit mandate ref, then try switching to row 50.
  await page.getByRole('button', { name: /conclusions\.docx/i }).click();
  await expect(page.locator('.source-rights-panel')).toHaveCount(1);
  await expect(
    page
      .getByText('Recorded · version 1')
      .or(page.getByText('Not recorded (blocked by default)'))
      .first(),
  ).toBeVisible();

  const refInput = page.getByLabel(
    'Firm mandate reference (engagement letter or mandate ID)',
  );
  await refInput.fill('MANDATE-UNSAVED-001');

  // Filter down to exhibit-50.pdf and attempt to switch while dirty.
  await page.getByPlaceholder('Filter originals…').fill('exhibit-50.pdf');
  const exhibit50Btn = page.getByRole('button', { name: /exhibit-50\.pdf/i });
  await expect(exhibit50Btn).toBeVisible();
  await exhibit50Btn.click();

  // Must open accessible <dialog>, never window.confirm.
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await page.getByRole('button', { name: 'Stay here' }).click();
  await expect(dialog).not.toBeVisible();
  await expect(refInput).toHaveValue('MANDATE-UNSAVED-001');
  await expect(page.locator('.source-rights-panel')).toHaveCount(1);

  // Confirm discard to switch drawer to exhibit-50.pdf (still only 1 mounted).
  await exhibit50Btn.click();
  await expect(dialog).toBeVisible();
  await page.getByRole('button', { name: /Discard/i }).click();
  await expect(page.locator('.source-rights-panel')).toHaveCount(1);
  await expect(
    page.getByRole('heading', { name: /exhibit-50\.pdf/ }),
  ).toBeVisible();

  // Mobile 390×844: sticky bar visible and zero horizontal overflow.
  await page.getByPlaceholder('Filter originals…').fill('');
  await page.setViewportSize({ width: 390, height: 844 });
  const mobileBox = await stickyBar.boundingBox();
  expect(mobileBox).not.toBeNull();
  expect(mobileBox!.y + mobileBox!.height).toBeLessThanOrEqual(844);
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
});

test('Intake PDF picker appends, deduplicates by filename, removes one, and clears queue', async ({
  page,
}) => {
  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-intake-v1',
        case_id: caseId,
        brief_id: null,
        bundle_signature: null,
        sources: [],
        entries: [],
        confirmation_id: null,
        inventory_complete: false,
        readback_complete: false,
        total_pdf_pages: 0,
        max_total_dossier_pages: 1000,
      },
    }),
  );

  await page.goto(`/workspace/matters/${caseId}/sources`);
  await page.getByRole('button', { name: 'Connect session' }).click();

  const pdfInput = page.locator('input[name="exhibits"]');
  await pdfInput.setInputFiles([
    { name: 'one.pdf', mimeType: 'application/pdf', buffer: Buffer.from('1') },
    { name: 'two.pdf', mimeType: 'application/pdf', buffer: Buffer.from('2') },
  ]);
  await expect(page.getByText('Selected: 2 / 50 PDF exhibit(s)')).toBeVisible();

  // Adding a duplicate filename + one new file results in 3 unique files.
  await pdfInput.setInputFiles([
    { name: 'two.pdf', mimeType: 'application/pdf', buffer: Buffer.from('22') },
    {
      name: 'three.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('3'),
    },
  ]);
  await expect(page.getByText('Selected: 3 / 50 PDF exhibit(s)')).toBeVisible();

  await page.getByRole('button', { name: 'Remove two.pdf' }).click();
  await expect(page.getByText('Selected: 2 / 50 PDF exhibit(s)')).toBeVisible();

  await page.getByRole('button', { name: 'Clear PDF queue' }).click();
  await expect(page.getByText('Selected: 0 / 50 PDF exhibit(s)')).toBeVisible();
});

test('50-exhibit 1,000-page Inventory mounts at most 3 selects, edits 50th exhibit with controlled mappings, and keeps footer visible', async ({
  page,
}) => {
  const sources = build52Sources();
  const entries = build50Entries(sources);
  let savedPayload: {
    request_id: string;
    entries: Array<{
      label: string;
      number: string;
      source_version_id: string | null;
      pages: unknown[];
    }>;
  } | null = null;

  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-intake-v1',
        case_id: caseId,
        brief_id: briefId,
        bundle_signature: 'c'.repeat(64),
        sources,
        entries: savedPayload ? savedPayload.entries : entries,
        confirmation_id: savedPayload ? savedPayload.request_id : null,
        inventory_complete: Boolean(savedPayload),
        readback_complete: true,
        total_pdf_pages: 1000,
        max_total_dossier_pages: 1000,
      },
    }),
  );
  await page.route('**/dossier/confirmation', async (route) => {
    savedPayload = route.request().postDataJSON() as typeof savedPayload;
    await route.fulfill({
      json: {
        request_id: savedPayload!.request_id,
        reviewer_id: mkId(99),
      },
    });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/workspace/matters/${caseId}/inventory`);
  await page.getByRole('button', { name: 'Connect session' }).click();

  await expect(
    page.getByRole('status', { name: 'Inventory summary' }),
  ).toContainText('50 exhibits');
  await expect(
    page.getByRole('status', { name: 'Inventory summary' }),
  ).toContainText('1000 / 1000 pages');

  // At most 3 <select> controls mounted (single active exhibit editor + page space + closed exceptions disclosure).
  expect(await page.locator('select:visible').count()).toBeLessThanOrEqual(3);

  // Sticky confirmation footer visible at initial viewport.
  const saveBtn = page.getByRole('button', {
    name: 'Save inventory confirmation',
  });
  await expect(saveBtn).toBeVisible();
  const saveBox = await saveBtn.boundingBox();
  expect(saveBox).not.toBeNull();
  expect(saveBox!.y + saveBox!.height).toBeLessThanOrEqual(900);

  // Filter to 50th exhibit, bind it, test invalid mapping validation, then add valid mapping.
  await page.getByPlaceholder('Search exhibit or filename…').fill('piece 50');
  await page
    .getByRole('button', { name: 'Edit piece 50', exact: true })
    .click();
  await expect(page.locator('legend', { hasText: 'piece 50' })).toBeVisible();

  await page.getByLabel('Preserved exhibit').selectOption(mkId(52));
  await page.getByLabel('Page label', { exact: true }).fill('invalid!');
  await page.getByLabel('Physical PDF page', { exact: true }).fill('99');
  await page.getByLabel('Mapping rationale').fill('x');
  await page.getByRole('button', { name: 'Add inspected mapping' }).click();
  await expect(
    page.getByText(/Use a unique literal numeric or canonical Roman label/),
  ).toBeVisible();

  await page.getByLabel('Page label', { exact: true }).fill('iv');
  await page.getByLabel('Physical PDF page', { exact: true }).fill('4');
  await page
    .getByLabel('Mapping rationale')
    .fill('Inspected Roman folio iv on PDF p.4');
  await page.getByRole('button', { name: 'Add inspected mapping' }).click();
  await expect(page.getByText('printed iv → PDF 4')).toBeVisible();

  await page.getByRole('checkbox').check();
  await saveBtn.click();
  await expect(
    page.getByText('Inventory confirmation saved and freshly read back.', {
      exact: false,
    }),
  ).toBeVisible();
  expect(savedPayload).not.toBeNull();
  const saved50 = savedPayload!.entries.find((e) => e.number === '50');
  expect(saved50?.source_version_id).toBe(mkId(52));
  expect(saved50?.pages).toEqual([
    {
      label: 'iv',
      pdf_page: 4,
      rationale: 'Inspected Roman folio iv on PDF p.4',
      space: 'printed',
    },
  ]);
});
