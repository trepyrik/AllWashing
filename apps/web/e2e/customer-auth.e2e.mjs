import assert from 'node:assert/strict';
import { randomInt } from 'node:crypto';

import { chromium } from 'playwright-core';

const customerUrl = process.env.CUSTOMER_URL ?? 'http://localhost:9191';
const apiBaseUrl = process.env.CUSTOMER_API_URL ?? 'http://127.0.0.1:8000';
const executablePath =
  process.env.CHROME_PATH ??
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';

const suffix = `${Date.now()}${randomInt(1000, 9999)}`;
const identity = {
  firstName: 'Browser',
  lastName: 'Acceptance',
  username: `browser_${suffix}`,
  phone: `+37529${randomInt(1000000, 9999999)}`,
  email: `browser.${suffix}@example.com`,
  password: `Browser-${suffix}-Safe!`,
  newPassword: `Updated-${suffix}-Safe!`,
};

const apiEvents = [];
const responseTasks = [];
const fatalConsole = [];
const pageErrors = [];
const requestFailures = [];

function redact(value, key = '') {
  if (/password|token|code|authorization/i.test(key)) return '<redacted>';
  if (Array.isArray(value)) return value.map((item) => redact(item));
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value).map(([childKey, childValue]) => [
        childKey,
        redact(childValue, childKey),
      ]),
    );
  }
  return value;
}

async function responseSummary(response) {
  const request = response.request();
  const url = new URL(response.url());
  let requestBody;
  try {
    requestBody = redact(request.postDataJSON());
  } catch {
    requestBody = request.postData() ? '<non-json>' : undefined;
  }

  let responseBody;
  try {
    const body = redact(await response.json());
    responseBody = Array.isArray(body)
      ? { type: 'array', length: body.length }
      : body && typeof body === 'object'
        ? { keys: Object.keys(body), detail: body.detail, status: body.status }
        : body;
  } catch {
    responseBody = response.status() === 204 ? '<empty>' : '<non-json>';
  }

  return {
    method: request.method(),
    url: `${url.origin}${url.pathname}`,
    status: response.status(),
    requestBody,
    responseBody,
  };
}

function waitForApi(page, method, path) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.request().method() === method && url.pathname === path;
  });
}

function waitForMapSource(page, source) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      response.request().method() === 'GET' &&
      url.pathname === '/api/v1/car-washes/map' &&
      url.searchParams.get('source') === source
    );
  });
}

function waitForDiagnostic(page) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      response.request().method() === 'GET' &&
      url.pathname.startsWith('/api/v1/dev/auth/challenges/')
    );
  });
}

function waitForApiPattern(target, method, pattern) {
  return target.waitForEvent('response', {
    predicate: (response) => {
      const url = new URL(response.url());
      return response.request().method() === method && pattern.test(url.pathname);
    },
  });
}

function assertSuccess(response, label) {
  assert.ok(
    response.status() >= 200 && response.status() < 300,
    `${label} returned HTTP ${response.status()}`,
  );
}

async function enableSemantics(page) {
  const placeholder = page.locator('flt-semantics-placeholder');
  if (await placeholder.count()) {
    await placeholder.evaluate((element) => element.click());
  }
  await page.locator('flt-semantics').first().waitFor({ state: 'attached' });
}

async function semanticText(page) {
  return page.locator('flt-semantics').evaluateAll((nodes) =>
    nodes
      .map((node) => `${node.getAttribute('aria-label') ?? ''}\n${node.textContent ?? ''}`)
      .join('\n'),
  );
}

async function waitForSemanticText(page, expected) {
  await page.waitForFunction(
    (text) =>
      [...document.querySelectorAll('flt-semantics')].some((node) =>
        `${node.getAttribute('aria-label') ?? ''}\n${node.textContent ?? ''}`.includes(text),
      ),
    expected,
  );
}

async function clickButton(page, name) {
  await page.getByRole('button', { name, exact: true }).last().click();
}

async function clickTab(page, name) {
  await page.getByRole('tab', { name, exact: true }).last().click();
}

