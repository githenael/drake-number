import { test, expect } from '@playwright/test';

/**
 * Read-only checks against the live site, run after each production deploy.
 * They never save anything.
 *
 *   SMOKE_BASE_URL=https://drake-number.vercel.app \
 *   SMOKE_API_URL=https://drake-number-production.up.railway.app \
 *   npx playwright test --project=smoke
 */

const API = process.env.SMOKE_API_URL || 'https://drake-number-production.up.railway.app';

test('API is up', async ({ request }) => {
  test.setTimeout(330_000);
  // Railway can finish after Vercel, so give it a few minutes.
  await expect
    .poll(async () => (await request.get(`${API}/api/health`)).status(), { timeout: 300_000, intervals: [5_000] })
    .toBe(200);
});

test('game routes exist on the API', async ({ request }) => {
  test.setTimeout(330_000);
  await expect
    .poll(async () => (await request.get(`${API}/api/game/suggest?q=dr`)).status(), {
      timeout: 300_000,
      intervals: [10_000],
      message: '/api/game/suggest should not 404 (were the game routes deployed?)',
    })
    .toBe(200);
  expect(Array.isArray(await (await request.get(`${API}/api/game/suggest?q=dr`)).json())).toBe(true);
});

test('Path finder page loads', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Drake Number/ })).toBeVisible();
});

test("today's puzzle starts (or explains why not) and Show answer works", async ({ page }) => {
  const response = await page.goto('/game');
  test.skip(response?.status() === 404, 'the game is switched off');
  await page.getByRole('button', { name: 'Start' }).click();
  const goal = page.locator('.goal');
  const alert = page.locator('p.error');
  await expect(goal.or(alert)).toBeVisible({ timeout: 20_000 });
  if (await alert.isVisible()) {
    const text = await alert.innerText();
    // A thin cache is fine to report; a broken backend is not.
    expect(text, 'backend error').not.toMatch(/Not Found|Failed to fetch|Internal server error/i);
    test.info().annotations.push({ type: 'note', description: `No puzzle yet: ${text}` });
    return;
  }
  await page.getByRole('button', { name: 'Show answer' }).click();
  await expect(page.getByRole('heading', { name: /Best possible route/ })).toBeVisible();
});

test('the game accepts real songs, not only famous ones', async ({ request }) => {
  test.setTimeout(330_000);
  const post = async (path: string, data: object) => (await request.post(`${API}/api/game/${path}`, { data })).json();
  await expect(async () => { // Railway can finish after Vercel
    const { run_id, puzzle } = await post('start', { mode: 'custom', source_name: 'Jordan Ward', target_name: 'Jorjiana' });
    expect(puzzle.par).toBeLessThanOrEqual(4);
    const { hops } = await post('guess', { run_id, guess: 'Ravyn Lenae' });
    expect(hops[0].artist_name).toBe('Ravyn Lenae');
  }).toPass({ timeout: 300_000, intervals: [10_000] });
});

const DRAKE_ID = '3TVXtAsR1Inumwj472S9r4';

async function savedArtists(request: import('@playwright/test').APIRequestContext) {
  const r = await request.get(`${API}/api/drake-number/${DRAKE_ID}`);
  expect(r.status()).toBe(200);
  const body = await r.json();
  return body.saved_artists as number; // not graph.artists, which includes the shipped data
}

test.describe('saved songs (Railway volume)', () => {
  test.describe.configure({ mode: 'serial' });

  // SMOKE_WARM=1: run a few real Path finder searches first, so there is something to save.
  test('warm up: a few Path finder searches save artists', async ({ request }) => {
    test.skip(process.env.SMOKE_WARM !== '1', 'only when warming up (SMOKE_WARM=1)');
    test.setTimeout(600_000);
    const pairs = [['Wizkid', 'Drake'], ['Burna Boy', 'Travis Scott'], ['Kendrick Lamar', 'Drake']];
    for (const [from, to] of pairs) {
      const r = await request.post(`${API}/api/compute`, {
        data: { source: { name: from }, target: { name: to } },
        timeout: 180_000,
      });
      const body = await r.json().catch(() => ({}));
      console.log(`search ${from} -> ${to}: HTTP ${r.status()}, steps=${body.steps ?? '-'} ${body.message ?? ''}`);
      expect([200, 404, 429], `search ${from} -> ${to}`).toContain(r.status());
    }
  });

  test('saved artists are there (they survive deploys once the volume works)', async ({ request }) => {
    const n = await savedArtists(request);
    console.log(`SAVED_ARTISTS=${n}`);
    test.info().annotations.push({ type: 'saved artists', description: String(n) });
    if (process.env.SMOKE_EXPECT_SAVED === '1') expect(n, 'saved artists were wiped').toBeGreaterThan(0);
  });
});
