import { test, expect } from '@playwright/test';

/**
 * Known answers on the live site. If one of these is wrong, collaborations are
 * missing. Read-only: the API answers from data it already has.
 */

const API = process.env.SMOKE_API_URL || 'https://drake-number-production.up.railway.app';

const KNOWN = [
  { name: 'SZA', id: '7tYKF4w9nC0nq9CsPZTHyP', steps: 1 }, // "Slime You Out"
];

for (const { name, id, steps } of KNOWN) {
  test(`${name} is ${steps} step from Drake`, async ({ request }) => {
    const reply = await request.get(`${API}/api/drake-number/${id}`);
    expect(reply.status()).toBe(200);
    expect((await reply.json()).drake_number).toBe(steps);
  });
}

/** Searches worth showing someone. Each must be right, settled and quick. */
const DEMO = [
  { from: 'Jordan Ward', to: 'Jorjiana', atMost: 4 },
  { from: 'Jorjiana', to: 'Remi Wolf', atMost: 2 },
  { from: 'Kendrick Lamar', to: 'Drake', atMost: 1 },
  { from: 'raven lenae', to: 'Drake', atMost: 3 }, // misspelled on purpose
  { from: 'Miley Cyrus', to: 'Drake', atMost: 3 }, // filed under MILEY
  { from: 'Black Coffee', to: 'Drake', atMost: 2 },
  { from: 'Yo-Yo Ma', to: 'Drake', atMost: 6 },
];

test.describe('demo searches', () => {
  for (const { from, to, atMost } of DEMO) {
    test(`${from} to ${to}`, async ({ request }) => {
      const ask = () => request.post(`${API}/api/compute`, { data: { source: { name: from }, target: { name: to } } });
      await ask(); // connect first, so the time below is the search
      const started = Date.now();
      const reply = await ask();
      const took = Date.now() - started;
      const body = await reply.json();
      console.log(`${from} to ${to}: ${body.steps} in ${took} ms: ${(body.path ?? []).map((s: { track_name: string; to_artist: string }) => `${s.track_name} > ${s.to_artist}`).join(' > ')}`);
      expect(reply.status()).toBe(200);
      expect(body.steps).toBeLessThanOrEqual(atMost);
      expect(body.coverage.checked).toBe(true);
      expect(took).toBeLessThan(2000);
    });
  }

  test('the full collaboration data is loaded and recent', async ({ request }) => {
    const { graph } = await (await request.get(`${API}/api/drake-number/${KNOWN[0].id}`)).json();
    console.log(graph);
    expect(graph.complete).toBe(true);
    expect(Date.now() - Date.parse(graph.exported.slice(0, 10))).toBeLessThan(15 * 24 * 3600 * 1000);
  });
});

test('the shipped collaborations are loaded', async ({ request }) => {
  const reply = await request.get(`${API}/api/drake-number/${KNOWN[0].id}`);
  expect((await reply.json()).graph.artists).toBeGreaterThan(1000);
});