async function clickSemanticText(page, text) {
  const tappables = page.locator('flt-semantics[flt-tappable]');
  const matches = await tappables.evaluateAll((nodes, expected) =>
    nodes.flatMap((node, index) => {
      const label = node.getAttribute('aria-label')?.trim() ?? '';
      const content = node.textContent?.trim() ?? '';
      const exact = label === expected || content === expected;
      const demoMarker =
        expected.startsWith('AllWashing Demo ') &&
        (label.includes(expected) || content.includes(expected));
      return exact || demoMarker
        ? [{ index, label, content, rect: node.getBoundingClientRect().toJSON() }]
        : [];
    }), text);
  const index = matches[matches.length - 1]?.index ?? -1;
  if (index === -1) {
    const semantic = page.locator('flt-semantics').filter({ hasText: text }).last();
    await semantic.click({ force: true });
    return;
  }
  await tappables.nth(index).click({ force: true });
}

async function enterInput(page, field, value, description) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    await field.click();
    await page.keyboard.press('Control+A');
    await page.keyboard.type(value, { delay: 5 });
    await page.keyboard.press('Tab');
    await page.waitForTimeout(100);
    if (await field.inputValue() === value) return;
  }
  throw new Error(`Flutter text field did not retain input: ${description}`);
}

async function enterText(page, label, value) {
  await enterInput(
    page,
    page.getByLabel(label, { exact: true }),
    value,
    label,
  );
}

async function acceptTerms(page) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const checkbox = page.getByRole('checkbox', {
      name: 'Я принимаю условия использования',
    });
    if (await checkbox.getAttribute('aria-checked') === 'true') return;
    await checkbox.click();
    await page.waitForTimeout(100);
    if (await checkbox.getAttribute('aria-checked') === 'true') return;
    await checkbox.focus();
    await page.keyboard.press('Space');
    await page.waitForTimeout(100);
  }
  throw new Error('Flutter terms checkbox did not retain its checked state');
}

async function developmentCode(page) {
  await waitForSemanticText(page, 'DEV code:');
  const match = (await semanticText(page)).match(/DEV code:\s*(\d{6})/);
  assert.ok(match, 'Development code was not rendered by the real UI');
  return match[1];
}

async function authStorageState(page) {
  return page.evaluate(() => {
    const keys = Object.keys(localStorage).filter((key) =>
      key.includes('allwashing.'),
    );
    return {
      keys,
      encrypted: keys.every((key) => {
        const value = localStorage.getItem(key) ?? '';
        return value.includes('.') && !value.startsWith('eyJ');
      }),
    };
  });
}

async function assertAuthenticated(page) {
  await page.getByRole('tab', { name: 'Профиль', exact: true }).waitFor();
  const text = await semanticText(page);
  assert.ok(text.includes('Карта'), 'Authenticated map navigation did not render');
  assert.ok(text.includes('Профиль'), 'Authenticated navigation did not render');
}

async function paymentCapableDemoWash() {
  const candidates = [
    ['AllWashing Demo University', '53.8932', '27.5478'],
    ['AllWashing Demo Business District', '53.8898', '27.5765'],
  ];
  for (const [name, lat, lon] of candidates) {
    const url = new URL('/api/v1/car-washes/nearby', apiBaseUrl);
    url.search = new URLSearchParams({ lat, lon, radius: '100' });
    const response = await fetch(url);
    assert.equal(response.status, 200, 'Demo wash discovery failed');
    const washes = await response.json();
    const wash = washes.find(
      (item) =>
        item.name === name &&
        item.required_plan === 'PLUS' &&
        item.available_stations_count > 0,
    );
    if (wash) return wash;
  }
  assert.fail('Available payment-capable PLUS seed was not discoverable');
}

async function openProfile(page) {
  await clickTab(page, 'Профиль');
  await waitForSemanticText(page, 'Профиль');
}

async function logout(page) {
  await openProfile(page);
  const responsePromise = waitForApi(page, 'POST', '/api/v1/auth/logout');
  await clickButton(page, 'Выйти');
  const response = await responsePromise;
  assertSuccess(response, 'logout');
  await waitForSemanticText(page, 'Войти в AllWashing');
  const storage = await authStorageState(page);
  assert.deepEqual(storage.keys, [], 'Logout left authentication tokens in Web storage');
}

