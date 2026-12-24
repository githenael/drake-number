import { defineConfig, devices } from '@playwright/test';

/**
 * Three kinds of browser tests:
 *
 *  - chromium:        Path finder UI with mocked API responses (tests/compute.spec.ts)
 *  - game-desktop,
 *    game-mobile:     the game end to end, against the real FastAPI backend running
 *                     on mock artist data (tests/game.spec.ts). Nothing calls Spotify.
 *  - smoke:           read-only checks against the live site after a deploy
 *                     (tests/smoke.spec.ts). Only runs when SMOKE_BASE_URL is set.
 *
 * Run locally from frontend/:  npx playwright test
 * Live smoke test:             SMOKE_BASE_URL=https://drake-number.vercel.app npx playwright test --project=smoke
 */

const API_PORT = Number(process.env.E2E_API_PORT || 8000);
const WEB_PORT = Number(process.env.E2E_WEB_PORT || 3000);
const API_URL = `http://localhost:${API_PORT}`;
const SMOKE = !!process.env.SMOKE_BASE_URL;
const PYTHON = process.env.E2E_PYTHON || 'python';

// Optional: point at an already-installed Chromium (handy where `playwright install` can't download).
const launchOptions = process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {};

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    launchOptions,
  },
  projects: SMOKE
    ? [
        {
          name: 'smoke',
          testMatch: /smoke\.spec\.ts/,
          use: { ...devices['Pixel 7'], baseURL: process.env.SMOKE_BASE_URL, launchOptions },
        },
      ]
    : [
        {
          name: 'chromium',
          testMatch: /compute\.spec\.ts/,
          use: { ...devices['Desktop Chrome'], launchOptions },
        },
        {
          name: 'game-desktop',
          testMatch: /game\.spec\.ts/,
          use: { ...devices['Desktop Chrome'], launchOptions, permissions: ['clipboard-read', 'clipboard-write'] },
        },
        {
          name: 'game-mobile',
          testMatch: /game\.spec\.ts/,
          use: { ...devices['Pixel 7'], launchOptions },
        },
      ],
  webServer: SMOKE
    ? undefined
    : [
        {
          // FastAPI on mock data, with a fresh cache every run.
          command:
            `cd .. && rm -f /tmp/drake-e2e.sqlite && ${PYTHON} -m uvicorn drake_number.api:app --port ${API_PORT}`,
          url: `${API_URL}/api/health`,
          reuseExistingServer: !process.env.CI,
          timeout: 120_000,
          env: {
            PROVIDER: 'mock',
            MOCK_HIDDEN_LINKS: '1', // one song "Spotify" knows that the cache doesn't
            GAME_MIN_DEGREE: '1',
            GAME_TIME_LIMIT_SECONDS: '30',
            SQLITE_PATH: '/tmp/drake-e2e.sqlite',
            SPOTIFY_CLIENT_ID: 'test',
            SPOTIFY_CLIENT_SECRET: 'test',
          },
        },
        {
          // A production build: dev mode's double effects make timing tests flaky.
          command: `npm run build && npx next start -p ${WEB_PORT}`,
          url: `http://localhost:${WEB_PORT}`,
          reuseExistingServer: !process.env.CI,
          timeout: 300_000,
          env: { NEXT_PUBLIC_API_URL: API_URL, NEXT_PUBLIC_SHOW_GAME: '1' },
        },
      ],
});
