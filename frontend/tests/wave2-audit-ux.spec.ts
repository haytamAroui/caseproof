import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const matter = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);

const report = {
  schema: 'caseproof-dossier-v1',
  case_id: matter,
  brief_id: brief,
  snapshot_hash: snapshot,
  coverage: {
    references_detected: 2,
    references_not_assessed: 1,
    fully_checked: false,
  },
  findings: [
    {
      reference_id: 'ref-status-cue',
      literal: 'Pièce 3 — Avenant signé le 14 mars 2026',
      identity: 'resolved',
      page_mapping: 'mapped',
      fidelity: 'exact_match',
      support: 'not_assessed',
      quoted_text: "L'avenant a été signé le 14 mars 2026",
      source_text_context:
        "Projet d'avenant envoyé pour signature le 14 mars 2026 — non paraphé.",
      source_text_context_partial: false,
    },
    {
      reference_id: 'ref-unconfirmed',
      literal: 'Pièce 1 — Contrat de bail commercial',
      identity: 'not_assessed',
      reason: 'INVENTORY_UNCONFIRMED',
      page_mapping: 'unmapped',
      fidelity: 'not_assessed',
      support: 'not_assessed',
    },
  ],
};

test('FE-01/02/03: lexical appraisal card, inline unconfirmed inventory drawer, omission shortcut, and axe', async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-wave2-ux' };
  });
  await page.route('**/v2/**', (route) => route.fulfill({ json: report }));
  await page.goto(
    `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&finding=ref-status-cue`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();

  // FE-01: targeted lexical appraisal card inside ReportScreen
  await expect(page.getByText('Lexical appraisal flag')).toBeVisible();
  await expect(
    page.getByText('Flagged for lawyer appraisal — not semantically verified.'),
  ).toBeVisible();

  // FE-02: inline progressive unconfirmed inventory drawer
  await page.getByRole('button', { name: 'Inspect mappings inline' }).click();
  await expect(
    page.getByRole('heading', {
      name: 'Unconfirmed exhibit mappings (progressive preview)',
    }),
  ).toBeVisible();
  await expect(
    page.getByText('Pièce 1 — Contrat de bail commercial').first(),
  ).toBeVisible();

  // FE-03: Conditions & legal link + omission quick-report drawer
  await expect(
    page.getByRole('link', { name: 'Conditions & legal articles' }),
  ).toHaveAttribute(
    'href',
    `/workspace/matters/${matter}/briefs/${brief}/legal?snapshot=${snapshot}`,
  );
  await page.getByRole('button', { name: 'Report missed passage' }).click();
  await expect(
    page.getByRole('heading', {
      name: 'Log an omission note (quick shortcut)',
    }),
  ).toBeVisible();

  const axe = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(axe.violations).toEqual([]);
});

test('FE-07: rapid double-click on Sign in sends only one session POST', async ({
  page,
}) => {
  let logins = 0;
  await page.route('**/v2/workspace/session', async (route) => {
    logins += 1;
    await new Promise((resolve) => setTimeout(resolve, 250));
    await route.fulfill({
      json: {
        access_token: 'synthetic-signed-token',
        expires_at: Math.floor(Date.now() / 1000) + 3600,
      },
    });
  });
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.goto('/workspace/');
  await page.getByLabel('Email address').fill('synthetic@example.com');
  await page.getByLabel('Password', { exact: true }).fill('synthetic-password');
  const submit = page.getByRole('button', { name: 'Sign in', exact: true });
  await submit.dblclick();
  await expect(page.getByText('Permitted matters').first()).toBeVisible();
  expect(logins).toBe(1);
});

test('ESG: ReportScreen renders advisory invoice and preliminary-expert banners without altering status', async ({
  page,
}) => {
  const esgReport = {
    schema: 'caseproof-dossier-v1',
    case_id: matter,
    brief_id: brief,
    snapshot_hash: snapshot,
    coverage: {
      references_detected: 2,
      references_not_assessed: 2,
      fully_checked: false,
    },
    findings: [
      {
        reference_id: 'ref-invoice-fr',
        literal: 'Le client a payé 18.000 EUR le 12 avril 2024.',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'exact_match',
        support: 'not_assessed',
        quoted_text: 'Le client a payé 18.000 EUR le 12 avril 2024.',
        source_text_context:
          "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, mentionnant 'à payer sous 30 jours'.",
        source_text_context_partial: false,
      },
      {
        reference_id: 'ref-expert-nl',
        literal:
          'De gerechtsdeskundige besloot tot de uitsluitende aansprakelijkheid van de onderaannemer elektriciteit.',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'exact_match',
        support: 'not_assessed',
        quoted_text:
          'De gerechtsdeskundige besloot tot de uitsluitende aansprakelijkheid van de onderaannemer elektriciteit.',
        source_text_context:
          'Voorlopig deskundigenverslag van 19 mei 2024: de precieze oorzaak van de schade kan pas na bijkomende labotests worden vastgesteld.',
        source_text_context_partial: false,
      },
    ],
  };

  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-esg-ux' };
  });
  await page.route('**/v2/**', (route) => route.fulfill({ json: esgReport }));

  await page.goto(
    `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&finding=ref-invoice-fr`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByText('Invoice issued vs payment claimed · Appraisal required'),
  ).toBeVisible();
  await expect(
    page.getByText('Flagged for lawyer appraisal — not semantically verified.'),
  ).toBeVisible();

  await page.goto(
    `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&finding=ref-expert-nl`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByText(
      'Preliminary expert report vs definitive conclusion · Appraisal required',
    ),
  ).toBeVisible();
  await expect(
    page.getByText('Flagged for lawyer appraisal — not semantically verified.'),
  ).toBeVisible();

  const axe = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(axe.violations).toEqual([]);
});

