import { test, expect, Page } from '@playwright/test';

/**
 * The game, end to end: a real browser against the real API on mock data.
 *
 * Mock graph (tests/fixtures/mock_data.json):
 *   Taylor Swift — Kendrick Lamar — Drake — The Weeknd — Rihanna
 *   ("Bad Blood (Remix)", "Poetic Justice", "Crew Love", "Love Me")
 *
 * The server's time limit is 30s here (GAME_TIME_LIMIT_SECONDS in playwright.config.ts).
 */

/** Yesterday's puzzle in the sample data: Kendrick Lamar to The Weeknd, 2 steps. */
async function startYesterday(page: Page) {
  await page.goto('/game');
  await page.locator('.past button').first().click();
  await expect(page.locator('.goal')).toContainText('Kendrick Lamar');
}

/** Today's: Taylor Swift to The Weeknd, 3 steps. */
async function startToday(page: Page) {
  await page.goto('/game');
  await page.getByRole('button', { name: 'Start', exact: true }).click();
  await expect(page.locator('.goal')).toContainText('Taylor Swift');
}

async function guess(page: Page, name: string) {
  const box = page.getByPlaceholder(/Who has a song with/);
  await box.fill(name);
  await box.press('Enter');
}

async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, 'page scrolls sideways').toBeLessThanOrEqual(1);
}

test.describe('game', () => {
  test('Game tab is reachable from the home page', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('link', { name: 'Game' }).click();
    await expect(page).toHaveURL(/\/game$/);
    await expect(page.getByRole('heading', { name: "Today's puzzle" })).toBeVisible();
    await expectNoSidewaysScroll(page);
  });

  test('past puzzles: 30 days, each one playable, and none to come', async ({ page, request }) => {
    await page.goto('/game');
    await expect(page.locator('.past li')).toHaveCount(30);
    await expect(page.getByPlaceholder(/artist/)).toHaveCount(0); // no picking your own
    await expectNoSidewaysScroll(page);
    await page.locator('.past button').nth(20).click();
    await expect(page.locator('.goal')).toBeVisible();
    const api = `http://localhost:${process.env.E2E_API_PORT || 8000}/api/game`;
    const tomorrow = new Date(Date.now() + 2 * 86_400_000).toISOString().slice(0, 10);
    expect((await request.post(`${api}/start`, { data: { date: tomorrow } })).status()).toBe(400);
  });

  test('a finished puzzle shows its score in the list, also after a reload', async ({ page }) => {
    await startYesterday(page);
    await expect(page.getByText(/best route: 2 steps/)).toBeVisible();
    await guess(page, 'Drake');
    const row = page.locator('.past button').first();
    await expect(row).toContainText(/[\d,]+ points/);
    await page.reload();
    await expect(row).toContainText(/[\d,]+ points/);
    await expect(page.locator('.past button').nth(1)).toContainText(/steps/);
    await row.click(); // and it can be played again
    await expect(page.locator('.goal')).toContainText('The Weeknd');
  });

  test('one name finishes a 2-step route (last song fills in)', async ({ page }) => {
    await startYesterday(page);
    await guess(page, 'Drake');
    await expect(page.getByRole('heading', { name: /You made it!/ })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Your route (2 steps)' })).toBeVisible();
    await expect(page.locator('.chain').getByText('Crew Love').first()).toBeVisible();
    await expect(page.getByText(/more step\(s\) than the best route/)).toHaveCount(0);
    await expectNoSidewaysScroll(page);
  });

  test('results show the best routes as a tree of songs', async ({ page }) => {
    await startYesterday(page);
    await guess(page, 'Drake');
    const tree = page.locator('.route-tree');
    await expect(tree).toBeVisible();
    await expect(tree.getByText('1 route of 2 songs, the shortest we found.')).toBeVisible();
    await expect(tree.locator('.rt-song')).toHaveCount(2);
    await expect(tree.locator('.rt-song').first()).toContainText('Poetic Justice');
    await expect(tree.locator('.rt-song').first()).toContainText('Kendrick Lamar & Drake');
    await expect(tree.locator('.rt-lines path')).toHaveCount(3); // start → song → song → end
    await expectNoSidewaysScroll(page);
  });

  test('a wrong guess is rejected and the chain does not change', async ({ page }) => {
    await startToday(page);
    await guess(page, 'The Weeknd'); // no song together
    await expect(page.locator('p.error')).toContainText('No song found with Taylor Swift and The Weeknd');
    await expect(page.locator('.chain li')).toHaveCount(1); // just the start artist
  });

  test('undo removes the last step and Show answer reveals the best route', async ({ page }) => {
    await startToday(page);
    await guess(page, 'Kendrick Lamar');
    await expect(page.locator('.chain li')).toHaveCount(2);
    await page.getByRole('button', { name: 'Undo' }).click();
    await expect(page.locator('.chain li')).toHaveCount(1);
    await page.getByRole('button', { name: 'Show answer' }).click();
    await expect(page.getByRole('heading', { name: /Best possible route/ })).toBeVisible();
    await expect(page.getByRole('heading', { name: /You made it!/ })).toHaveCount(0);
  });

  test("today's puzzle is the same for two different players", async ({ browser }) => {
    const a = await (await browser.newContext()).newPage();
    const b = await (await browser.newContext()).newPage();
    for (const p of [a, b]) {
      await p.goto('/game');
      await p.getByRole('button', { name: 'Start', exact: true }).click();
      await expect(p.locator('.goal')).toBeVisible();
    }
    expect(await a.locator('.goal').innerText()).toBe(await b.locator('.goal').innerText());
  });

  test('score can be copied to share', async ({ page }, info) => {
    await startYesterday(page);
    await guess(page, 'Drake');
    await expect(page.locator('pre.share')).toContainText('Kendrick Lamar → The Weeknd');
    await expect(page.locator('pre.share')).toContainText('2 steps (best 2)');
    if (info.project.name === 'game-desktop') {
      await page.getByRole('button', { name: 'Copy my score' }).click();
      await expect(page.getByRole('button', { name: 'Copied!' })).toBeVisible();
      expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('2 steps (best 2)');
    }
  });

  test('the timer runs out and further guesses are refused', async ({ page }) => {
    test.setTimeout(90_000);
    await startToday(page);
    await expect(page.getByRole('heading', { name: 'Out of time' })).toBeVisible({ timeout: 45_000 });
    await expect(page.getByPlaceholder(/Who has a song with/)).toHaveCount(0);
  });
});
