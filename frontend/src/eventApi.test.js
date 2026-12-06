import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import { createDemoEvent, getJson } from './api.js';

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

const reply = (status, data) => ({ ok: status >= 200 && status < 300, status, json: async () => data });

test('event listing sends operator key and selects shared list route', async () => {
  let called;
  globalThis.fetch = async (url, options) => {
    called = { url, options };
    return reply(200, { events: [{ event_id: 'DEMO-001' }] });
  };
  const result = await getJson('/events', 'operator-a-test-key');
  assert.equal(called.url, '/api/v1/coordination/events');
  assert.equal(called.options.headers['X-Operator-Key'], 'operator-a-test-key');
  assert.equal(result.events[0].event_id, 'DEMO-001');
});

test('new event uses authenticated POST with no browser-created timestamp', async () => {
  let called;
  globalThis.fetch = async (url, options) => {
    called = { url, options };
    return reply(201, { event_id: 'DEMO-NEW123', event_version: 0 });
  };
  const created = await createDemoEvent('operator-b-test-key');
  assert.equal(called.url, '/api/v1/coordination/events');
  assert.equal(called.options.method, 'POST');
  assert.equal(called.options.headers['X-Operator-Key'], 'operator-b-test-key');
  assert.equal(called.options.body, undefined);
  assert.equal(created.event_id, 'DEMO-NEW123');
});

test('missing operator authorization surfaces HTTP status', async () => {
  globalThis.fetch = async () => reply(401, { detail: 'Invalid operator key' });
  await assert.rejects(createDemoEvent('wrong-key'), (e) => e.status === 401);
});

test('rerun archives the previous run using an authenticated versioned POST', async () => {
  let call;
  globalThis.fetch = async (url, options) => {
    call = {url, options};
    return reply(200, {event_id: 'DEMO-42', event_version: 7, run_number: 2});
  };
  const {rerunDemoEvent} = await import('./api.js');
  const result = await rerunDemoEvent('DEMO-42', 'operator-a-test-key', 6, 60);
  assert.equal(call.url, '/api/v1/coordination/events/DEMO-42/rerun');
  assert.equal(call.options.method, 'POST');
  assert.equal(call.options.headers['If-Match'], '6');
  assert.deepEqual(JSON.parse(call.options.body), {lead_minutes: 60});
  assert.equal(result.run_number, 2);
});

test('stale rerun version surfaces 409', async () => {
  globalThis.fetch = async () => reply(409, {detail: {message:'Event changed', current_version: 8}});
  const {rerunDemoEvent} = await import('./api.js');
  await assert.rejects(rerunDemoEvent('DEMO-42','key',6,60), e => e.status === 409);
});
