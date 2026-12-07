import { defineConfig, devices } from '@playwright/test';
import { fileURLToPath } from 'node:url';

const port = Number(process.env.STUDIO_E2E_WEB_PORT);
if (!port || !process.env.STUDIO_E2E_API_PORT || !process.env.STUDIO_DATABASE_URL) {
  throw new Error('浏览器验收需要隔离环境，请从根目录运行 npm run verify:workspace');
}
const origin = `http://127.0.0.1:${port}`;
export default defineConfig({
  testDir: './e2e-workspace',
  workers: 1,
  retries: 0,
  timeout: 60000,
  expect: { timeout: 12000 },
  outputDir: './test-results/workspace',
  reporter: [['list']],
  use: { baseURL: origin, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['iPhone 13'], defaultBrowserType: 'chromium' } }
  ],
  webServer: {
    command: `node node_modules/vite/bin/vite.js --host 127.0.0.1 --strictPort --port ${port}`,
    cwd: fileURLToPath(new URL('./', import.meta.url)),
    url: origin,
    reuseExistingServer: false,
    env: { VITE_API_TARGET: `http://127.0.0.1:${Number(process.env.STUDIO_E2E_API_PORT)}` }
  }
});
