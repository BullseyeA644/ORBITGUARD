import test from 'node:test';
import assert from 'node:assert/strict';
import { submitIntent, reviseIntent, withdrawIntent, requestJson } from './api.js';

async function usingFetch(fake, action) {
  const original = globalThis.fetch;
  globalThis.fetch = fake;
  try { await action(); } finally { globalThis.fetch = original; }
}

test('POST includes owning key and a serialized maneuver plan', async () => {
  await usingFetch(async (url, req) => {
    assert.equal(url,'/api/v1/coordination/events/DEMO-001/intents');
    assert.equal(req.method,'POST');
    assert.equal(req.headers['X-Operator-Key'],'a-local-key');
    assert.deepEqual(JSON.parse(req.body),{norad_id:10001,direction:'prograde',delta_v_m_s:0.1,planned_at_utc:'2026-11-08T11:00:00Z'});
    return {ok:true,status:201,json:async()=>({event_version:3})};
  },async()=> {
    const result=await submitIntent('DEMO-001','a-local-key',{norad_id:10001,direction:'prograde',delta_v_m_s:0.1,planned_at_utc:'2026-11-08T11:00:00Z'});
    assert.equal(result.event_version,3);
  });
});

test('PATCH and DELETE attach If-Match to reject stale event versions', async () => {
  const calls=[];
  await usingFetch(async (_, req) => {
    calls.push({method:req.method,ifMatch:req.headers['If-Match']});
    return {ok:true,status:200,json:async()=>({event_version:4})};
  },async()=> {
    await reviseIntent('DEMO-001','a1','a-local-key',3,{direction:'retrograde'});
    await withdrawIntent('DEMO-001','a1','a-local-key',4);
  });
  assert.deepEqual(calls,[{method:'PATCH',ifMatch:'3'},{method:'DELETE',ifMatch:'4'}]);
});

test('HTTP 409 exposes current version and avoids swallowing conflicts', async () => {
  await usingFetch(async()=>({ok:false,status:409,json:async()=>({detail:{message:'Event changed.',current_version:7}})}),async()=>{
    await assert.rejects(
      ()=>reviseIntent('DEMO-001','a1','a-key',4,{delta_v_m_s:0.2}),
      (err)=>err.status === 409 && err.currentVersion === 7 && /Event changed/.test(err.message),
    );
  });
});

test('HTTP validation failures expose response message', async () => {
  await usingFetch(async()=>({ok:false,status:422,json:async()=>({detail:'Maneuver time must be in the future'})}),async()=>{
    await assert.rejects(
      ()=>requestJson('/events/DEMO-001/intents','a-key',{method:'POST',body:{}}),
      (err)=>err.status === 422 && /future/.test(err.message),
    );
  });
});
