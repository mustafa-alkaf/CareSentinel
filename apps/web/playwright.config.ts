import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir: './tests/e2e',
  use: { baseURL: 'http://127.0.0.1:5173' },
  // One worker: every test shares the single demo clinic database, so they must not overlap
  // (two tests acting on the same visit at once was flaky, and starved the dev server).
  workers: 1,
  webServer: { command: 'npm run dev', url: 'http://127.0.0.1:5173', reuseExistingServer: true },
});
