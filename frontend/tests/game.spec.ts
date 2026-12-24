import { test, expect, Page } from '@playwright/test';

/**
 * The game, end to end: a real browser against the real API on mock data.
 *
 * Mock graph (tests/fixtures/mock_data.json):
 *   Taylor Swift — Kendrick Lamar — Drake — The Weeknd — Rihanna
 *   ("Bad Blood (Remix)", "Poetic Justice", "Crew Love", "Love Me")
 * plus one hidden song, Taylor Swift — Rihanna ("Hidden Song"), that only the
 * live check can find (MOCK_HIDDEN_LINKS=1).
 *
 * The server's time limit is 30s here (GAME_TIME_LIMIT_SECONDS in playwright.config.ts).
 */

const API = process.env.NEXT_PUBLIC_API_URL || `http://localhost:${process.env.E2E_API_PORT || 8000}`;

async function startCustom(page: Page, from: string, to: string) {
  await page.goto('/game');
  await page.getByRole('button', { name: 'Pick artists' }).click();
  await page.getByPlaceholder('Start artist').fill(from);
  await page.getByPlaceholder('End artist').fill(to);
  await page.getByPlaceholder('End artist').blur();
  await page.getByRole('button', { name: 'Start' }).click();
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
    await expect(page.getByRole('button', { name: "Today's puzzle" })).toBeVisible();
    await expectNoSidewaysScroll(page);
  });

  test('typed names start a game without picking from the dropdown', async ({ page }) => {
    await startCustom(page, 'kendrick', 'the weeknd');
    await expect(page.locator('.goal')).toContainText('Kendrick Lamar');
    await expect(page.locator('.goal')).toContainText('The Weeknd');
    await expect(page.getByText('best route: 2 steps')).toBeVisible();
    await expect(page.getByText(/You're at Kendrick Lamar/)).toBeVisible();
    await expectNoSidewaysScroll(page);
  });

  test('one name finishes a 2-step route (last song fills in)', async ({ page }) => {
    await startCustom(page, 'Kendrick Lamar', 'The Weeknd');
    await guess(page, 'Drake');
    await expect(page.getByRole('heading', { name: /You made it!/ })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Your route (2 steps)' })).toBeVisible();
    await expect(page.locator('.chain').getByText('Crew Love').first()).toBeVisible();
    await expect(page.getByText(/more step\(s\) than the best route/)).toHaveCount(0);
    await expectNoSidewaysScroll(page);
  });

  test('results show the best routes as a tree of songs', async ({ page }) => {
    await startCustom(page, 'Kendrick Lamar', 'The Weeknd');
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

  test('two artists who already share a song are rejected with the song', async ({ page }) => {
    await startCustom(page, 'Drake', 'Kendrick Lamar');
    await expect(page.locator('p.error')).toContainText('already have a song together');
    await expect(page.locator('p.error')).toContainText('Poetic Justice');
  });

  test('an artist the game does not have yet gets a clear message', async ({ page }) => {
    await startCustom(page, 'Drake', 'Kanye West');
    await expect(page.locator('p.error')).toContainText("isn't in the game yet");
  });

  test('a wrong guess is rejected and the chain does not change', async ({ page }) => {
    await startCustom(page, 'Taylor Swift', 'The Weeknd');
    await guess(page, 'The Weeknd'); // no song together, live check finds none either
    await expect(page.locator('p.error')).toContainText('No song found with Taylor Swift and The Weeknd');
    await expect(page.locator('.chain li')).toHaveCount(1); // just the start artist
  });

  test('undo removes the last step and Show answer reveals the best route', async ({ page }) => {
    await startCustom(page, 'Taylor Swift', 'The Weeknd');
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
      await p.getByRole('button', { name: 'Start' }).click();
      await expect(p.locator('.goal')).toBeVisible();
    }
    expect(await a.locator('.goal').innerText()).toBe(await b.locator('.goal').innerText());
  });

  test('score can be copied to share', async ({ page }, info) => {
    await startCustom(page, 'Kendrick Lamar', 'The Weeknd');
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
    await startCustom(page, 'Taylor Swift', 'The Weeknd');
    await expect(page.getByRole('heading', { name: 'Out of time' })).toBeVisible({ timeout: 45_000 });
    await expect(page.getByPlaceholder(/Who has a song with/)).toHaveCount(0);
  });
});

test.describe('live check for songs the game does not know', () => {
  // This test teaches the shared server a new song, so it runs once (desktop only).
  test.describe.configure({ mode: 'serial' });

  test('a real song unlocks, beats the best route, and updates everything', async ({ page, request }, info) => {
    test.skip(info.project.name !== 'game-desktop', 'changes shared server state; run once');

    await startCustom(page, 'Taylor Swift', 'Rihanna');
    await expect(page.getByText('best route: 4 steps')).toBeVisible();

    // Taylor and Rihanna's "Hidden Song" isn't in the cache: the game checks "Spotify".
    await guess(page, 'Rihanna');
    await expect(page.getByRole('heading', { name: /You made it!/ })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/You found a shorter route than we knew \(ours was 4 steps\)/)).toBeVisible();
    await expect(page.getByText('Shorter route than ours')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Best possible route (1 step)' })).toBeVisible();
    await expect(page.locator('pre.share')).toContainText('shorter route than we knew (was 4)');

    // The song is saved: a new game knows they already have a song together...
    await startCustom(page, 'Taylor Swift', 'Rihanna');
    await expect(page.locator('p.error')).toContainText('already have a song together: “Hidden Song”');

    // ...and so does the rest of the app.
    const dn = await (await request.get(`${API}/api/drake-number/artist-taylor?target=artist-rihanna`)).json();
    expect(dn.drake_number).toBe(1);
  });
});
