import test, { afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createPairEvent, getJson } from './api.js';

const previousFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = previousFetch; });
const reply = (status, data) => ({ok: status >= 200 && status < 300,status,json:async()=>data});

test('create pair POST uses selected object IDs, epoch lead and owner API key',async()=>{
  let sent;
  globalThis.fetch=async (url,options) => {sent={url,options};return reply(201,{event_id:'DEMO-A2B2',event_version:0,object_a_norad_id:10003,object_b_norad_id:10005});};
  const response=await createPairEvent('operator-a-key',10003,10005,30);
  assert.equal(sent.url,'/api/v1/coordination/events/pairs');
  assert.equal(sent.options.method,'POST');
  assert.equal(sent.options.headers['X-Operator-Key'],'operator-a-key');
  assert.deepEqual(JSON.parse(sent.options.body),{object_a_norad_id:10003,object_b_norad_id:10005,epoch_lead_minutes:30});
  assert.equal(response.event_id,'DEMO-A2B2');
});

test('returned event list contains pair IDs needed for correct selection label',async()=>{
  globalThis.fetch=async()=>reply(200,{events:[{event_id:'DEMO-A2B2',object_a_norad_id:10003,object_b_norad_id:10005,version:0}]});
  const result=await getJson('/events','operator-b-key');
  assert.equal(result.events[0].object_b_norad_id,10005);
});

test('invalid pair response is surfaced, never treated as success', async()=>{
  globalThis.fetch=async()=>reply(422,{detail:'Choose one Operator A satellite and one Operator B satellite'});
  await assert.rejects(createPairEvent('key',10003,90001,30),err=>err.status===422 && /Choose one/.test(err.message));
});

test('missing authorization is surfaced as 401', async()=>{
  globalThis.fetch=async()=>reply(401,{detail:'API key required'});
  await assert.rejects(createPairEvent('bad',10003,10005,30),err=>err.status===401);
});
