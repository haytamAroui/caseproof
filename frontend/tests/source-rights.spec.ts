import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const caseId = '11111111-1111-4111-8111-111111111111';
const docIds = [3, 4, 5, 6].map(
  (n) => `${n.toString().repeat(8)}-1111-4111-8111-111111111111`,
);
const versionIds = [3, 4, 5, 6].map(
  (n) => `${n.toString().repeat(8)}-2222-4222-8222-222222222222`,
);
const parentVersionId = '99999999-9999-4999-8999-999999999999';
const docx =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

const sources = ['draft.docx', 'inventory.txt', 'text.pdf', 'scan.pdf'].map(
  (filename, i) => ({
    filename,
    role: i === 0 ? 'draft' : i === 1 ? 'inventory' : 'exhibit',
    document_id: docIds[i]!,
    version_id: versionIds[i]!,
    sha256: 'a'.repeat(64),
    byte_length: 12,
    media_type: i === 0 ? docx : i === 1 ? 'text/plain' : 'application/pdf',
    page_count: i >= 2 ? 1 : null,
    processing: i === 3 ? 'partial' : 'preserved',
  }),
);

function intakePayload() {
  return {
    schema: 'caseproof-workspace-intake-v1',
    case_id: caseId,
    brief_id: versionIds[0]!,
    bundle_signature: 'b'.repeat(64),
    sources: sources.map((s) => ({ ...s, readback: 'verified' })),
    entries: [
      { label: 'stuk', number: '1', source_version_id: null, pages: [] },
    ],
    confirmation_id: null,
    inventory_complete: false,
    readback_complete: true,
  };
}

function missingProjection() {
  return {
    policy_status: 'missing' as const,
    policy_version: 0,
    origin: null,
    classification: null,
    authorization_reference_present: false,
    process: false,
    indexForSearch: false,
    useAcrossMatters: false,
    export: false,
  };
}

function presentProjection(
  overrides: {
    policy_version?: number;
    authorization_reference_present?: boolean;
    process?: boolean;
    export?: boolean;
    indexForSearch?: boolean;
    useAcrossMatters?: boolean;
  } = {},
) {
  return {
    policy_status: 'present' as const,
    policy_version: overrides.policy_version ?? 1,
    origin: 'CLIENT_UPLOAD' as const,
    classification: 'CLIENT_CONFIDENTIAL' as const,
    authorization_reference_present:
      overrides.authorization_reference_present ?? true,
    process: overrides.process ?? true,
    indexForSearch: overrides.indexForSearch ?? false,
    useAcrossMatters: overrides.useAcrossMatters ?? false,
    export: overrides.export ?? true,
  };
}

function rightsView(
  documentId: string,
  versionId: string,
  recorded:
    ReturnType<typeof missingProjection> | ReturnType<typeof presentProjection>,
  effective:
    ReturnType<typeof missingProjection> | ReturnType<typeof presentProjection>,
  effectiveParentPolicyVersions: {
    version_id: string;
    policy_version: number;
  }[] = [],
  options: {
    blockReason?:
      | 'self_missing'
      | 'parent_missing'
      | 'parent_classification_mismatch'
      | null;
    inheritedFromVersionId?: string | null;
  } = {},
) {
  const blockReason =
    options.blockReason !== undefined
      ? options.blockReason
      : recorded.policy_status === 'missing'
        ? 'self_missing'
        : effective.policy_status === 'missing'
          ? 'parent_missing'
          : null;
  return {
    schema: 'caseproof-source-rights-v1',
    case_id: caseId,
    document_id: documentId,
    version_id: versionId,
    recorded,
    effective,
    effective_block_reason: blockReason,
    recorded_by_user_id:
      recorded.policy_status === 'present'
        ? '55555555-5555-4555-8555-555555555555'
        : null,
    recorded_at:
      recorded.policy_status === 'present' ? '2026-12-20T07:40:00+00:00' : null,
    inherited_from_version_id:
      recorded.policy_status === 'present'
        ? (options.inheritedFromVersionId ?? null)
        : null,
    effective_parent_policy_versions: effectiveParentPolicyVersions,
  };
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-rights' };
  });
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (route) =>
    route.fulfill({ json: intakePayload() }),
  );
});

async function connect(page: import('@playwright/test').Page, path: string) {
  await page.goto(path);
  await page.getByRole('button', { name: 'Connect session' }).click();
}

