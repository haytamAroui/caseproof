import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import receipt from './fixtures/reviewed-partial-fr-nl.json' with { type: 'json' };
import { test, expect } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefId = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const releaseId = '33333333-3333-4333-8333-333333333333';
const digest = createHash('sha256').update('hello').digest('hex');

function makeRelease(sourceCount: number) {
  const sources = Array.from({ length: sourceCount }, (_, i) => ({
    role: i === 0 ? 'draft' : i === 1 ? 'inventory' : 'exhibit',
    version_id: `${String(i + 1).padStart(8, '0')}-2222-4222-8222-222222222222`,
    sha256: (i + 1).toString(16).padStart(64, '0'),
  }));
  const sourceLinks = sources.map((s) => ({
    ...s,
    original_path: `/v2/matters/${caseId}/briefs/${briefId}/dossier/history/${snapshot}/sources/${s.version_id}/original`,
  }));
  return {
    state: 'released',
    release_id: releaseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    manifest: {
      schema: 'caseproof-reviewed-release-v1',
      case_id: caseId,
      brief_id: briefId,
      snapshot_hash: snapshot,
      release_id: releaseId,
      bundle_signature: 'b'.repeat(64),
      review_count: 2,
      finding_count: 2,
      review_completeness: {
        policy_version: 'caseproof-release-completeness-v1',
        total_findings: 2,
        required_reviews: 2,
        reviewed_findings: 2,
        unreviewed_findings: 0,
        unreviewed_reference_ids: [],
        review_complete: true,
        can_release_complete: true,
        can_release_partial: false,
        text_coverage_complete: true,
        reference_recall_measured: false,
        reason_codes: ['REFERENCE_RECALL_UNMEASURED'],
        release_type: 'complete_review',
        partial_acknowledged: false,
      },
      coverage: {
        unprocessed_regions: 0,
        word_paragraph_scan: { paragraphs_encountered: 4, partial: false },
        text_coverage_complete: true,
        reference_recall_measured: false,
      },
      sources,
      source_links: sourceLinks,
      reference_links: [],
      limitations: ['Synthetic acceptance only.'],
      manifest_sha256: 'e'.repeat(64),
      server_receipt: 'f'.repeat(64),
      artifacts: {
        json: {
          sha256: digest,
          byte_length: 5,
          media_type: 'application/json',
        },
        markdown: {
          sha256: digest,
          byte_length: 5,
          media_type: 'text/markdown; charset=utf-8',
        },
        docx: {
          sha256: digest,
          byte_length: 5,
          media_type:
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        },
      },
    },
  };
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-phase4' };
  });
  await page.route('**/v2/workspace/matters', (r) =>
    r.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route('**/dossier/releases/preview?*', (r) =>
    r.fulfill({ status: 404, json: { detail: 'history_only' } }),
  );
});