async function passwordLogin(page, password, expectedStatus = 200) {
  await clickTab(page, 'Логин и пароль');
  await enterText(page, 'Логин', identity.username);
  await enterText(page, 'Пароль', password);
  const loginPromise = waitForApi(page, 'POST', '/api/v1/auth/login/password');
  const mePromise = expectedStatus === 200
    ? waitForApi(page, 'GET', '/api/v1/users/me')
    : null;
  await clickButton(page, 'Войти');
  const loginResponse = await loginPromise;
  assert.equal(loginResponse.status(), expectedStatus, 'Unexpected password login status');
  if (mePromise) {
    const meResponse = await mePromise;
    assertSuccess(meResponse, '/users/me after password login');
    await assertAuthenticated(page);
  }
}

const browser = await chromium.launch({ executablePath, headless: true });
let page;

try {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    geolocation: { latitude: 53.9006, longitude: 27.559 },
    permissions: ['geolocation'],
  });
  page = await context.newPage();
  page.setDefaultTimeout(20_000);

  page.on('console', (message) => {
    if (message.type() === 'error') fatalConsole.push(message.text());
  });
  page.on('pageerror', (error) => pageErrors.push(error.message));
  context.on('requestfailed', (request) => {
    requestFailures.push({ url: request.url(), error: request.failure()?.errorText });
  });
  context.on('response', (response) => {
    if (response.url().startsWith(apiBaseUrl)) {
      responseTasks.push(
        responseSummary(response).then((summary) => apiEvents.push(summary)),
      );
    }
  });

  await page.goto(customerUrl, { waitUntil: 'domcontentloaded' });
  try {
    await page.locator('flutter-view').waitFor({ state: 'attached' });
  } catch (error) {
    throw new Error(
      `Flutter failed to initialize: ${JSON.stringify({ pageErrors, fatalConsole })}`,
      { cause: error },
    );
  }
  await enableSemantics(page);
  await waitForSemanticText(page, 'Войти в AllWashing');

  const cacheBefore = await page.evaluate(async () => ({
    serviceWorkers: (await navigator.serviceWorker.getRegistrations()).length,
    caches: await caches.keys(),
  }));

  await clickButton(page, 'Нет аккаунта? Зарегистрироваться');
  await waitForSemanticText(page, 'Создание аккаунта');
  await enterText(page, 'Имя', identity.firstName);
  await enterText(page, 'Фамилия', identity.lastName);
  await enterText(page, 'Логин', identity.username);
  await enterText(page, 'Телефон', identity.phone);
  await enterText(page, 'Email', identity.email);
  await enterText(page, 'Пароль (не менее 12 символов)', identity.password);
  await enterText(page, 'Повторите пароль', identity.password);
  await acceptTerms(page);

  const phoneRequestPromise = waitForApi(
    page,
    'POST',
    '/api/v1/auth/registration/phone/request-code',
  );
  const phoneDiagnosticPromise = waitForDiagnostic(page);
  await clickButton(page, 'Продолжить');
  const [phoneRequest, phoneDiagnostic] = await Promise.all([
    phoneRequestPromise,
    phoneDiagnosticPromise,
  ]);
  assertSuccess(phoneRequest, 'registration phone request');
  assertSuccess(phoneDiagnostic, 'registration phone diagnostic');
  const phoneCode = await developmentCode(page);
  await enterText(page, 'Шестизначный код', phoneCode);

  const phoneVerifyPromise = waitForApi(
    page,
    'POST',
    '/api/v1/auth/registration/phone/verify',
  );
  await clickButton(page, 'Продолжить');
  const [phoneVerify] = await Promise.all([
    phoneVerifyPromise,
  ]);
  assertSuccess(phoneVerify, 'registration phone verification');
  const registerPromise = waitForApi(page, 'POST', '/api/v1/auth/register');
  const registerMePromise = waitForApi(page, 'GET', '/api/v1/users/me');
  await clickButton(page, 'Завершить');
  const [register, registerMe] = await Promise.all([
    registerPromise,
    registerMePromise,
  ]);
  assertSuccess(register, 'registration');
  assertSuccess(registerMe, '/users/me after registration');
  await assertAuthenticated(page);

  const storageAfterRegistration = await authStorageState(page);
  assert.equal(storageAfterRegistration.keys.length, 2, 'Token pair was not stored on Web');
  assert.ok(storageAfterRegistration.encrypted, 'Web token values were not encrypted at rest');

  await openProfile(page);
  await waitForSemanticText(page, identity.username);
  const profileText = await semanticText(page);
  for (const expected of [
    identity.username,
    identity.firstName,
    identity.lastName,
    identity.phone,
    identity.email,
    'FREE',
  ]) {
    assert.ok(profileText.includes(expected), `Profile did not render ${expected}`);
  }

  const mapViewportPromise = waitForApi(page, 'GET', '/api/v1/car-washes/map');
  await clickTab(page, 'Карта');
  await waitForSemanticText(page, 'Карта');
  const mapViewportResponse = await mapViewportPromise;
  assertSuccess(mapViewportResponse, 'initial map viewport');
  const mapPayload = await mapViewportResponse.json();
  const mapWashes = mapPayload.items;
  assert.ok(mapPayload.count >= mapWashes.length);
  assert.equal(mapPayload.truncated, false, 'initial Minsk viewport was truncated');
  assert.ok(
    mapWashes.filter((wash) => wash.name.startsWith('AllWashing Demo ')).length >= 1,
    'Map did not receive a deterministic demo wash',
  );
  const allWashingViewportPromise = waitForMapSource(page, 'integrated');
  await clickSemanticText(page, 'AllWashing');
  const allWashingViewport = await allWashingViewportPromise;
  assertSuccess(allWashingViewport, 'AllWashing viewport filter');
  const allWashingPayload = await allWashingViewport.json();
  assert.ok(allWashingPayload.items.every((wash) => wash.is_integrated));

  const catalogViewportPromise = waitForMapSource(page, 'catalog');
  await clickSemanticText(page, 'Обычные автомойки');
  const catalogViewport = await catalogViewportPromise;
  assertSuccess(catalogViewport, 'catalog viewport filter');
  const catalogPayload = await catalogViewport.json();
  assert.ok(catalogPayload.items.length > 0);
  assert.ok(catalogPayload.items.every((wash) => !wash.is_integrated));

  await clickSemanticText(page, 'Все мойки');
  await page.waitForTimeout(750);
  const catalogWash = catalogPayload.items
    .filter(
      (wash) =>
        wash.source === 'openstreetmap' &&
        wash.is_integrated === false &&
        wash.name !== 'Автомойка',
    )
    .sort(
      (left, right) =>
        (left.latitude - 53.9006) ** 2 + (left.longitude - 27.559) ** 2 -
        ((right.latitude - 53.9006) ** 2 + (right.longitude - 27.559) ** 2),
    )[0];
  assert.ok(catalogWash, 'Map did not receive an OpenStreetMap catalog wash');
  await waitForSemanticText(page, catalogWash.name);
  await clickSemanticText(page, catalogWash.name);
  await waitForSemanticText(page, catalogWash.name);
  const catalogCardText = await semanticText(page);
  assert.ok(catalogCardText.includes('Каталог OpenStreetMap'));
  assert.ok(!catalogCardText.includes('Выбрать пост'));
  assert.ok(!catalogCardText.includes('Повысить план'));
  await waitForSemanticText(page, 'Построить маршрут');
  const catalogRouteResponsePromise = page.waitForResponse((response) =>
    response.url().includes('/route/v1/driving/'),
  );
  await clickButton(page, 'Построить маршрут');
  const catalogRouteResponse = await catalogRouteResponsePromise;
  assertSuccess(catalogRouteResponse, 'OSRM route request to catalog wash');
  await waitForSemanticText(page, 'мин');
  await clickButton(page, 'Подробнее');
  await waitForSemanticText(page, 'Каталог OpenStreetMap');
  const catalogDetailText = await semanticText(page);
  assert.ok(!catalogDetailText.includes('Открыть QR поста'));
  await page.goBack();
  await waitForSemanticText(page, 'Карта');
  if (process.env.RUN_OPTIONAL_INTEGRATED_ROUTE_E2E === 'true') {
  const integratedViewportPromise = waitForMapSource(page, 'integrated');
  await clickSemanticText(page, 'AllWashing');
  const integratedViewport = await integratedViewportPromise;
  assertSuccess(integratedViewport, 'integrated viewport before routing');
  const integratedPayload = await integratedViewport.json();
  const integratedWash = integratedPayload.items
    .filter(
      (wash) =>
        wash.name.startsWith('AllWashing Demo ') &&
        wash.is_integrated === true,
    )
    .sort(
      (left, right) =>
        (left.latitude - catalogWash.latitude) ** 2 +
          (left.longitude - catalogWash.longitude) ** 2 -
        ((right.latitude - catalogWash.latitude) ** 2 +
          (right.longitude - catalogWash.longitude) ** 2),
    )[0];
  assert.ok(integratedWash, 'Map did not return the stable integrated routing wash');
  await waitForSemanticText(page, integratedWash.name);
  await clickSemanticText(page, integratedWash.name);
  await waitForSemanticText(page, integratedWash.name);
  await waitForSemanticText(page, 'Построить маршрут');
  const routeResponsePromise = page.waitForResponse((response) =>
    response.url().includes('/route/v1/driving/'),
  );
  await clickButton(page, 'Построить маршрут');
  const routeResponse = await routeResponsePromise;
  assertSuccess(routeResponse, 'OSRM route request');
  await waitForSemanticText(page, 'мин');
  assert.match(await semanticText(page), /\d[,.]\d км/);
  const viewportReloadPromise = waitForApi(page, 'GET', '/api/v1/car-washes/map');
  for (let attempt = 0; attempt < 5; attempt += 1) {
    await page.mouse.move(700 + attempt * 4, 430);
    await page.mouse.down();
    await page.mouse.move(735 + attempt * 4, 430, { steps: 2 });
    await page.mouse.up();
  }
  const viewportReload = await viewportReloadPromise;
  assertSuccess(viewportReload, 'viewport reload after rapid pan');
  assert.ok(
    (await semanticText(page)).includes(integratedWash.name),
    'Selected integrated wash disappeared after viewport reload',
  );
  assert.match(await semanticText(page), /\d[,.]\d км/);
  }
  await page.waitForTimeout(1000);
  const catalogResponsePromise = waitForApi(
    page,
    'GET',
    '/api/v1/subscriptions/plans',
  );
  await clickTab(page, 'Подписки');
  await waitForSemanticText(page, 'Подписки');
  const catalogResponse = await catalogResponsePromise;
  assertSuccess(catalogResponse, 'subscription catalog');
  const catalog = await catalogResponse.json();
  assert.deepEqual(
    catalog.map((plan) => plan.code),
    ['FREE', 'PLUS', 'MAX'],
    'Subscription API catalog codes changed',
  );
  await waitForSemanticText(page, 'Max');
  const subscriptionText = await semanticText(page);
  for (const plan of ['Free', 'Plus', 'Max']) {
    assert.ok(subscriptionText.includes(plan), `Subscription catalog omitted ${plan}`);
  }

  await clickSemanticText(page, 'Plus');
  const subscriptionPurchasePromise = waitForApi(
    page,
    'POST',
    '/api/v1/subscriptions/purchases',
  );
  const subscriptionAuthorizationPromise = waitForApiPattern(
    context,
    'GET',
    /^\/api\/v1\/dev\/fake-payments\/[^/]+\/authorize$/,
  );
  const subscriptionPopupPromise = context.waitForEvent('page');
  const [subscriptionPurchase, subscriptionAuthorization, subscriptionPopup] =
    await Promise.all([
      subscriptionPurchasePromise,
      subscriptionAuthorizationPromise,
      subscriptionPopupPromise,
      clickButton(page, 'Перейти к защищённой оплате'),
    ]);
  assert.equal(subscriptionPurchase.status(), 201, 'PLUS purchase was not created');
  assertSuccess(subscriptionAuthorization, 'PLUS fake provider authorization');
  await subscriptionPopup.close();
  await page.bringToFront();

  for (let attempt = 0; attempt < 12; attempt += 1) {
    const text = await semanticText(page);
    if (text.includes('Текущий план: Plus')) break;
    const refresh = page.getByRole('button', {
      name: 'Обновить статус',
      exact: true,
    });
    if (
      (await refresh.count()) &&
      (await refresh.isEnabled({ timeout: 1000 }).catch(() => false))
    ) {
      await refresh.click({ timeout: 2000 }).catch(() => {});
    }
    await page.waitForTimeout(1000);
  }
  await waitForSemanticText(page, 'Текущий план: Plus');

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('flutter-view').waitFor({ state: 'attached' });
  await enableSemantics(page);
  await assertAuthenticated(page);
  assert.equal((await authStorageState(page)).keys.length, 2, 'Reload lost the Web session');

  await logout(page);
  await passwordLogin(page, `${identity.password}-wrong`, 401);
  await waitForSemanticText(page, 'Неверный логин или пароль.');
  const invalidText = await semanticText(page);
  assert.ok(!invalidText.includes('Exception:'), 'Invalid login exposed a raw exception');
  assert.ok(!invalidText.includes('SQLAlchemy'), 'Invalid login exposed backend internals');

  await passwordLogin(page, identity.password);
  await logout(page);

  await clickTab(page, 'Логин и пароль');
  await clickButton(page, 'Забыли пароль?');
  await waitForSemanticText(page, 'Восстановление пароля');
  await enterText(page, 'Логин, email или телефон', identity.username);
  const resetRequestPromise = waitForApi(
    page,
    'POST',
    '/api/v1/auth/password/reset/request',
  );
  const resetDiagnosticPromise = waitForDiagnostic(page);
  await clickButton(page, 'Продолжить');
  const [resetRequest, resetDiagnostic] = await Promise.all([
    resetRequestPromise,
    resetDiagnosticPromise,
  ]);
  assertSuccess(resetRequest, 'password reset request');
  assertSuccess(resetDiagnostic, 'password reset diagnostic');
  const resetCodeField = page.locator('input');
  assert.equal(
    await resetCodeField.count(),
    1,
    'Password reset code step did not expose exactly one input',
  );
  await resetCodeField.first().click();
  await page.waitForFunction(
    (field) => /^\d{6}$/.test(field.value),
    await resetCodeField.first().elementHandle(),
  );
  assert.match(
    await resetCodeField.first().inputValue(),
    /^\d{6}$/,
    'Password reset development code was not prefilled in the real UI',
  );
  const resetVerifyPromise = waitForApi(
    page,
    'POST',
    '/api/v1/auth/password/reset/verify',
  );
  await clickButton(page, 'Продолжить');
  assertSuccess(await resetVerifyPromise, 'password reset verification');
  await enterText(page, 'Новый пароль', identity.newPassword);
  const resetCompletePromise = waitForApi(
    page,
    'POST',
    '/api/v1/auth/password/reset/complete',
  );
  await clickButton(page, 'Сохранить пароль');
  assertSuccess(await resetCompletePromise, 'password reset completion');
  await waitForSemanticText(page, 'Войти в AllWashing');

  await passwordLogin(page, identity.password, 401);
  await passwordLogin(page, identity.newPassword);
  await logout(page);

  const loginPhoneRequestPromise = waitForApi(
    page,
    'POST',
    '/api/v1/auth/request-code',
  );
  const loginPhoneDiagnosticPromise = waitForDiagnostic(page);
  await enterText(page, 'Номер телефона', identity.phone);
  await clickButton(page, 'Получить код');
  const [loginPhoneRequest, loginPhoneDiagnostic] = await Promise.all([
    loginPhoneRequestPromise,
    loginPhoneDiagnosticPromise,
  ]);
  assertSuccess(loginPhoneRequest, 'phone login request');
  assertSuccess(loginPhoneDiagnostic, 'phone login diagnostic');
  const loginPhoneCode = await developmentCode(page);
  await enterText(page, 'Код из SMS', loginPhoneCode);
  const phoneLoginPromise = waitForApi(page, 'POST', '/api/v1/auth/verify-code');
  const phoneLoginMePromise = waitForApi(page, 'GET', '/api/v1/users/me');
  await clickButton(page, 'Войти');
  const [phoneLogin, phoneLoginMe] = await Promise.all([
    phoneLoginPromise,
    phoneLoginMePromise,
  ]);
  assertSuccess(phoneLogin, 'phone OTP login');
  assertSuccess(phoneLoginMe, '/users/me after phone OTP login');
  await assertAuthenticated(page);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('flutter-view').waitFor({ state: 'attached' });
  await enableSemantics(page);
  await assertAuthenticated(page);

  await clickTab(page, 'Мойки');
  await waitForSemanticText(page, 'Доступные объекты сети');
  const payableWash = await paymentCapableDemoWash();
  await page.evaluate((washId) => {
    window.location.hash = `/wash/${washId}`;
  }, payableWash.id);
  await waitForSemanticText(page, payableWash.name);
  await waitForSemanticText(page, 'Выберите пост');
  const reservationPromise = waitForApiPattern(
    page,
    'POST',
    /^\/api\/v1\/stations\/[^/]+\/reservations$/,
  );
  const availableStation = page
    .locator('flt-semantics[flt-tappable]')
    .filter({ hasText: 'Свободен' })
    .first();
  for (let attempt = 0; attempt < 8 && (await availableStation.count()) === 0; attempt += 1) {
    await page.mouse.move(420, 640);
    await page.mouse.wheel(0, 900);
    await page.waitForTimeout(150);
  }
  assert.equal(await availableStation.count(), 1, 'Free station was not rendered after scrolling');
  await availableStation.scrollIntoViewIfNeeded();
  const [reservationResponse] = await Promise.all([
    reservationPromise,
    availableStation.click(),
  ]);
  assertSuccess(reservationResponse, 'wash reservation');
  await waitForSemanticText(page, 'Банковская карта');
  await waitForSemanticText(page, 'Оплатить картой');

  const paymentCreatePromise = waitForApi(page, 'POST', '/api/v1/payments');
  const fakeAuthorizationPromise = waitForApiPattern(
    context,
    'GET',
    /^\/api\/v1\/dev\/fake-payments\/[^/]+\/authorize$/,
  );
  const popupPromise = context.waitForEvent('page');
  const [paymentCreate, fakeAuthorization, popup] = await Promise.all([
    paymentCreatePromise,
    fakeAuthorizationPromise,
    popupPromise,
    clickButton(page, 'Оплатить картой'),
  ]);
  assertSuccess(paymentCreate, 'fake card payment creation');
  assertSuccess(fakeAuthorization, 'fake provider authorization');
  await popup.close();
  await page.bringToFront();

  for (let attempt = 0; attempt < 12; attempt += 1) {
    if ((await semanticText(page)).includes('Оплата прошла успешно')) break;
    const refresh = page.getByRole('button', {
      name: 'Обновить статус',
      exact: true,
    });
    if (
      (await refresh.count()) &&
      (await refresh.isEnabled({ timeout: 1000 }).catch(() => false))
    ) {
      await refresh.click({ timeout: 2000 }).catch(() => {});
    }
    await page.waitForTimeout(1000);
  }
  assert.ok(
    (await semanticText(page)).includes('Оплата прошла успешно'),
    'Fake wash payment did not reach PAID in the real Flutter UI',
  );

  const activeSessionPromise = waitForApi(
    page,
    'GET',
    '/api/v1/wash-sessions/active',
  );
  await page.evaluate(() => {
    window.location.hash = '/session/active';
  });
  await waitForSemanticText(page, 'Активная мойка');
  const activeSessionResponse = await activeSessionPromise;
  assertSuccess(activeSessionResponse, 'active wash session');
  const activeSession = await activeSessionResponse.json();
  assert.ok(
    ['STARTED', 'ACTIVE'].includes(activeSession.status),
    `Wash session did not start: ${activeSession.status}`,
  );
  await waitForSemanticText(page, 'Пополнить');

  await Promise.all(responseTasks);
  const apiOrigins = new Set(apiEvents.map((event) => new URL(event.url).origin));
  assert.deepEqual([...apiOrigins], [apiBaseUrl], 'Flutter used an unexpected API origin');
  assert.equal(
    apiEvents.filter((event) => event.status >= 500).length,
    0,
    'A browser API request returned HTTP 500',
  );
  assert.deepEqual(pageErrors, [], 'Flutter emitted a browser page error');
  const expectedUnauthorizedPaths = new Set([
    '/api/v1/auth/login/password',
    '/api/v1/users/me',
  ]);
  const unauthorizedEvents = apiEvents.filter((event) => event.status === 401);
  assert.ok(
    unauthorizedEvents.every((event) =>
      expectedUnauthorizedPaths.has(new URL(event.url).pathname),
    ),
    'An unexpected browser request returned HTTP 401',
  );
  const expectedAuthRejectionConsole = fatalConsole.filter((message) =>
    message === 'Failed to load resource: the server responded with a status of 401 (Unauthorized)',
  );
  const unexpectedConsoleErrors = fatalConsole.filter((message) =>
    message !== 'Failed to load resource: the server responded with a status of 401 (Unauthorized)',
  );
  assert.deepEqual(
    unexpectedConsoleErrors,
    [],
    'Browser console contained fatal errors',
  );
  const unexpectedRequestFailures = requestFailures.filter(({ url, error }) =>
    !(
      error === 'net::ERR_ABORTED' &&
      (url.startsWith('https://tile.openstreetmap.org/') ||
        url === `${apiBaseUrl}/api/v1/users/me`)
    ),
  );
  assert.deepEqual(unexpectedRequestFailures, [], 'Browser requests failed');

  const cacheAfter = await page.evaluate(async () => ({
    serviceWorkers: (await navigator.serviceWorker.getRegistrations()).length,
    caches: await caches.keys(),
  }));

  const statusFor = (method, path) =>
    apiEvents.findLast((event) =>
      event.method === method && new URL(event.url).pathname === path,
    )?.status;

  console.log(JSON.stringify({
    test: 'customer-auth.e2e.mjs',
    result: 'PASS',
    username: identity.username,
    registrationStatus: statusFor('POST', '/api/v1/auth/register'),
    passwordLoginStatus: statusFor('POST', '/api/v1/auth/login/password'),
    phoneLoginStatus: statusFor('POST', '/api/v1/auth/verify-code'),
    usersMeStatus: statusFor('GET', '/api/v1/users/me'),
    logoutStatus: statusFor('POST', '/api/v1/auth/logout'),
    reservationStatus: apiEvents.findLast((event) =>
      event.method === 'POST' && /\/stations\/[^/]+\/reservations$/.test(event.url),
    )?.status,
    paymentCreateStatus: statusFor('POST', '/api/v1/payments'),
    fakeAuthorizationStatus: apiEvents.findLast((event) =>
      event.method === 'GET' && /\/dev\/fake-payments\/[^/]+\/authorize$/.test(event.url),
    )?.status,
    initialViewportCount: mapPayload.count,
    initialViewportItems: mapWashes.length,
    allWashingViewportItems: allWashingPayload.items.length,
    catalogViewportItems: catalogPayload.items.length,
    apiBaseUrl: [...apiOrigins][0],
    tokenStorage: {
      keysPresent: storageAfterRegistration.keys.length,
      encrypted: storageAfterRegistration.encrypted,
      survivedReload: true,
      clearedOnLogout: true,
    },
    cacheBefore,
    cacheAfter,
    browserConsoleFatalErrors: unexpectedConsoleErrors.length,
    expectedAuthRejectionConsoleMessages: expectedAuthRejectionConsole.length,
    browserPageErrors: pageErrors.length,
    browserRequestFailures: unexpectedRequestFailures.length,
    navigationAbortedMapTiles: requestFailures.length - unexpectedRequestFailures.length,
    apiEvents,
  }, null, 2));
} catch (error) {
  console.error(JSON.stringify({
    result: 'FAIL',
    error: error instanceof Error ? error.stack : String(error),
    semanticText: page
      ? await semanticText(page).catch(() => '<unavailable>')
      : '<unavailable>',
    pageErrors,
    fatalConsole,
    requestFailures,
    apiEvents,
  }, null, 2));
  throw error;
} finally {
  await browser.close();
}
