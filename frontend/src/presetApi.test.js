import test, { afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createPresetEvent, getJson } from './api.js';
const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });
const reply = (status, payload) => ({ok: status >= 200 && status < 300, status, json: async () => payload});

test('presets are fetched with operator authentication', async () => {
  let sent;
  globalThis.fetch = async (url, options) => {sent={url,options};return reply(200,{count:3,presets:[]});};
  assert.equal((await getJson('/presentation-presets', 'AKEY')).count, 3);
  assert.equal(sent.url, '/api/v1/coordination/presentation-presets');
  assert.equal(sent.options.headers['X-Operator-Key'], 'AKEY');
});

test('creating selected preset submits only ID, lead and auth key', async () => {
  let sent;
  globalThis.fetch = async (url, options) => {sent={url,options};return reply(201,{event_id:'DEMO-PRESET',scenario_type:'same_track_closing_v1'});};
  assert.equal((await createPresetEvent('operator-key','closing_track',30)).event_id,'DEMO-PRESET');
  assert.equal(sent.url,'/api/v1/coordination/events/presets/closing_track');
  assert.equal(sent.options.method,'POST');
  assert.deepEqual(JSON.parse(sent.options.body),{epoch_lead_minutes:30});
  assert.equal(sent.options.headers['X-Operator-Key'],'operator-key');
});

test('unknown preset and missing auth do not result in created event', async () => {
  globalThis.fetch=async()=>reply(404,{detail:'Unknown presentation preset'});
  await assert.rejects(createPresetEvent('key','not_present',30),err=>err.status===404);
  globalThis.fetch=async()=>reply(401,{detail:'API key required'});
  await assert.rejects(createPresetEvent('wrong','closing_track',30),err=>err.status===401);
});

test('malformed preset identifiers are rejected before network', async () => {
  assert.throws(()=>createPresetEvent('key','../other',30),/Invalid preset/);
});