test('ExportsScreen download button stays vertically pinned (<= 8px shift) between 2 and 52 sources on desktop and mobile', async ({
  page,
}) => {
  const measure = async (
    sourceCount: number,
    width: number,
    height: number,
  ) => {
    await page.setViewportSize({ width, height });
    await page.route('**/dossier/releases', (r) =>
      r.fulfill({
        json: {
          schema: 'caseproof-reviewed-release-list-v1',
          case_id: caseId,
          brief_id: briefId,
          releases: [makeRelease(sourceCount)],
        },
      }),
    );
    await page.goto(
      `/workspace/matters/${caseId}/exports?brief=${briefId}&snapshot=${snapshot}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await page.getByRole('button', { name: /Select release/ }).click();
    const downloadBtn = page.getByRole('button', {
      name: /Verify SHA-256 and download DOCX/,
    });
    await expect(downloadBtn).toBeVisible();
    await expect(
      page.locator('.export-manifest-disclosure > summary'),
    ).toContainText(`(${sourceCount})`);
    const box = await downloadBtn.boundingBox();
    expect(box).not.toBeNull();
    await expect(downloadBtn).toBeInViewport({ ratio: 1 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
    return box!.y;
  };

  const y2Desktop = await measure(2, 1440, 900);
  const y52Desktop = await measure(52, 1440, 900);
  expect(Math.abs(y52Desktop - y2Desktop)).toBeLessThanOrEqual(8);

  const y2Mobile = await measure(2, 390, 844);
  const y52Mobile = await measure(52, 390, 844);
  expect(Math.abs(y52Mobile - y2Mobile)).toBeLessThanOrEqual(8);
});

test('ExportsScreen manifest disclosure searches 52 preserved sources', async ({
  page,
}) => {
  await page.route('**/dossier/releases', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-reviewed-release-list-v1',
        case_id: caseId,
        brief_id: briefId,
        releases: [makeRelease(52)],
      },
    }),
  );
  await page.goto(
    `/workspace/matters/${caseId}/exports?brief=${briefId}&snapshot=${snapshot}`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await page.getByRole('button', { name: /Select release/ }).click();
  await page.locator('.export-manifest-disclosure > summary').click();
  await page
    .getByPlaceholder('Filter role, version or SHA-256…')
    .fill('00000050-2222');
  await expect(page.locator('.export-manifest-disclosure li')).toHaveCount(1);
});

/** Return an actual scoped report after recheck, not a deliberately denied GET.
 * A 404 on an authorized dossier read correctly ends the signed session. */
async function stubEmptyAuthorizedReport(
  page: import('@playwright/test').Page,
  targetBrief: string,
  targetSnapshot: string,
) {
  let queueCalls = 0;
  await page.route(
    `**/v2/matters/${caseId}/briefs/${targetBrief}/dossier?snapshot_hash=${targetSnapshot}`,
    (route) =>
      route.fulfill({
        json: {
          schema: 'caseproof-dossier-v1',
          case_id: caseId,
          brief_id: targetBrief,
          snapshot_hash: targetSnapshot,
          coverage: {
            detected: 0,
            checked: 0,
            unresolved: 0,
            text_coverage_complete: true,
            reference_recall_measured: false,
          },
          findings: [],
          human_decisions: [],
        },
      }),
  );
  // New revision has no AI grant; model dispatch is forbidden in this fixture.
  await page.route('**/deep-review/consent-policy', (route) =>
    route.fulfill({ status: 404, json: { detail: 'disabled' } }),
  );
  await page.route('**/deep-review/luna-queue', (route) => {
    queueCalls++;
    return route.fulfill({
      status: 503,
      json: { detail: 'synthetic test forbids AI dispatch' },
    });
  });
  return () => queueCalls;
}
test('ScopedDocxEditor guards unsaved edits and keeps zero horizontal overflow at 390px', async ({
  page,
}) => {
  const originalSha = 'b'.repeat(64);
  await page.route('**/dossier/editor/blocks?*', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-docx-editor-blocks-v1',
        brief_version_id: briefId,
        snapshot_hash: snapshot,
        original_sha256: originalSha,
        original_byte_length: 1024,
        total: 1,
        editable_count: 1,
        has_more: false,
        blocks: [
          {
            part: 'word/document.xml',
            paragraph_index: 0,
            kind: 'body',
            text: 'Synthetic paragraph for editing.',
            text_sha256: 'c'.repeat(64),
            editable: true,
          },
        ],
      },
    }),
  );
  await page.route('**/dossier/editor/revisions?*', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-docx-editor-revisions-v1',
        brief_version_id: briefId,
        snapshot_hash: snapshot,
        original_sha256: originalSha,
        revisions: [],
      },
    }),
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${briefId}/edit?snapshot=${snapshot}`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  const textarea = page.getByLabel('Source-bound paragraph');
  await expect(textarea).toBeVisible();
  await textarea.fill('Modified synthetic paragraph.');
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
  const returnLink = page.getByRole('link', {
    name: 'Return to evidence review',
    exact: true,
  });
  await expect(returnLink).toBeVisible();
  const editorUrl = page.url();
  await returnLink.click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Stay here' }).click();
  await expect(page).toHaveURL(editorUrl);
  await expect(textarea).toHaveValue('Modified synthetic paragraph.');
});

for (const language of ['FR', 'NL'] as const) {
  test(
    'real synthetic signed DOCX hash and partial scope remain visible on ' +
      language +
      ' mobile',
    async ({ page }) => {
      const docx = await readFile(
        new URL('./fixtures/reviewed-partial-fr-nl.docx', import.meta.url),
      );
      const manifest = receipt.manifest;
      expect(createHash('sha256').update(docx).digest('hex')).toBe(
        manifest.artifacts.docx.sha256,
      );
      await page.route('**/dossier/releases', (route) =>
        route.fulfill({ json: { releases: [receipt] } }),
      );
      await page.route(
        '**/dossier/releases/' + receipt.release_id + '/artifacts/docx',
        (route) =>
          route.fulfill({
            body: docx,
            headers: {
              'Content-Type': manifest.artifacts.docx.media_type,
              'X-CaseProof-Export-SHA256': manifest.artifacts.docx.sha256,
              'X-CaseProof-Export-Size': String(docx.byteLength),
              'X-CaseProof-Snapshot': receipt.snapshot_hash,
            },
          }),
      );
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(
        '/workspace/matters/' +
          manifest.case_id +
          '/exports?brief=' +
          receipt.brief_id +
          '&snapshot=' +
          receipt.snapshot_hash,
      );
      await page.getByRole('button', { name: 'Connect session' }).click();
      await page.getByRole('button', { name: language, exact: true }).click();
      await page
        .getByRole('button', {
          name:
            language === 'FR' ? /Sélectionner la version/ : /Selecteer versie/,
        })
        .click();
      const card = page.locator('.selected-release-card');
      const btn = card.getByRole('button', {
        name:
          language === 'FR'
            ? /Vérifier le SHA-256 et télécharger DOCX/
            : /SHA-256 verifiëren en downloaden DOCX/,
      });
      await expect(card).toContainText(
        language === 'FR' ? 'Revue partielle' : 'Gedeeltelijke beoordeling',
      );
      await expect(card.locator('.export-scope-warning')).toContainText(
        language === 'FR'
          ? 'Couverture Word incomplète'
          : 'Word-dekking onvolledig',
      );
      await expect(btn).toBeInViewport({ ratio: 1 });
      const [download] = await Promise.all([
        page.waitForEvent('download'),
        btn.click(),
      ]);
      const actual = await readFile(await download.path());
      expect(createHash('sha256').update(actual).digest('hex')).toBe(
        manifest.artifacts.docx.sha256,
      );
      expect(actual.equals(docx)).toBe(true);
      await card.locator('.export-integrity-disclosure > summary').click();
      await expect(card.locator('.export-hash-field input').nth(1)).toHaveValue(
        manifest.manifest_sha256,
      );
    },
  );
}

const nextBrief = '44444444-4444-4444-8444-444444444444';
const nextSnapshot = '9'.repeat(64);
const originalSha = 'b'.repeat(64);
const candidateSha = 'd'.repeat(64);
async function editorRoutes(page: import('@playwright/test').Page) {
  await page.route('**/dossier/editor/blocks?*', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-docx-editor-blocks-v1',
        brief_version_id: briefId,
        snapshot_hash: snapshot,
        original_sha256: originalSha,
        original_byte_length: 1024,
        total: 1,
        editable_count: 1,
        has_more: false,
        blocks: [
          {
            part: 'word/document.xml',
            paragraph_index: 0,
            kind: 'body',
            text: 'Synthetic paragraph.',
            text_sha256: 'c'.repeat(64),
            editable: true,
          },
        ],
      },
    }),
  );
  await page.route('**/dossier/editor/revisions?*', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-docx-editor-revisions-v1',
        brief_version_id: briefId,
        snapshot_hash: snapshot,
        original_sha256: originalSha,
        revisions: [],
      },
    }),
  );
  await page.route('**/dossier/editor/preview', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-docx-editor-preview-v1',
        brief_version_id: briefId,
        snapshot_hash: snapshot,
        original_sha256: originalSha,
        derivative_sha256: candidateSha,
        derivative_byte_length: 1024,
        operations_count: 1,
        committed: false,
        activated: false,
        requires_document_scoped_review_and_import: true,
        requires_recheck: true,
      },
    }),
  );
  await page.route('**/dossier/editor/review', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-document-editor-review-v1',
        review_request_id: r.request().postDataJSON().review_request_id,
        candidate_sha256: candidateSha,
        persisted: true,
        activated: false,
        requires_separate_commit: true,
        command_sha256: 'e'.repeat(64),
      },
    }),
  );
}
async function openEditor(page: import('@playwright/test').Page) {
  await editorRoutes(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(
    '/workspace/matters/' +
      caseId +
      '/briefs/' +
      briefId +
      '/edit?snapshot=' +
      snapshot,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByRole('heading', { name: 'Edit the preserved draft' }),
  ).toBeVisible();
}

for (const mode of ['commit', 'recover', 'native'] as const) {
  test(
    'activation (' +
      mode +
      ') locks stale editor and exposes exact mandatory recheck',
    async ({ page }) => {
      let commitId: string | null = null;
      let rechecks = 0;
      await page.route('**/dossier/editor/commit', (r) => {
        commitId = r.request().postDataJSON().request_id;
        return mode === 'recover'
          ? r.abort('failed')
          : r.fulfill({
              json: {
                schema: 'caseproof-document-editor-commit-v1',
                state: 'active',
                committed: true,
                requires_recheck: true,
                version_id: nextBrief,
              },
            });
      });
      await page.route('**/dossier/editor/status', (r) => {
        expect(r.request().postDataJSON().request_id).toBe(commitId);
        return r.fulfill({
          json: {
            schema: 'caseproof-document-editor-status-v1',
            state: 'active',
            version_id: nextBrief,
          },
        });
      });
      await page.route('**/briefs/' + nextBrief + '/dossier/recheck', (r) => {
        rechecks++;
        return r.fulfill({
          json: {
            case_id: caseId,
            brief_id: nextBrief,
            snapshot_hash: nextSnapshot,
          },
        });
      });
      const modelCalls = await stubEmptyAuthorizedReport(
        page,
        nextBrief,
        nextSnapshot,
      );

      await openEditor(page);
      if (mode === 'native') {
        await page.route('**/dossier/editor/native/preview', (r) => {
          const headers = r.request().headers();
          return r.fulfill({
            json: {
              schema: 'caseproof-native-docx-preview-v1',
              brief_version_id: briefId,
              snapshot_hash: snapshot,
              original_sha256: originalSha,
              candidate_sha256: headers['x-caseproof-candidate-sha256'],
              byte_length: Number(headers['x-caseproof-byte-length']),
              evidence_status: 'unverified',
              activated: false,
              command_sha256: 'f'.repeat(64),
              changed_package_parts: 1,
              removed_package_parts: 0,
            },
          });
        });
        await page.route('**/dossier/editor/native/review', (r) => {
          const body = r.request().postDataJSON();
          return r.fulfill({
            json: {
              schema: 'caseproof-native-docx-review-v1',
              review_request_id: body.review_request_id,
              candidate_sha256: body.candidate_sha256,
              command_sha256: 'f'.repeat(64),
              saved: true,
              activated: false,
            },
          });
        });
        await page.route('**/dossier/editor/native/commit', (r) =>
          r.fulfill({
            json: {
              schema: 'caseproof-native-docx-commit-v1',
              state: 'active',
              requires_recheck: true,
              version_id: nextBrief,
            },
          }),
        );
        await page.locator('#word-edited-docx').setInputFiles({
          name: 'reviewed.docx',
          mimeType:
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          buffer: await readFile(
            new URL('./fixtures/reviewed-partial-fr-nl.docx', import.meta.url),
          ),
        });
        await page
          .getByRole('button', { name: '3. Inspect imported Word document' })
          .click();
        await page
          .locator('#native-word-rationale')
          .fill('Review exact synthetic edit');
        await page
          .getByRole('button', { name: '4. Save whole-document review' })
          .click();
        await page
          .getByRole('button', { name: '5. Commit reviewed Word DOCX' })
          .click();
      } else {
        await page
          .getByLabel('Source-bound paragraph')
          .fill('Edited synthetic paragraph.');
        await page.getByRole('button', { name: 'Preview edits' }).click();
        await page
          .locator('#docx-approval-rationale')
          .fill('Reviewed exact edited words.');
        await page
          .getByRole('button', { name: 'Save document-wide human review' })
          .click();
        await page
          .getByRole('button', { name: 'Commit reviewed new draft' })
          .click();
        if (mode === 'recover')
          await page
            .getByRole('button', { name: 'Reconcile durable commit status' })
            .click();
      }
      await expect(
        page.getByRole('heading', { name: 'New draft activated' }),
      ).toBeVisible();
      await expect(page.getByText(nextBrief, { exact: true })).toBeVisible();
      await expect(page.getByLabel('Source-bound paragraph')).toHaveCount(0);
      await page
        .getByRole('button', { name: 'Recheck activated draft', exact: true })
        .click();
      await expect(page).toHaveURL(
        new RegExp(nextBrief + '\\?snapshot=' + nextSnapshot),
      );
      // Waiting for rendered provenance eliminates a race where the URL briefly
      // changed but a denied dossier read revoked the session moments later.
      await expect(page.locator('.report-overview-bar')).toBeVisible();
      await expect(
        page.locator('.report-overview-bar [title="' + nextSnapshot + '"]'),
      ).toBeVisible();
      await expect(
        page.locator('.report-overview-bar [title="' + nextBrief + '"]'),
      ).toBeVisible();
      await expect(
        page.getByRole('button', { name: 'End session' }),
      ).toBeVisible();
      await expect(
        page.getByRole('button', { name: 'Connect session' }),
      ).toHaveCount(0);
      await expect(page).toHaveURL(
        new RegExp(nextBrief + '\\?snapshot=' + nextSnapshot),
      );
      expect(modelCalls()).toBe(0);
      expect(rechecks).toBe(1);
    },
  );
}