test('records v1 rights without echoing firm reference, handles lost-ack retry to v2, omits internal jargon, and passes WCAG 2.2 AA', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;
  let current = rightsView(
    docId,
    verId,
    missingProjection(),
    missingProjection(),
  );
  let getCalls = 0;
  let releaseUpdate!: () => void;
  const holdUpdate = new Promise<void>((resolve) => {
    releaseUpdate = resolve;
  });
  const postLog: {
    body: Record<string, unknown>;
    idempotencyKey: string | null;
    ifMatch: string | null;
  }[] = [];

  await page.route(
    `**/v2/matters/${caseId}/sources/${docId}/versions/${verId}/rights`,
    async (route) => {
      if (route.request().method() === 'GET') {
        getCalls++;
        await route.fulfill({ json: current });
        return;
      }
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const headers = route.request().headers();
      postLog.push({
        body,
        idempotencyKey: headers['idempotency-key'] ?? null,
        ifMatch: headers['if-match'] ?? null,
      });

      if (postLog.length === 1) {
        const proj = presentProjection({
          policy_version: 1,
          authorization_reference_present: Boolean(
            body.authorization_reference,
          ),
          process: Boolean(body.process),
          export: Boolean(body.export),
          indexForSearch: Boolean(body.indexForSearch),
          useAcrossMatters: Boolean(body.useAcrossMatters),
        });
        current = rightsView(docId, verId, proj, proj);
        await route.fulfill({
          json: {
            schema: 'caseproof-source-rights-receipt-v1',
            case_id: caseId,
            document_id: docId,
            version_id: verId,
            request_id: body.request_id,
            policy_version: 1,
            replay: false,
            current,
          },
        });
        return;
      }

      if (postLog.length === 2) {
        await holdUpdate;
        await route.abort('failed');
        return;
      }

      const proj = presentProjection({
        policy_version: 2,
        authorization_reference_present: Boolean(body.authorization_reference),
        process: Boolean(body.process),
        export: Boolean(body.export),
        indexForSearch: Boolean(body.indexForSearch),
        useAcrossMatters: Boolean(body.useAcrossMatters),
      });
      current = rightsView(docId, verId, proj, proj);
      await route.fulfill({
        json: {
          schema: 'caseproof-source-rights-receipt-v1',
          case_id: caseId,
          document_id: docId,
          version_id: verId,
          request_id: body.request_id,
          policy_version: 2,
          replay: true,
          current,
        },
      });
    },
  );

  await connect(page, `/workspace/matters/${caseId}/sources?lang=en`);
  await expect(
    page.getByRole('heading', { name: 'Preserve the source bundle' }),
  ).toBeVisible();
  expect(getCalls).toBe(0);

  await page
    .getByRole('button', { name: 'Processing rights: draft.docx' })
    .click();
  await expect(
    page.getByText('Not recorded (blocked by default)').first(),
  ).toBeVisible();
  expect(getCalls).toBe(1);

  const panelText = await page.locator('.source-rights-panel').innerText();
  for (const jargon of [
    'ADR 0036',
    'CLIENT_UPLOAD',
    'CLIENT_CONFIDENTIAL',
    'rights:manage',
  ]) {
    expect(panelText).not.toContain(jargon);
  }

  await page.getByLabel('Process (verify, extract text & OCR)').check();
  await page
    .getByRole('button', { name: 'Record processing rights (version 1)' })
    .click();
  await expect(
    page.getByText(
      'Enter a non-empty firm mandate reference before enabling processing.',
    ),
  ).toBeVisible();
  expect(postLog).toHaveLength(0);

  const privateRefV1 = 'ENGAGEMENT-2026-PRIVATE-991';
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill(privateRefV1);
  await page.getByLabel('Export within this matter').check();
  await page
    .getByRole('button', { name: 'Record processing rights (version 1)' })
    .click();

  await expect(
    page.getByText('Processing rights saved and confirmed as version 1.'),
  ).toBeVisible();
  await expect(page.getByText('Recorded · version 1').first()).toBeVisible();
  await expect(
    page.getByText('On file (never displayed)').first(),
  ).toBeVisible();
  expect(postLog).toHaveLength(1);
  expect(postLog[0]?.body).toMatchObject({
    expected_version: 0,
    origin: 'CLIENT_UPLOAD',
    classification: 'CLIENT_CONFIDENTIAL',
    authorization_reference: privateRefV1,
    process: true,
    export: true,
    indexForSearch: false,
    useAcrossMatters: false,
  });
  expect(postLog[0]?.idempotencyKey).toBe(postLog[0]?.body.request_id);
  expect(postLog[0]?.ifMatch).toBeNull();
  await expect(page.locator('body')).not.toContainText(privateRefV1);
  await expect(
    page.getByLabel('Firm mandate reference (engagement letter or mandate ID)'),
  ).toHaveValue('');

  const privateRefV2 = 'ENGAGEMENT-2026-PRIVATE-992';
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill(privateRefV2);
  await page.getByLabel('Index for matter search').check();
  const refresh = page.getByRole('button', { name: 'Refresh rights' });
  const toggle = page.locator('.source-rights-toggle[aria-expanded="true"]');
  await page.getByRole('button', { name: 'Record update (version 2)' }).click();
  try {
    await expect.poll(() => postLog.length).toBe(2);
    await expect(refresh).toBeDisabled();
    await expect(toggle).toBeDisabled();
    await refresh.evaluate((button: HTMLButtonElement) => button.click());
    expect(getCalls).toBe(1);
  } finally {
    releaseUpdate();
  }

  await expect(
    page.getByText('We could not confirm whether your update was saved.', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Retry unchanged submission' }),
  ).toBeVisible();
  expect(postLog).toHaveLength(2);
  // In unknown state, Refresh and Hide stay accessible so users are never trapped,
  // while collapsing/reopening or editing-and-reverting preserves the frozen request_id.
  await expect(refresh).toBeEnabled();
  await expect(toggle).toBeEnabled();
  await toggle.click();
  await expect(page.locator('.source-rights-panel')).toHaveCount(1);
  await expect(
    page
      .getByText(
        'Reconcile the uncertain rights update before changing sources.',
      )
      .first(),
  ).toBeVisible();
  expect(postLog).toHaveLength(2);
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill(`${privateRefV2}-tmp`);
  await expect(
    page.getByRole('button', { name: 'Retry unchanged submission' }),
  ).toHaveCount(0);
  await expect(
    page.getByRole('button', { name: 'Record update (version 2)' }),
  ).toBeDisabled();
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill(privateRefV2);
  await expect(
    page.getByRole('button', { name: 'Retry unchanged submission' }),
  ).toBeVisible();

  await page
    .getByRole('button', { name: 'Retry unchanged submission' })
    .click();
  await expect(
    page.getByText('Duplicate submission ignored for version 2.'),
  ).toBeVisible();
  await expect(page.getByText('Recorded · version 2').first()).toBeVisible();
  expect(postLog).toHaveLength(3);
  await expect(refresh).toBeEnabled();
  await expect(toggle).toBeEnabled();
  expect(postLog[2]?.body).toEqual(postLog[1]?.body);
  expect(postLog[2]?.body.request_id).toBe(postLog[1]?.body.request_id);
  expect(postLog[2]?.idempotencyKey).toBe(postLog[1]?.idempotencyKey);
  expect(postLog[2]?.body.expected_version).toBe(1);
  await expect(page.locator('body')).not.toContainText(privateRefV2);

  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test('separates recorded vs parent-restricted effective rights, preserves recorded export=true on save, handles 409 and 403 without signing out', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;
  let version = 1;
  const savedPayloads: Record<string, unknown>[] = [];
  let postAttempt = 0;

  await page.route(
    `**/v2/matters/${caseId}/sources/${docId}/versions/${verId}/rights`,
    async (route) => {
      if (route.request().method() === 'GET') {
        await route.fulfill({
          json: rightsView(
            docId,
            verId,
            presentProjection({
              policy_version: version,
              process: true,
              export: true,
              indexForSearch: false,
            }),
            presentProjection({
              policy_version: version,
              process: true,
              export: false,
              indexForSearch: false,
            }),
            [{ version_id: parentVersionId, policy_version: 1 }],
          ),
        });
        return;
      }
      const body = route.request().postDataJSON() as Record<string, unknown>;
      savedPayloads.push(body);
      postAttempt++;
      if (postAttempt === 1) {
        version = 2;
        const nextRecorded = presentProjection({
          policy_version: 2,
          process: Boolean(body.process),
          export: Boolean(body.export),
          indexForSearch: Boolean(body.indexForSearch),
          useAcrossMatters: Boolean(body.useAcrossMatters),
        });
        const nextEffective = presentProjection({
          policy_version: 2,
          process: Boolean(body.process),
          export: false,
          indexForSearch: Boolean(body.indexForSearch),
          useAcrossMatters: Boolean(body.useAcrossMatters),
        });
        await route.fulfill({
          json: {
            schema: 'caseproof-source-rights-receipt-v1',
            case_id: caseId,
            document_id: docId,
            version_id: verId,
            request_id: body.request_id,
            policy_version: 2,
            replay: false,
            current: rightsView(docId, verId, nextRecorded, nextEffective, [
              { version_id: parentVersionId, policy_version: 1 },
            ]),
          },
        });
        return;
      }
      if (postAttempt === 2) {
        version = 3;
        await route.fulfill({
          status: 409,
          json: { detail: 'stale_policy_version' },
        });
        return;
      }
      await route.fulfill({
        status: 403,
        json: { detail: 'permission_denied' },
      });
    },
  );

  await connect(page, `/workspace/matters/${caseId}/sources?lang=en`);
  await page
    .getByRole('button', { name: 'Processing rights: draft.docx' })
    .click();

  await expect(
    page.getByText('In force now (effective permissions)'),
  ).toBeVisible();
  await expect(page.getByText('Recorded on this version')).toBeVisible();
  await expect(
    page.getByText('Restricted by an earlier version'),
  ).toBeVisible();
  await expect(
    page.getByText('Earlier versions also restricting this file'),
  ).toBeVisible();
  await page.locator('.source-rights-inherited details > summary').click();
  await expect(page.getByText(parentVersionId)).toBeVisible();

  // Form starts from recorded (export=true), NOT effective (export=false).
  await expect(page.getByLabel('Export within this matter')).toBeChecked();

  // Changing only indexForSearch must preserve export=true in recorded decision!
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill('ENGAGEMENT-DERIVED-V2');
  await page.getByLabel('Index for matter search').check();
  await page.getByRole('button', { name: 'Record update (version 2)' }).click();
  await expect(
    page.getByText('Processing rights saved and confirmed as version 2.'),
  ).toBeVisible();
  expect(savedPayloads[0]).toMatchObject({
    expected_version: 1,
    export: true,
    indexForSearch: true,
  });

  // Trigger stale 409 conflict and refresh.
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill('ENGAGEMENT-CONFLICT');
  await page.getByRole('button', { name: 'Record update (version 3)' }).click();
  await expect(
    page.getByText('Another update was saved before yours.', { exact: false }),
  ).toBeVisible();
  await expect(page.locator('.source-rights-panel')).not.toContainText('409');

  await page.getByRole('button', { name: 'Refresh rights' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Stay here' })
    .click();
  await expect(
    page.getByLabel('Firm mandate reference (engagement letter or mandate ID)'),
  ).toHaveValue('ENGAGEMENT-CONFLICT');
  await page.getByRole('button', { name: 'Refresh rights' }).click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /Discard/i })
    .click();
  await expect(page.getByText('Recorded · version 3').first()).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Record update (version 4)' }),
  ).toBeVisible();

  // Trigger 403 permission denial and confirm session stays connected.
  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill('ENGAGEMENT-FORBIDDEN');
  await page.getByRole('button', { name: 'Record update (version 4)' }).click();
  await expect(
    page.getByText(
      'Your account does not have permission to change processing rights on this matter. Your workspace session remains active.',
    ),
  ).toBeVisible();
  await expect(page.locator('.source-rights-panel')).not.toContainText(
    'rights:manage',
  );
  await expect(
    page.getByRole('button', { name: 'End session', exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Sign in', exact: true }),
  ).toHaveCount(0);
});

test('renders FR and NL locales cleanly with plain legal wording, non-QES notice, and WCAG 2.2 AA compliance', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;

  await page.route(
    `**/v2/matters/${caseId}/sources/${docId}/versions/${verId}/rights`,
    async (route) => {
      await route.fulfill({
        json: rightsView(
          docId,
          verId,
          presentProjection({ policy_version: 1, export: true }),
          missingProjection(),
        ),
      });
    },
  );

  await connect(page, `/workspace/matters/${caseId}/sources?lang=fr`);
  await page
    .getByRole('button', { name: 'Droits de traitement: draft.docx' })
    .click();
  await expect(
    page.getByText('Droits de traitement de la pièce', { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText('En vigueur actuellement (droits effectifs)'),
  ).toBeVisible();
  await expect(
    page.getByRole('heading', {
      name: 'Décision enregistrée sur cette version',
      exact: true,
    }),
  ).toBeVisible();
  await page.locator('.source-rights-meta details > summary').click();
  await expect(
    page.getByText('Enregistré par 55555555-5555-4555-8555-555555555555', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByText(
      'aucune décision n’est enregistrée sur une version antérieure',
      {
        exact: false,
      },
    ),
  ).toBeVisible();
  await expect(
    page.getByText(
      'Politique du cabinet pour les pièces téléversées par le client et marquées confidentielles.',
    ),
  ).toBeVisible();
  await expect(
    page.getByText(
      'Cet enregistrement consigne le mandat du cabinet ; il ne constitue pas une signature électronique qualifiée.',
    ),
  ).toBeVisible();
  await expect(
    page.getByText('Référence du mandat du cabinet').first(),
  ).toBeVisible();
  const frText = await page.locator('.source-rights-panel').innerText();
  for (const jargon of [
    'ADR 0036',
    'CLIENT_UPLOAD',
    'CLIENT_CONFIDENTIAL',
    'd’autorisation du cabinet',
    "d'autorisation du cabinet",
  ]) {
    expect(frText).not.toContain(jargon);
  }

  await page.getByRole('button', { name: 'NL', exact: true }).click();
  await expect(
    page.getByText('Verwerkingsrechten van het bronstuk', { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByText('Momenteel van kracht (effectieve rechten)'),
  ).toBeVisible();
  await expect(
    page.getByRole('heading', {
      name: 'Geregistreerde beslissing op deze versie',
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByText(
      'Kantoorbeleid voor stukken die de cliënt heeft geüpload en als vertrouwelijk heeft aangeduid.',
    ),
  ).toBeVisible();
  await expect(
    page.getByText('Mandaatreferentie van het kantoor').first(),
  ).toBeVisible();
  await expect(
    page.getByText('Geregistreerd door 55555555-5555-4555-8555-555555555555', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByText('geen gekwalificeerde elektronische handtekening', {
      exact: false,
    }),
  ).toBeVisible();
  const nlText = await page.locator('.source-rights-panel').innerText();
  for (const jargon of [
    'ADR 0036',
    'CLIENT_UPLOAD',
    'CLIENT_CONFIDENTIAL',
    'Kantoorreferentie machtiging',
  ]) {
    expect(nlText).not.toContain(jargon);
  }

  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test('labels auto-inherited trigger rows, distinguishes parent mismatch, and reports superseded receipts', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;
  let current = rightsView(
    docId,
    verId,
    presentProjection({ policy_version: 1, export: true }),
    missingProjection(),
    [],
    {
      blockReason: 'parent_classification_mismatch',
      inheritedFromVersionId: parentVersionId,
    },
  );

  await page.route(
    `**/v2/matters/${caseId}/sources/${docId}/versions/${verId}/rights`,
    async (route) => {
      if (route.request().method() === 'GET') {
        await route.fulfill({ json: current });
        return;
      }
      const body = route.request().postDataJSON() as Record<string, unknown>;
      current = rightsView(
        docId,
        verId,
        presentProjection({ policy_version: 3, export: false }),
        presentProjection({ policy_version: 3, export: false }),
      );
      await route.fulfill({
        json: {
          schema: 'caseproof-source-rights-receipt-v1',
          case_id: caseId,
          document_id: docId,
          version_id: verId,
          request_id: body.request_id,
          policy_version: 2,
          replay: false,
          current,
        },
      });
    },
  );

  await connect(page, `/workspace/matters/${caseId}/sources?lang=en`);
  await page
    .getByRole('button', { name: 'Processing rights: draft.docx' })
    .click();
  await expect(
    page.getByText(
      'Automatically copied from an earlier version when this revision was created.',
      { exact: false },
    ),
  ).toBeVisible();
  await expect(
    page.getByText('different origin or confidentiality classification', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(page.getByText('Recorded by ', { exact: false })).toHaveCount(0);

  await page
    .getByLabel('Firm mandate reference (engagement letter or mandate ID)')
    .fill('ENGAGEMENT-SUPERSEDED');
  await page.getByRole('button', { name: 'Record update (version 2)' }).click();
  await expect(
    page.getByText(
      'Your update was saved as version 2, but a newer version is already active now: version 3.',
    ),
  ).toBeVisible();
});
