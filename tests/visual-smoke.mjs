import { chromium } from 'playwright';
import { mkdir } from 'node:fs/promises';

await mkdir('artifacts', { recursive: true });

const errors = [];
const failedRequests = [];
const browser = await chromium.launch({
  headless: true,
  args: ['--no-sandbox', '--use-gl=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader']
});

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', error => errors.push(error.message));
  page.on('requestfailed', request => {
    const url = request.url();
    if (!url.includes('fonts.googleapis.com') &&
        !url.includes('fonts.gstatic.com') &&
        !url.includes('peerjs.com') &&
        !url.startsWith('wss:')) {
      failedRequests.push(url + ': ' + (request.failure()?.errorText || 'request failed'));
    }
  });

  const response = await page.goto('http://127.0.0.1:4173/', { waitUntil: 'domcontentloaded', timeout: 30000 });
  if (!response?.ok()) throw new Error('Game page returned HTTP ' + response?.status());

  await page.waitForFunction(() => window.THREE && document.querySelector('#go'), null, { timeout: 30000 });
  try {
    await page.waitForFunction(() => window.__game, null, { timeout: 30000 });
  } catch (error) {
    throw new Error('Game engine did not finish booting: ' + error.message +
      '\nBrowser errors: ' + errors.join(' | ') +
      '\nFailed requests: ' + failedRequests.join(' | '));
  }

  if (!(await page.locator('#menu').isVisible())) throw new Error('Main menu is not visible on first load.');
  const background = await page.locator('#menu').evaluate(el => getComputedStyle(el, '::before').backgroundImage);
  if (!background.includes('qirol-shahar-menu.svg')) throw new Error('The custom Qirol Shahar menu artwork is not applied.');
  const logo = await page.locator('.brand-kicker').innerText();
  if (!logo.includes('SAMARQAND DISTRICT')) throw new Error('New game branding is missing.');

  const worldLandmarks = await page.evaluate(() => ({
    mosque: !!window.__worldLook?.mosque && window.__worldLook.mosque.children.length >= 20,
    observationSpire: !!window.__worldLook?.spire && window.__worldLook.spire.children.length >= 20,
    spawn: { x: window.__game?.me?.x, z: window.__game?.me?.z, yaw: window.__game?.me?.yaw },
    heroCar: window.__game?.CARS?.some(car => car.heroShowcase === true)
  }));
  if (!worldLandmarks.mosque) throw new Error('The 3D mosque and minarets were not built.');
  if (!worldLandmarks.observationSpire) throw new Error('The 3D observation tower was not built.');
  if (!worldLandmarks.heroCar) throw new Error('The parked graphite sports car was not spawned into the world.');
  if (worldLandmarks.spawn.x !== -90 || worldLandmarks.spawn.z !== 90) {
    throw new Error('The player did not spawn at the cinematic city viewpoint.');
  }

  await page.locator('#nick').fill('SmokeTest');
  await page.locator('#go').click();
  await page.waitForFunction(() => window.__game && window.__game.S?.state === 'play', null, { timeout: 20000 });
  if (await page.locator('#menu').isVisible()) throw new Error('Main menu did not close after starting.');
  if (!(await page.locator('#hud').isVisible())) throw new Error('In-game HUD did not become visible.');
  await page.waitForTimeout(2500);
  await page.screenshot({ path: 'artifacts/qirol-shahar-world-desktop.png' });

  if (errors.length) throw new Error('Browser JavaScript errors: ' + errors.join(' | '));
  if (failedRequests.length) throw new Error('Failed network requests: ' + failedRequests.join(' | '));

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  mobile.on('pageerror', error => errors.push(error.message));
  const mobileResponse = await mobile.goto('http://127.0.0.1:4173/', { waitUntil: 'domcontentloaded', timeout: 30000 });
  if (!mobileResponse?.ok()) throw new Error('Mobile game page returned HTTP ' + mobileResponse?.status());
  await mobile.waitForFunction(() => window.THREE && window.__game, null, { timeout: 30000 });
  if (!(await mobile.locator('#menu').isVisible())) throw new Error('Mobile main menu is not visible.');
  const startButton = await mobile.locator('#go').boundingBox();
  if (!startButton || startButton.x < 0 || startButton.y < 0 ||
      startButton.x + startButton.width > 390 || startButton.y + startButton.height > 844) {
    throw new Error('Start button is outside the mobile viewport.');
  }
  await mobile.locator('#nick').fill('MobileTest');
  await mobile.locator('#go').tap();
  await mobile.waitForFunction(() => window.__game?.S?.state === 'play', null, { timeout: 20000 });
  if (!(await mobile.locator('#hud').isVisible())) throw new Error('Mobile HUD did not appear after starting.');
  if (errors.length) throw new Error('Browser JavaScript errors: ' + errors.join(' | '));

  console.log('PASS: desktop menu, custom artwork, Three.js boot, start-game flow, HUD, mobile layout and mobile start flow.');
} finally {
  await browser.close();
}
