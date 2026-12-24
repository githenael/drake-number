import { test, expect } from '@playwright/test';

/**
 * Read-only checks against the live site, run after each production deploy.
 * They never trigger a live Spotify check or save anything.
 *
 *   SMOKE_BASE_URL=https://drake-number.vercel.app \
 *   SMOKE_API_URL=https://drake-number-production.up.railway.app \
 *   npx playwright test --project=smoke
 */

const API = process.env.SMOKE_API_URL || 'https://drake-number-production.up.railway.app';

test('API is up', async ({ request }) => {
  // Railway can finish after Vercel, so give it a few minutes.
  await expect
    .poll(async () => (await request.get(`${API}/api/health`)).status(), { timeout: 300_000, intervals: [5_000] })
    .toBe(200);
});

test('game routes exist on the API', async ({ request }) => {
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
