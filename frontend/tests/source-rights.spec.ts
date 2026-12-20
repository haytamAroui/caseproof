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
    sources,
    entries: [
      { label: 'stuk', number: '1', source_version_id: null, pages: [] },
    ],
    confirmation_id: null,
    inventory_complete: false,
    readback_complete: true,
  };
}

function missingRightsView(documentId: string, versionId: string) {
  return {
    schema: 'caseproof-source-rights-v1',
    case_id: caseId,
    document_id: documentId,
    version_id: versionId,
    policy_status: 'missing',
    policy_version: 0,
    origin: null,
    classification: null,
    authorization_reference_present: false,
    process: false,
    indexForSearch: false,
    useAcrossMatters: false,
    export: false,
    effective_parent_policy_versions: [],
  };
}

function presentRightsView(
  documentId: string,
  versionId: string,
  overrides: {
    policy_version?: number;
    authorization_reference_present?: boolean;
    process?: boolean;
    export?: boolean;
    indexForSearch?: boolean;
    useAcrossMatters?: boolean;
    effective_parent_policy_versions?: {
      version_id: string;
      policy_version: number;
    }[];
  } = {},
) {
  return {
    schema: 'caseproof-source-rights-v1',
    case_id: caseId,
    document_id: documentId,
    version_id: versionId,
    policy_status: 'present',
    policy_version: overrides.policy_version ?? 1,
    origin: 'CLIENT_UPLOAD',
    classification: 'CLIENT_CONFIDENTIAL',
    authorization_reference_present:
      overrides.authorization_reference_present ?? true,
    process: overrides.process ?? true,
    indexForSearch: overrides.indexForSearch ?? false,
    useAcrossMatters: overrides.useAcrossMatters ?? false,
    export: overrides.export ?? true,
    effective_parent_policy_versions:
      overrides.effective_parent_policy_versions ?? [],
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

test('records v1 rights without echoing firm reference, handles lost-ack idempotent retry to v2, and passes WCAG 2.2 AA', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;
  let current:
    | ReturnType<typeof missingRightsView>
    | ReturnType<typeof presentRightsView> = missingRightsView(docId, verId);
  let getCalls = 0;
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
        current = presentRightsView(docId, verId, {
          policy_version: 1,
          authorization_reference_present: Boolean(
            body.authorization_reference,
          ),
          process: Boolean(body.process),
          export: Boolean(body.export),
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
            policy_version: 1,
            replay: false,
            current,
          },
        });
        return;
      }

      if (postLog.length === 2) {
        await route.abort('failed');
        return;
      }

      current = presentRightsView(docId, verId, {
        policy_version: 2,
        authorization_reference_present: Boolean(body.authorization_reference),
        process: Boolean(body.process),
        export: Boolean(body.export),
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
    page.getByText('Not recorded (blocked by default)'),
  ).toBeVisible();
  expect(getCalls).toBe(1);

  await page.getByLabel('Process (verify, extract text & OCR)').check();
  await page
    .getByRole('button', { name: 'Record processing rights (v1)' })
    .click();
  await expect(
    page.getByText(
      'Enter a non-empty firm authorization reference before enabling processing.',
    ),
  ).toBeVisible();
  expect(postLog).toHaveLength(0);

  const privateRefV1 = 'ENGAGEMENT-2026-PRIVATE-991';
  await page
    .getByLabel(
      'Firm authorization reference (engagement letter or mandate ID)',
    )
    .fill(privateRefV1);
  await page.getByLabel('Export within this matter').check();
  await page
    .getByRole('button', { name: 'Record processing rights (v1)' })
    .click();

  await expect(
    page.getByText(
      'Processing rights saved and freshly read back as version v1.',
    ),
  ).toBeVisible();
  await expect(page.getByText('Recorded · v1')).toBeVisible();
  await expect(
    page.getByText('Recorded server-side (never displayed)'),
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
    page.getByLabel(
      'Firm authorization reference (engagement letter or mandate ID)',
    ),
  ).toHaveValue('');

  const privateRefV2 = 'ENGAGEMENT-2026-PRIVATE-992';
  await page
    .getByLabel(
      'Firm authorization reference (engagement letter or mandate ID)',
    )
    .fill(privateRefV2);
  await page.getByLabel('Index for matter search').check();
  await page.getByRole('button', { name: 'Record policy update (v2)' }).click();

  await expect(
    page.getByText('The server outcome is unknown.', { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Retry unchanged submission' }),
  ).toBeVisible();
  expect(postLog).toHaveLength(2);

  await page
    .getByRole('button', { name: 'Retry unchanged submission' })
    .click();
  await expect(
    page.getByText('Idempotent submission confirmed for version v2.'),
  ).toBeVisible();
  await expect(page.getByText('Recorded · v2')).toBeVisible();
  expect(postLog).toHaveLength(3);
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

test('shows inherited parent policy versions, handles 409 conflict refresh, and keeps session active on 403', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;
  let version = 1;
  let postAttempt = 0;

  await page.route(
    `**/v2/matters/${caseId}/sources/${docId}/versions/${verId}/rights`,
    async (route) => {
      if (route.request().method() === 'GET') {
        await route.fulfill({
          json: presentRightsView(docId, verId, {
            policy_version: version,
            effective_parent_policy_versions: [
              { version_id: parentVersionId, policy_version: 1 },
            ],
          }),
        });
        return;
      }
      postAttempt++;
      if (postAttempt === 1) {
        version = 2;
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
    page.getByText('Inherited parent policy versions'),
  ).toBeVisible();
  await expect(page.getByText(parentVersionId)).toBeVisible();

  await page
    .getByLabel(
      'Firm authorization reference (engagement letter or mandate ID)',
    )
    .fill('ENGAGEMENT-CONFLICT');
  await page.getByRole('button', { name: 'Record policy update (v2)' }).click();
  await expect(
    page.getByText('Policy version changed on the server (conflict 409).', {
      exact: false,
    }),
  ).toBeVisible();

  await page.getByRole('button', { name: 'Refresh rights' }).click();
  await expect(page.getByText('Recorded · v2')).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Record policy update (v3)' }),
  ).toBeVisible();

  await page
    .getByLabel(
      'Firm authorization reference (engagement letter or mandate ID)',
    )
    .fill('ENGAGEMENT-FORBIDDEN');
  await page.getByRole('button', { name: 'Record policy update (v3)' }).click();
  await expect(
    page.getByText(
      'Recording processing rights requires the reviewer rights:manage grant on this matter. Your workspace session remains active.',
    ),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'End session', exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole('button', { name: 'Sign in', exact: true }),
  ).toHaveCount(0);
});

test('renders FR and NL locales cleanly with non-QES honesty notice and WCAG 2.2 AA compliance', async ({
  page,
}) => {
  const docId = docIds[0]!;
  const verId = versionIds[0]!;

  await page.route(
    `**/v2/matters/${caseId}/sources/${docId}/versions/${verId}/rights`,
    async (route) => {
      await route.fulfill({ json: missingRightsView(docId, verId) });
    },
  );

  await connect(page, `/workspace/matters/${caseId}/sources?lang=fr`);
  await page
    .getByRole('button', { name: 'Droits de traitement: draft.docx' })
    .click();
  await expect(
    page.getByText('Droits de traitement de la pièce (ADR 0036)', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByText('ne constitue pas une signature électronique qualifiée', {
      exact: false,
    }),
  ).toBeVisible();
  await page.getByLabel('Traiter (vérifier, extraire le texte et OCR)').check();
  await page
    .getByRole('button', { name: 'Enregistrer les droits de traitement (v1)' })
    .click();
  await expect(
    page.getByText(
      'Saisissez une référence d’autorisation du cabinet non vide avant d’activer le traitement.',
    ),
  ).toBeVisible();

  await page.getByRole('button', { name: 'NL', exact: true }).click();
  await expect(
    page.getByText('Verwerkingsrechten van het bronstuk (ADR 0036)', {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByText('Niet geregistreerd (standaard geblokkeerd)'),
  ).toBeVisible();
  await expect(
    page.getByText('geen gekwalificeerde elektronische handtekening', {
      exact: false,
    }),
  ).toBeVisible();

  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});