test('CPR: ReportScreen suppresses confirmed multi-passage payment and flags contradictory evidence', async ({
  page,
}) => {
  const cprReport = {
    schema: 'caseproof-dossier-v1',
    case_id: matter,
    brief_id: brief,
    snapshot_hash: snapshot,
    coverage: {
      references_detected: 2,
      references_not_assessed: 2,
      fully_checked: false,
    },
    findings: [
      {
        reference_id: 'ref-confirmed-fr',
        literal: 'La SRL Valbois a payé la facture n° 2025-441 de 24.000 EUR.',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'exact_match',
        support: 'not_assessed',
        quoted_text:
          'La SRL Valbois a payé la facture n° 2025-441 de 24.000 EUR.',
        source_text_context: [
          'Facture n° 2025-441 émise le 10 février 2025 pour 24.000 EUR, à payer sous 30 jours.',
          'Extrait bancaire : virement reçu le 21 février 2025 en règlement de la facture n° 2025-441 pour 24.000 EUR.',
        ].join('\n'),
        source_text_context_partial: false,
      },
      {
        reference_id: 'ref-contradictory-nl',
        literal:
          'BV Houtland heeft factuur nr. 2025-441 van 24.000 EUR betaald.',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'exact_match',
        support: 'not_assessed',
        quoted_text:
          'BV Houtland heeft factuur nr. 2025-441 van 24.000 EUR betaald.',
        source_text_context: [
          'Factuur nr. 2025-441 uitgereikt op 10 februari 2025 voor 24.000 EUR, betaalbaar binnen 30 dagen.',
          'Overschrijving ontvangen op 21 februari 2025: factuur nr. 2025-441 van 24.000 EUR betaald.',
          'Bankbericht van 26 februari 2025: overschrijving teruggeboekt voor factuur nr. 2025-441 wegens onvoldoende dekking.',
        ].join('\n'),
        source_text_context_partial: false,
      },
    ],
  };

  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-cpr-ux' };
  });
  await page.route('**/v2/**', (route) => route.fulfill({ json: cprReport }));

  await page.goto(
    `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&finding=ref-confirmed-fr`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByText('Invoice issued vs payment claimed · Appraisal required'),
  ).toHaveCount(0);
  await expect(
    page.getByText(
      'Contradictory evidence across passages · Human review required',
    ),
  ).toHaveCount(0);

  await page.goto(
    `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&finding=ref-contradictory-nl`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByText(
      'Contradictory evidence across passages · Human review required',
    ),
  ).toBeVisible();

  const axe = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(axe.violations).toEqual([]);
});

test('server reconciliation governs FR and NL evidence warnings', async ({
  page,
}) => {
  const cases = [
    {
      ...report.findings[0],
      reference_id: 'fr-payment',
      literal: 'Le client a payé la facture.',
      quoted_text: 'Le client a payé la facture.',
      source_text_context: 'Facture émise le 12 avril 2025.',
      evidence_status: {
        rules: 'evidence-status-guard-v4',
        resolution: 'no_guard',
        kind: null,
      },
    },
    {
      ...report.findings[0],
      reference_id: 'nl-expert',
      literal: 'Stuk 2, PDF p. 1.',
      quoted_text: null,
      source_text_context: 'Voorlopig deskundigenverslag.',
      evidence_status: {
        rules: 'evidence-status-guard-v4',
        resolution: 'warning',
        kind: 'preliminary_expert_not_definitive',
        claim_cue: 'vastgestelde fout',
        passage_cue: 'Voorlopig deskundigenverslag',
      },
    },
  ];
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-server' };
  });
  await page.route('**/v2/**', (route) =>
    route.fulfill({ json: { ...report, findings: cases } }),
  );
  for (const row of cases) {
    await page.goto(
      `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&finding=${row.reference_id}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await expect(page.getByText(row.source_text_context).first()).toBeVisible();
    await expect(
      page.getByText('Invoice issued vs payment claimed · Appraisal required'),
    ).toHaveCount(0);
    if (row.reference_id === 'nl-expert') {
      await expect(page.getByText('vastgestelde fout')).toBeVisible();
    }
  }
});
