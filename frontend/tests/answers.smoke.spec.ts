import { test, expect } from '@playwright/test';

/**
 * Known answers on the live site. If one of these is wrong, collaborations are
 * missing. Read-only: the API answers from data it already has, with no Spotify calls.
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

test('the shipped collaborations are loaded', async ({ request }) => {
  const reply = await request.get(`${API}/api/drake-number/${KNOWN[0].id}`);
  expect((await reply.json()).graph.artists).toBeGreaterThan(1000);
});
