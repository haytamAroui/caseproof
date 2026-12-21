import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { expect, test } from '@playwright/test';

test('live dossier API freezes FR/NL warnings for the browser', async ({
  context,
  request,
}) => {
  const python =
    process.platform === 'win32'
      ? '.venv/Scripts/python.exe'
      : '.venv/bin/python';
  const server = spawn(python, ['-m', 'tests.test_server_evidence_status'], {
    cwd: '..',
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  const lines = createInterface({ input: server.stdout });
  try {
    const [port] = await once(lines, 'line');
    const matter = '11111111-1111-4111-8111-111111111111';
    const brief = '22222222-2222-4222-8222-222222222222';
    const path = `/v2/matters/${matter}/briefs/${brief}/dossier`;
    const origin = `http://127.0.0.1:${Number(port)}`;
    await context.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'signed' };
    });
    const cases = [
      ['CPR-INV-FR-01', 'confirmed_across_passages', ''],
      ['CPR-INV-FR-05', 'warning', 'Invoice issued vs payment claimed'],
      ['CPR-INV-NL-06', 'contradictory_evidence', 'Contradictory evidence'],
      ['CPR-NL-wrong_trade', 'warning', 'Preliminary expert report vs'],
    ] as const;
    for (const [id, resolution, title] of cases) {
      const url = `${origin}/${id}${path}`;
      const response = await request.get(url, {
        headers: { Authorization: 'Bearer signed' },
      });
      expect(response.ok()).toBeTruthy();
      const report = await response.json();
      const finding = report.findings[0];
      expect(finding.evidence_status.resolution).toBe(resolution);
      const frozen = await request.get(url, {
        headers: { Authorization: 'Bearer signed' },
        params: { snapshot_hash: report.snapshot_hash },
      });
      expect(frozen.ok(), id).toBeTruthy();
      expect(await frozen.json()).toEqual(report);
      const page = await context.newPage();
      await page.route('**/v2/**', (route) =>
        route.fulfill({ response: frozen }),
      );
      await page.goto(
        `/workspace/matters/${matter}/briefs/${brief}?snapshot=${report.snapshot_hash}&finding=${finding.reference_id}`,
      );
      await page.getByRole('button', { name: 'Connect session' }).click();
      const panel = page.getByRole('region', {
        name: 'Quotation and derived source text',
      });
      await expect(panel, id).toBeVisible();
      const banner = panel.locator('.report-failure-banner');
      if (title) await expect(banner).toContainText(title);
      else await expect(banner).toHaveCount(0);
      await page.close();
    }
  } finally {
    lines.close();
    server.kill();
  }
});
