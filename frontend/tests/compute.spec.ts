import { test, expect, type Page } from '@playwright/test';

/** The path finder, with the API mocked. */

const TAYLOR = { id: 'taylor-id', name: 'Taylor Swift', image_url: null, popularity: 98 };
const DRAKE = { id: 'drake-id', name: 'Drake', image_url: null, popularity: 98 };
const ARTISTS = [TAYLOR, DRAKE];

const RESULT = {
  source: TAYLOR,
  target: DRAKE,
  steps: 2,
  path: [
    { from_artist: 'Taylor Swift', to_artist: 'Kendrick Lamar', track_id: 't1', track_name: 'Bad Blood' },
    { from_artist: 'Kendrick Lamar', to_artist: 'Drake', track_id: 't2', track_name: 'Poetic Justice' },
  ],
};

/** Answer /api/compute with `json`, after `delay` ms so the waiting state can be seen. */
async function mockCompute(page: Page, json: object, { status = 200, delay = 400 } = {}) {
  await page.route('**/api/compute', async (route) => {
    await new Promise((r) => setTimeout(r, delay));
    await route.fulfill({ status, json }).catch(() => {}); // the page may have cancelled
  });
}

async function pick(page: Page, label: string, name: string) {
  await page.getByLabel(label, { exact: true }).fill(name);
  await page.locator('.dropdown-item', { hasText: name }).first().click();
  await expect(page.getByLabel(label, { exact: true })).toHaveValue(name);
}

const find = (page: Page) => page.getByRole('button', { name: 'Find the route' });

test.beforeEach(async ({ page }) => {
  await page.route('**/api/strongest**', (route) => route.fulfill({ status: 404, json: {} }));
  await page.route('**/api/search**', (route) => {
    const q = (new URL(route.request().url()).searchParams.get('q') ?? '').toLowerCase();
    return route.fulfill({ json: ARTISTS.filter((a) => a.name.toLowerCase().includes(q)) });
  });
  await page.route('**/api/artist/*', (route) => {
    const artist = ARTISTS.find((a) => route.request().url().endsWith(a.id));
    return route.fulfill(artist ? { json: artist } : { status: 404, json: { error: 'Artist not found' } });
  });
  await page.route('**/api/routes**', (route) => route.fulfill({ status: 404, json: {} }));
  await page.goto('/');
});

test('starts with Drake filled in and nothing to submit yet', async ({ page }) => {
  await expect(page.getByRole('heading', { name: 'Drake Number' })).toBeVisible();
  await expect(page.getByLabel('To', { exact: true })).toHaveValue('Drake');
  await expect(find(page)).toBeDisabled();
});

