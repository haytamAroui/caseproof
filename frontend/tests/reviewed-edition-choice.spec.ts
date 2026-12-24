import { expect, test } from '@playwright/test';

const matter = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const ref = 'law-' + 'e'.repeat(64);
const parent = 'a'.repeat(64);
const child = 'b'.repeat(64);
const catalog = 'c'.repeat(64);

for (const lang of ['fr', 'nl'] as const) {
  for (const withDraft of [false, true]) {
    test(`${lang}: a human selects the offered edition, not the verdict${withDraft ? ' (unsaved review)' : ''}`, async ({
      page,
    }) => {
      await page.addInitScript(() => {
        window.caseproofSession = {
          getBearer: async () => 'synthetic-reviewer',
        };
      });
      let count = 0;
      await page.route('**/v2/**', async (route) => {
        const url = new URL(route.request().url());
        if (url.pathname.endsWith('/reviews'))
          return route.fulfill({
            json: {
              schema: 'caseproof-review-ledger-v1',
              case_id: matter,
              brief_id: brief,
              snapshot_hash: parent,
              decisions: [],
            },
          });
        if (url.pathname.endsWith('/legal-edition-choices')) {
          count++;
          const body = route.request().postDataJSON();
          expect(route.request().headers()['if-match']).toBe(
            'snapshot_id:' + parent,
          );
          expect(route.request().headers()['idempotency-key']).toBe(
            body.request_id,
          );
          expect(body).toMatchObject({
            reference_id: ref,
            catalog_sha256: catalog,
            edition_id: 'edition-a',
          });
          return route.fulfill({
            json: {
              ...body,
              actor_id: matter,
              parent_snapshot_hash: parent,
              snapshot_hash: child,
            },
          });
        }
        if (!url.pathname.endsWith('/dossier'))
          return route.fulfill({ status: 404, json: {} });
        const selected = url.searchParams.get('snapshot_hash') === child;
        const label =
          lang === 'fr' ? 'Article 8.5 du Code civil' : 'Artikel 8.5 BW';
        const row = {
          reference_id: ref,
          article: '8.5',
          citation: label,
          article_excerpt: null,
          article_excerpt_truncated: false,
          reason: selected
            ? 'quotation_absent_from_corpus_article_text'
            : 'edition_choice_required',
          draft_context: label,
          draft_context_truncated: false,
          corpus_version: selected ? 'v0' : null,
          source_uri: null,
          source_sha256: null,
          region: 'word/document.xml',
          start: 0,
          end: 10,
          quote: null,
          status: selected ? 'FAIL' : 'UNDETERMINED',
          edition_resolution: {
            schema_version: 1,
            state: selected ? 'pinned_text' : 'unresolved',
            reason: selected ? 'dated_text_pinned' : 'edition_choice_required',
            requested_date: '2024-06-02',
            date_basis: 'draft_stated_date',
            applicability: 'human_review_required',
            catalog_sha256: catalog,
            catalog_reviewed_as_of: '2025-01-10T00:00:00Z',
            act: 'be-civ',
            article: '8.5',
            language: lang,
            subdivision: 'book-8',
            candidate_ids: ['edition-a'],
            selected_edition_id: selected ? 'edition-a' : null,
            selected_version: selected ? 'v0' : null,
            source_evidence_sha256: selected ? 'd'.repeat(64) : null,
          },
        };
        return route.fulfill({
          json: {
            schema: 'caseproof-dossier-v1',
            case_id: matter,
            brief_id: brief,
            snapshot_hash: selected ? child : parent,
            coverage: { legal_findings_for_review: 1 },
            findings: [
              {
                reference_id: ref,
                finding_kind: 'legal',
                literal: label,
                identity: 'not_assessed',
                page_mapping: 'unmapped',
                fidelity: 'not_assessed',
                support: 'not_assessed',
                visual_assessment: { regions: [] },
              },
            ],
            legal_check: {
              status: 'checked_scope',
              corpus_pack_sha256: 'f'.repeat(64),
              skipped_regions: [],
              scanned_regions: ['word/document.xml'],
              omitted_rows: 0,
              claim_support: 'not_assessed',
              rows: [row],
            },
          },
        });
      });
      await page.goto(
        `/workspace/matters/${matter}/briefs/${brief}?snapshot=${parent}&lang=${lang}&view=legal`,
      );
      await page.getByRole('button', { name: 'Connect session' }).click();
      await page
        .locator('details > summary')
        .filter({ hasText: lang === 'fr' ? 'Article 8.5' : 'Artikel 8.5' })
        .first()
        .click();
      const choose = page.getByRole('button', {
        name:
          lang === 'fr'
            ? 'Utiliser cette édition et revérifier'
            : 'Deze editie gebruiken en opnieuw controleren',
      });
      await expect(choose).toBeVisible();
      expect(count).toBe(0);
      if (withDraft) {
        await page
          .getByRole('button', {
            name:
              lang === 'fr'
                ? 'Examiner ce constat juridique'
                : 'Deze juridische bevinding beoordelen',
          })
          .click();
        const rationale = page.locator('.review-panel textarea');
        await rationale.fill('Synthetic unsaved legal rationale');
        const dialog = page.locator('dialog[open]');
        await choose.click();
        await expect(dialog).toBeVisible();
        expect(count).toBe(0);
        await dialog
          .getByRole('button', {
            name: lang === 'fr' ? 'Rester ici' : 'Hier blijven',
          })
          .click();
        await expect(rationale).toHaveValue(
          'Synthetic unsaved legal rationale',
        );
        await expect(page).toHaveURL(new RegExp('snapshot=' + parent));
        expect(count).toBe(0);
        await choose.click();
        await expect(dialog).toBeVisible();
        await dialog
          .getByRole('button', {
            name:
              lang === 'fr' ? 'Quitter et abandonner' : 'Verlaten en wissen',
          })
          .click();
      } else {
        await choose.click();
      }
      await expect(page).toHaveURL(new RegExp('snapshot=' + child));
      await expect(page).toHaveURL(new RegExp('lang=' + lang));
      await expect(choose).toHaveCount(0);
      expect(count).toBe(1);
      await expect(page.locator('dialog[open]')).toHaveCount(0);
    });
  }
}
