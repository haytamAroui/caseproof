import { createHash } from 'node:crypto';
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
  await page.getByRole('link', { name: 'Matter', exact: true }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Stay here' }).click();
  await expect(textarea).toHaveValue('Modified synthetic paragraph.');
});