test('finds a route and puts it in the address bar to share', async ({ page }) => {
  await mockCompute(page, RESULT);
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await expect(page.locator('.compute-progress')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Taylor Swift is 2 songs from Drake' })).toBeVisible();
  await expect(page.locator('.compute-progress')).toBeHidden();
  await expect(page.locator('.path-viewer')).toContainText('Bad Blood');
  await expect(page).toHaveURL(/src=taylor-id&tgt=drake-id$/);
});

test('a dropdown choice can be made with the keyboard', async ({ page }) => {
  const from = page.getByLabel('From', { exact: true });
  await from.fill('Taylor');
  await expect(page.locator('.dropdown-item')).toHaveCount(1);
  await from.press('ArrowDown');
  await from.press('Enter');
  await expect(from).toHaveValue('Taylor Swift');
  await expect(find(page)).toBeEnabled();
});

test('a typed name works without picking, and never searches for the old artist', async ({ page }) => {
  let asked: unknown;
  await page.route('**/api/compute', (route) => {
    asked = route.request().postDataJSON();
    return route.fulfill({ json: RESULT });
  });
  await page.getByLabel('From', { exact: true }).fill('taylor swfit');
  await page.getByLabel('To', { exact: true }).fill('SZA'); // was Drake
  await find(page).click();
  await expect(page.getByRole('heading', { name: 'Taylor Swift is 2 songs from Drake' })).toBeVisible();
  expect(asked).toEqual({ source: { name: 'taylor swfit' }, target: { name: 'SZA' } });
  await expect(page.getByLabel('From', { exact: true })).toHaveValue('Taylor Swift');
});

test('songs link to their credits', async ({ page }) => {
  const id = 'mb:0f42ab32-22cd-4dcf-927b-a8d9a183d68b';
  const song = { id: 's', step: 0, track_id: id, track_name: 'Song', from_id: 'a', to_id: 'b', artists: ['Taylor Swift', 'Drake'] };
  await mockCompute(page, { ...RESULT, steps: 1, path: [{ ...RESULT.path[0], track_id: id }],
    routes: { steps: 1, route_count: 1, source: TAYLOR, target: DRAKE, songs: [song], links: [], truncated: false } });
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await page.locator('.rt-song').click();
  await expect(page.getByRole('link', { name: 'See the credits on MusicBrainz' }))
    .toHaveAttribute('href', 'https://musicbrainz.org/recording/0f42ab32-22cd-4dcf-927b-a8d9a183d68b');
  await expect(page.getByRole('link', { name: 'report a wrong link' }))
    .toHaveAttribute('href', /issues\/new\?title=Not\+a\+real\+collaboration%3A\+Taylor\+Swift\+and\+Drake/);
  if (process.env.SHOT) await page.screenshot({ path: '/tmp/credits.png' });
});

test('an example runs with one tap', async ({ page }) => {
  let asked: unknown;
  await page.route('**/api/compute', (route) => {
    asked = route.request().postDataJSON();
    return route.fulfill({ json: RESULT });
  });
  if (process.env.SHOT) await page.screenshot({ path: '/tmp/home.png' });
  await page.getByRole('button', { name: 'The Beatles to Drake' }).click();
  await expect(page.getByRole('heading', { name: 'Taylor Swift is 2 songs from Drake' })).toBeVisible();
  expect(asked).toEqual({ source: { name: 'The Beatles' }, target: { name: 'Drake' } });
  await expect(page.locator('.examples')).toHaveCount(0);
});

test('the strongest route can take more songs', async ({ page }) => {
  await mockCompute(page, { ...RESULT, routes: { steps: 2, route_count: 1, source: TAYLOR, target: DRAKE, songs: [
    { id: 's', step: 0, track_id: 't1', track_name: 'Bad Blood', from_id: 'a', to_id: 'b', artists: ['Taylor Swift', 'Kendrick Lamar'] },
    { id: 'u', step: 1, track_id: 't2', track_name: 'Poetic Justice', from_id: 'b', to_id: 'c', artists: ['Kendrick Lamar', 'Drake'] },
  ], links: [{ from: 's', to: 'u', via: 'Kendrick Lamar' }], truncated: false } }, { delay: 0 });
  const step = (from_artist: string, to_artist: string, track_name: string, bond: string) => ({ from_artist, to_artist, track_name, track_id: '', bond });
  await page.route('**/api/strongest**', (route) => route.fulfill({ json: { steps: 3, path: [
    step('Taylor Swift', 'Ed Sheeran', 'Run', 'strong'), step('Ed Sheeran', 'Future', 'Bibia Be Ye Ye', 'once'), step('Future', 'Drake', 'Jumpman', 'strong')] } }));
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await page.getByRole('button', { name: 'Strongest' }).click();
  await expect(page.locator('.coverage')).toContainText('It takes 1 more song than the shortest.');
  await expect(page.locator('.path-viewer')).toContainText('Ed Sheeran');
  await expect(page.getByText('Regular partners')).toHaveCount(2);
  if (process.env.SHOT) await page.screenshot({ path: '/tmp/strongest.png', fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
  if (process.env.SHOT) await page.screenshot({ path: '/tmp/strongest-phone.png', fullPage: true });
  await page.getByRole('button', { name: 'All routes' }).click();
  await expect(page.locator('.route-tree')).toBeVisible();
});

test('a shared link runs by itself', async ({ page }) => {
  await mockCompute(page, RESULT);
  await page.goto('/?src=taylor-id&tgt=drake-id&mode=widen');
  await expect(page.getByRole('heading', { name: 'Taylor Swift is 2 songs from Drake' })).toBeVisible();
});

for (const [code, status, title] of [['SERVER_ERROR', 500, 'Server Error'], ['COMPUTE_BUSY', 429, 'Too many searches at once']] as const) {
  test(`${code} is explained and keeps both artists`, async ({ page }) => {
    await mockCompute(page, { code, message: 'Something went wrong' }, { status });
    await pick(page, 'From', 'Taylor Swift');
    await find(page).click();
    await expect(page.locator('.error-message')).toContainText(title);
    await expect(page.getByLabel('From', { exact: true })).toHaveValue('Taylor Swift');
    await expect(page.getByLabel('To', { exact: true })).toHaveValue('Drake');
    await expect(find(page)).toBeEnabled();
  });
}

test('an answer says whether it is settled', async ({ page }) => {
  await mockCompute(page, { ...RESULT, steps: 5, coverage: { checked: false, state: 'checking', missing: [] } }, { delay: 0 });
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await expect(page.getByRole('heading', { name: 'Taylor Swift is at most 5 songs from Drake' })).toBeVisible();
  await expect(page.locator('.coverage')).toContainText("Best so far. We're still reading MusicBrainz");
  if (process.env.SHOT) await page.screenshot({ path: '/tmp/coverage.png' });

  await page.unroute('**/api/compute');
  await mockCompute(page, { ...RESULT, coverage: { checked: true, state: 'checked', missing: [] } }, { delay: 0 });
  await find(page).click();
  await expect(page.getByRole('heading', { name: 'Taylor Swift is 2 songs from Drake' })).toBeVisible();
  await expect(page.locator('.coverage')).toContainText('Checked.');
});

test('a better answer replaces the first one by itself', async ({ page }) => {
  let asked = 0;
  await page.route('**/api/compute', (route) => {
    asked += 1;
    if (asked === 1) return route.fulfill({ status: 404, json: { code: 'NO_PATH', message: 'No route found yet', coverage: { checked: false, state: 'checking', missing: [] } } });
    if (asked === 2) return route.fulfill({ json: { ...RESULT, steps: 4, coverage: { checked: false, state: 'checking', missing: [] } } });
    return route.fulfill({ json: { ...RESULT, coverage: { checked: true, state: 'checked', missing: [] } } });
  });
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await expect(page.locator('.error-message')).toContainText('No route found yet');
  await expect(page.getByRole('heading', { name: 'Taylor Swift is at most 4 songs from Drake' })).toBeVisible({ timeout: 8000 });
  await expect(page.locator('.error-message')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Taylor Swift is 2 songs from Drake' })).toBeVisible({ timeout: 8000 });
  await page.waitForTimeout(5000);
  expect(asked).toBe(3); // settled, so it stops asking
});

test('one route shows both end names in full', async ({ page }) => {
  const source = { ...TAYLOR, name: 'Kendrick Lamar' };
  await mockCompute(page, { ...RESULT, source, path: RESULT.path.map((s, i) => (i ? s : { ...s, from_artist: source.name })) }, { delay: 0 });
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  const line = page.locator('.path-timeline');
  await expect(line).toBeVisible();
  const box = (await line.boundingBox())!;
  const name = (await line.locator('.card-label').first().boundingBox())!;
  expect(name.x).toBeGreaterThanOrEqual(box.x);
  if (process.env.SHOT) await page.locator('.answer').screenshot({ path: '/tmp/one-route.png' });
  if ((page.viewportSize()?.width ?? 0) >= 1000) {
    expect(await line.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
  }
});

test('a search can be cancelled', async ({ page }) => {
  await mockCompute(page, RESULT, { delay: 3000 });
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.locator('.compute-progress')).toBeHidden();
  await expect(find(page)).toBeEnabled();
  await expect(page.locator('.path-viewer, .error-message')).toHaveCount(0);
});

for (const width of [1280, 390]) test(`a wide route map can all be seen at ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  // Six songs on every step, the most the API sends unless more are needed to keep routes whole.
  const steps = 5;
  const songs = Array.from({ length: steps * 6 }, (_, n) => ({
    id: `s${n}`, step: Math.floor(n / 6), track_id: `t${n}`, track_name: `Biggest Since Michael Jack ${n}`,
    from_id: 'x', to_id: 'y', artists: ['Young Stoner Life', 'LITO THE PLUG'],
  }));
  const links = songs.filter((s) => s.step < steps - 1).map((s, n) => ({ from: s.id, to: `s${n + 6}`, via: 'x' }));
  await page.route('**/api/routes**', (route) => route.fulfill({
    json: { steps, route_count: 9, source: TAYLOR, target: DRAKE, songs, links, truncated: true },
  }));
  await mockCompute(page, { ...RESULT, steps }, { delay: 0 });
  await pick(page, 'From', 'Taylor Swift');
  await find(page).click();
  await expect(page.locator('.rt-song')).toHaveCount(30);

  const map = page.locator('.rt-scroll');
  const hint = page.getByText('scroll sideways');
  const spill = await map.evaluate((el) => el.scrollWidth - el.clientWidth);
  if (width >= 1000) {
    expect(spill).toBeLessThanOrEqual(1);
    await expect(hint).toHaveCount(0);
  } else {
    expect(spill).toBeGreaterThan(0);
    await expect(hint).toBeVisible();
  }
  // The first and last songs of a row can both be brought fully into view.
  await page.locator('.rt-song').first().scrollIntoViewIfNeeded();
  for (const [left, i] of [[0, 0], [99999, 5]] as const) {
    await map.evaluate((el, x) => { el.scrollLeft = x; }, left);
    await expect(page.locator('.rt-song').nth(i)).toBeInViewport({ ratio: 1 });
  }
  if (process.env.SHOT) {
    await map.evaluate((el) => { el.scrollLeft = (el.scrollWidth - el.clientWidth) / 2; });
    await page.locator('.route-tree').screenshot({ path: `/tmp/map-${width}.png` });
  }
});
