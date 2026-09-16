import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const ownerUrl = process.env.OWNER_URL ?? 'http://localhost:8080';
const apiUrl = process.env.OWNER_API_URL ?? 'http://localhost:8000';
const executablePath = process.env.CHROME_PATH ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';

async function login(page, phone) {
  await page.goto(`${ownerUrl}/login`, { waitUntil: 'domcontentloaded' });
  await page.locator('input[type="tel"]').fill(phone);
  await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname === '/api/v1/auth/request-code'),
    page.locator('form button[type="submit"]').click(),
  ]);
  await page.locator('input[autocomplete="one-time-code"]').fill('000000');
  await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname === '/api/v1/users/me'),
    page.locator('form button[type="submit"]').click(),
  ]);
  await page.waitForURL(/\/owner/);
}

const browser = await chromium.launch({ executablePath, headless: true });
const failures = [];
try {
  for (const [role, phone] of [['owner', '+375292222222'], ['admin', '+375291111111']]) {
    const context = await browser.newContext();
    const page = await context.newPage();
    page.on('pageerror', (error) => failures.push(`${role}: ${error.message}`));
    page.on('response', (response) => {
      if (response.status() >= 500) failures.push(`${role}: HTTP ${response.status()} ${response.url()}`);
    });
    await login(page, phone);
    await page.goto(`${ownerUrl}/owner/equipment`, { waitUntil: 'networkidle' });
    await page.locator('h1').filter({ hasText: 'Оборудование' }).waitFor();
    assert.match(await page.locator('body').innerText(), /Heartbeat:/);
    assert.doesNotMatch(await page.locator('body').innerText(), /X-Gateway-Token|local-gateway-secret/);
    await context.close();
  }
  assert.deepEqual(failures, []);
  console.log(JSON.stringify({ result: 'PASS', flows: ['owner equipment', 'admin equipment'], http500: 0 }));
} finally {
  await browser.close();
}
