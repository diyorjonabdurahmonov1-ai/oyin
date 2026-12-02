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

  const response = await page.goto('http://127.0.0.1:4173/?smoke=1', { waitUntil: 'domcontentloaded', timeout: 30000 });
  if (!response?.ok()) throw new Error('Game page returned HTTP ' + response?.status());

  await page.waitForFunction(() => window.THREE && document.querySelector('#go'), null, { timeout: 30000 });
  try {
    await page.waitForFunction(() => window.__game, null, { timeout: 30000 });
    await page.waitForFunction(() => window.__realAssetsReady === true, null, { timeout: 120000 });
  } catch (error) {
    throw new Error('Game or real GLB assets did not finish loading: ' + error.message +
      '\nAsset error: ' + (await page.evaluate(() => window.__realAssetError || 'none')) +
      '\nBrowser errors: ' + errors.join(' | ') +
      '\nFailed requests: ' + failedRequests.join(' | '));
  }

  if (!(await page.locator('#menu').isVisible())) throw new Error('Main menu is not visible on first load.');
  const menuBackdrop = await page.locator('#menu').evaluate(el => {
    const canvas = document.querySelector('#gl');
    return {
      image: getComputedStyle(el, '::before').backgroundImage,
      live3DCanvas: !!canvas && canvas.width >= 640 && canvas.height >= 360 &&
        getComputedStyle(canvas).display !== 'none' &&
        getComputedStyle(el).backgroundColor === 'rgba(0, 0, 0, 0)'
    };
  });
  if (menuBackdrop.image.includes('qirol-shahar-menu.svg') || !menuBackdrop.live3DCanvas) {
    throw new Error('The menu must reveal the live 3D city instead of a flat illustrated backdrop.');
  }
  const logo = await page.locator('.brand-kicker').innerText();
  if (!logo.includes('SAMARQAND DISTRICT')) throw new Error('New game branding is missing.');

  const worldLandmarks = await page.evaluate(() => ({
    mosque: !!window.__worldLook?.mosque && window.__worldLook.mosque.children.length >= 20,
    mosaic: !!window.__worldLook?.mosaicBand &&
      window.__worldLook.mosaicBand.geometry?.type === 'PlaneGeometry' &&
      window.__worldLook.mosaicBand.material?.side === 2,
    observationSpire: !!window.__worldLook?.spire && window.__worldLook.spire.children.length >= 20,
    spawn: { x: window.__game?.me?.x, z: window.__game?.me?.z, yaw: window.__game?.me?.yaw },
    heroCar: window.__game?.CARS?.some(car => car.heroShowcase === true)
  }));
  if (!worldLandmarks.mosque) throw new Error('The 3D mosque and minarets were not built.');
  if (!worldLandmarks.mosaic) throw new Error('The mosque is missing its 3D Samarkand tilework frieze.');
  if (!worldLandmarks.observationSpire) throw new Error('The 3D observation tower was not built.');
  if (!worldLandmarks.heroCar) throw new Error('The parked graphite sports car was not spawned into the world.');

  const realModels = await page.evaluate(() => {
    const game = window.__game;
    const player = game?.me?.hum;
    const civilian = game?.PEDS?.find(p => p?.kind === 'civ' && p?.h?.real)?.h;
    const hero = game?.CARS?.find(c => c?.heroShowcase);
    return {
      peopleTemplates: game?.realAssets?.people?.length || 0,
      player: !!player?.real && !!player?.mixer && player?.clips?.length > 10,
      civilian: !!civilian?.real && !!civilian?.mixer,
      car: !!hero?.m?.real && hero?.m?.wheels?.length === 4,
      wheelAxis: hero?.m?.wheelAxis || null,
      wheelParts: hero?.m?.wheels?.map(w => w.partCount || 0) || [],
      wheelSpinWorks: (() => {
        if (!hero || !game.carVisual || hero.m?.wheelAxis !== 'z') return false;
        const oldFwd = hero.fwd, oldSteer = hero.steer;
        const before = hero.m.wheels.map(w => ({x:w.spin.rotation.x,y:w.spin.rotation.y,z:w.spin.rotation.z}));
        hero.fwd = 6; hero.steer = 0; game.carVisual(hero, .1);
        const ok = hero.m.wheels.every((w,i) =>
          Math.abs(w.spin.rotation.z-before[i].z) > .5 &&
          Math.abs(w.spin.rotation.x-before[i].x) < .0001 &&
          Math.abs(w.spin.rotation.y-before[i].y) < .0001
        );
        hero.m.wheels.forEach((w,i) => w.spin.rotation.set(before[i].x,before[i].y,before[i].z));
        hero.fwd = oldFwd; hero.steer = oldSteer;
        return ok;
      })(),
      pedestrians: game?.PEDS?.filter(p => p.kind === 'civ').length || 0,
      pedestrianArchetypes: new Set(game?.PEDS?.filter(p => p.kind === 'civ').map(p => p.archetype)).size,
      movingCars: game?.CARS?.filter(c => c.driver === 'ai').length || 0,
      parkedCars: game?.CARS?.filter(c => !c.driver && !c.heroShowcase && !c.dead).length || 0,
      cars: game?.CARS?.length || 0
    };
  });
  if (realModels.peopleTemplates < 3) throw new Error('Fewer than three real human GLB templates were loaded.');
  if (!realModels.player) throw new Error('The player is not using a rigged, animated GLB character.');
  if (!realModels.civilian) throw new Error('Street pedestrians are not using the imported human GLB models.');
  if (!realModels.car) throw new Error('The nearby hero vehicle is not using the real CC0 sports-car GLB.');
  if (realModels.wheelAxis !== 'z' || !realModels.wheelSpinWorks || realModels.wheelParts.some(n => n < 12)) {
    throw new Error('The real car wheel assemblies are not spinning around their GLB axle axis.');
  }
  const renderQuality = await page.evaluate(() => {
    const game = window.__game;
    let trafficCarShadows = false;
    for (const c of (game?.CARS || [])) {
      if (c.driver !== 'ai' || !c.m?.group) continue;
      c.m.group.traverse(n => { if (n.isMesh && n.castShadow) trafficCarShadows = true; });
    }
    return {
      pixelRatio: game?.renderer?.getPixelRatio?.(),
      pedestrianShadows: game?.PEDS?.some(p => {
        let casts = false; p.h.g.traverse(n => { if (n.isMesh && n.castShadow) casts = true; });
        return casts;
      }) || false,
      trafficCarShadows
    };
  });
  if (renderQuality.pixelRatio > 1.25 || renderQuality.pedestrianShadows || renderQuality.trafficCarShadows) {
    throw new Error('Performance quality settings are not applied: ' + JSON.stringify(renderQuality));
  }
  if (realModels.pedestrians < 8 || realModels.cars < 10) throw new Error('Smoke scene did not populate the expected pedestrians and vehicles.');
  if (realModels.pedestrianArchetypes < 2) throw new Error('NPC bot archetypes are not varied.');
  if (realModels.movingCars < 3 || realModels.parkedCars < 8) throw new Error('The smoke scene is missing the increased street traffic and parked cars.');

  const cityBehaviours = await page.evaluate(() => {
    const game = window.__game, oldWanted = game.me.wanted, oldPos = {x:game.me.x,z:game.me.z};
    const ped = game.PEDS.find(p => p.kind === 'civ' && !p.dead);
    let footOfficerBacksOff = false, stationaryOfficerApproaches = false, cruiserBrakesAfterDismount = false;
    game.me.x = 0; game.me.z = 0; game.me.car = null; game.me.dead = false; game.me.wanted = 1; game.me.spd = 5;
    if (ped) {
      const oldPed = {kind:ped.kind,x:ped.x,z:ped.z,y:ped.y,rot:ped.rot,state:ped.state,stun:ped.stun,fireT:ped.fireT,dead:ped.dead,t:ped.t};
      ped.kind = 'cop'; ped.dead = false; ped.stun = 0; ped.fireT = 99; ped.x = 3; ped.z = 0; ped.rot = -Math.PI/2;
      const before = Math.hypot(ped.x-game.me.x,ped.z-game.me.z);
      game.updPed(ped,.5,before*before);
      const after = Math.hypot(ped.x-game.me.x,ped.z-game.me.z);
      footOfficerBacksOff = after > before;
      game.me.spd=0;ped.kind='cop';ped.dead=false;ped.stun=0;ped.x=3;ped.z=0;ped.rot=-Math.PI/2;
      const stillBefore=Math.hypot(ped.x-game.me.x,ped.z-game.me.z);
      game.updPed(ped,.5,stillBefore*stillBefore);
      stationaryOfficerApproaches=Math.hypot(ped.x-game.me.x,ped.z-game.me.z)<stillBefore;
      Object.assign(ped,oldPed);
    }
    const cruiser = game.CARS.find(c => c.driver === 'ai' && !c.dead);
    if (cruiser) {
      const old = {x:cruiser.x,z:cruiser.z,cops:cruiser.cops,spd:cruiser.spd,siren:cruiser.siren,kind:cruiser.kind};
      cruiser.kind = 'cop'; cruiser.cops = true; cruiser.x = 0; cruiser.z = 8; cruiser.spd = 4;
      const input = {steer:0,thr:0,brk:0,hb:false};
      game.copCar(cruiser,.1,input);
      cruiserBrakesAfterDismount = input.brk === 1 && input.thr === 0;
      Object.assign(cruiser,old);
    }
    game.me.x = oldPos.x; game.me.z = oldPos.z; game.me.wanted = oldWanted;
    return {footOfficerBacksOff,stationaryOfficerApproaches,cruiserBrakesAfterDismount,voiceCats:game.voiceCats,pedTarget:game.productionPedTarget,trafficTarget:game.productionTrafficTarget,parkedTarget:game.productionParkedTarget};
  });
  if (!cityBehaviours.footOfficerBacksOff) throw new Error('On-foot police officers still block the player instead of giving escape space.');
  if (!cityBehaviours.stationaryOfficerApproaches) throw new Error('Officers should still approach a stationary player for arrest.');
  if (!cityBehaviours.cruiserBrakesAfterDismount) throw new Error('Police cruiser does not stop after officers dismount.');
  if (!cityBehaviours.voiceCats.includes('civ_flee') || !cityBehaviours.voiceCats.includes('chat')) {
    throw new Error('Street reaction and conversation voice categories are missing.');
  }
  if (cityBehaviours.productionPedTarget < 76 || cityBehaviours.productionTrafficTarget < 42 || cityBehaviours.parkedTarget < 68) {
    throw new Error('Production pedestrian, moving-traffic or parked-car targets were not raised.');
  }

  if (worldLandmarks.spawn.x !== -90 || worldLandmarks.spawn.z !== 90) {
    throw new Error('The player did not spawn at the cinematic city viewpoint.');
  }

  await page.locator('#nick').fill('SmokeTest');
  const startHit = await page.locator('#go').evaluate(button => {
    const rect = button.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
    return {
      visible: !!(rect.width && rect.height) && getComputedStyle(button).visibility !== 'hidden',
      hitIsButton: hit === button || button.contains(hit),
      hitTag: hit?.tagName || null,
      hitId: hit?.id || null,
      pointerEvents: getComputedStyle(button).pointerEvents
    };
  });
  if (!startHit.visible || !startHit.hitIsButton || startHit.pointerEvents === 'none') {
    throw new Error('Start button is covered or not clickable: ' + JSON.stringify(startHit));
  }
  await page.screenshot({ path: 'artifacts/menu-before-start.png' });
  await page.locator('#go').click({ timeout: 15000, force: true, noWaitAfter: true });
  await page.waitForFunction(() => window.__game && window.__game.S?.state === 'play', null, { timeout: 20000 });
  if (await page.locator('#menu').isVisible()) throw new Error('Main menu did not close after starting.');
  if (!(await page.locator('#hud').isVisible())) throw new Error('In-game HUD did not become visible.');

  // Wait for the six bundled CC0 RPM loops to decode in the unlocked browser audio context.
  await page.waitForFunction(() => window.__engineAudioReady === true, null, { timeout: 30000 });
  const engineAudio = await page.evaluate(() => {
    const engine = window.__game?.EngineAudio;
    return {
      ready: !!engine?.ready,
      samples: engine?.buffers?.length || 0,
      channels: engine?.channels?.length || 0,
      loopsPerChannel: engine?.channels?.map(channel => channel.loops.length) || []
    };
  });
  if (!engineAudio.ready || engineAudio.samples !== 6 || engineAudio.channels !== 4 ||
      engineAudio.loopsPerChannel.some(count => count !== 6)) {
    throw new Error('Spatial multi-RPM engine samples did not initialise correctly: ' + JSON.stringify(engineAudio));
  }

  // Exercise event-to-voice routing: a civilian hit, a nearby scare, and a police chase.
  const voiceProbe = await page.evaluate(() => {
    const game = window.__game, events = [], originalSay = game.VOX.say;
    const oldWanted = game.me.wanted, oldSpeed = game.me.spd, oldWantedTimer = game.me.wT;
    const civilians = game.PEDS.filter(p => p.kind === 'civ' && !p.dead);
    const victim = civilians[0], runner = civilians[1];
    const snapshots = [victim, runner].filter(Boolean).map(p => ({
      p, x:p.x, y:p.y, z:p.z, hp:p.hp, dead:p.dead, state:p.state, t:p.t, fx:p.fx, fz:p.fz
    }));
    game.VOX.say = category => { events.push(category); return true; };
    try {
      if (victim) { victim.hp = Math.max(20, victim.hp); victim.dead = false; game.damagePed(victim, 1, true, false); }
      if (runner) { runner.dead = false; runner.state = 'walk'; runner.x = game.me.x + 4; runner.z = game.me.z; runner.y = game.me.y; game.scare(runner.x, runner.z, 5); }
      game.me.wanted = 1; game.me.spd = 0;
      const officer = game.makePed('cop');
      officer.x = game.me.x + 6; officer.z = game.me.z; officer.y = game.me.y;
      officer.vT = 0; officer.fireT = 999;
      game.updPed(officer, .05, 36);
      if (officer.h.g.parent) officer.h.g.parent.remove(officer.h.g);
    } finally {
      for (const old of snapshots) Object.assign(old.p, {x:old.x,y:old.y,z:old.z,hp:old.hp,dead:old.dead,state:old.state,t:old.t,fx:old.fx,fz:old.fz});
      game.me.wanted = oldWanted; game.me.spd = oldSpeed; game.me.wT = oldWantedTimer;
      game.VOX.say = originalSay;
    }
    return events;
  });
  for (const category of ['civ_hit', 'civ_flee', 'cop_chase']) {
    if (!voiceProbe.includes(category)) throw new Error('Expected action-matched NPC voice was not triggered: ' + category + ' (' + voiceProbe.join(', ') + ')');
  }

  await page.waitForTimeout(2500);
  await page.screenshot({ path: 'artifacts/qirol-shahar-world-desktop.png' });

  if (errors.length) throw new Error('Browser JavaScript errors: ' + errors.join(' | '));
  if (failedRequests.length) throw new Error('Failed network requests: ' + failedRequests.join(' | '));

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  mobile.on('pageerror', error => errors.push(error.message));
  const mobileResponse = await mobile.goto('http://127.0.0.1:4173/?smoke=1', { waitUntil: 'domcontentloaded', timeout: 30000 });
  if (!mobileResponse?.ok()) throw new Error('Mobile game page returned HTTP ' + mobileResponse?.status());
  await mobile.waitForFunction(() => window.THREE && window.__game, null, { timeout: 30000 });
  await mobile.waitForFunction(() => window.__realAssetsReady === true, null, { timeout: 120000 });
  if (!(await mobile.locator('#menu').isVisible())) throw new Error('Mobile main menu is not visible.');
  const startButton = await mobile.locator('#go').boundingBox();
  if (!startButton || startButton.x < 0 || startButton.y < 0 ||
      startButton.x + startButton.width > 390 || startButton.y + startButton.height > 844) {
    throw new Error('Start button is outside the mobile viewport.');
  }
  await mobile.locator('#nick').fill('MobileTest');
  await mobile.locator('#go').evaluate(button => button.click());
  await mobile.waitForFunction(() => window.__game?.S?.state === 'play', null, { timeout: 20000 });
  if (!(await mobile.locator('#hud').isVisible())) throw new Error('Mobile HUD did not appear after starting.');
  if (errors.length) throw new Error('Browser JavaScript errors: ' + errors.join(' | '));

  console.log('PASS: desktop/mobile play flows, rigged human GLBs, diverse NPC bots, action-matched voices, six CC0 engine RPM loops with spatial channels, denser traffic, 3D landmarks and controls.');
} finally {
  await browser.close();
}
