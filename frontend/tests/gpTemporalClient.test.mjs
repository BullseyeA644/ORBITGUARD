import test from 'node:test';
import assert from 'node:assert/strict';
import {BASE_URL, requestTemporalGp, metric} from '../src/gpTemporalClient.mjs';
const json = (data, ok = true, status = 200) => ({ok, status, headers:{get:()=> 'application/json'}, json: async()=>data});

test('fixed same-origin capture URL and credentials', async () => {
  let request;
  const data = await requestTemporalGp({action:'capture',apiKey:'key',fetchImpl:async(...args)=>{request=args;return json({new_element_solutions:3});}});
  assert.equal(request[0], `${BASE_URL}/capture`);
  assert.equal(request[1].method,'POST');
  assert.equal(request[1].headers['X-Operator-Key'],'key');
  assert.equal(request[1].body,undefined);
  assert.equal(data.new_element_solutions,3);
});
test('report is read only',async()=>{
  let args; await requestTemporalGp({action:'report',apiKey:'a',fetchImpl:async(...a)=>{args=a;return json({schema_version:'orbitguard_gp_temporal_consistency_v1',records:[]});}});
  assert.equal(args[1].method,'GET');
});
test('benchmark response explicitly required',async()=>{
  const result=await requestTemporalGp({action:'benchmark',apiKey:'a',fetchImpl:async()=>json({benchmark:'controlled_feature_perturbation_only',rules:{},isolation_forest:{}})});
  assert.equal(result.benchmark,'controlled_feature_perturbation_only');
});
test('no API key blocks call before fetch',async()=>{
  await assert.rejects(requestTemporalGp({action:'report',apiKey:'  ',fetchImpl:()=>{throw Error('should not fetch');}}),/Connect/);
});
test('arbitrary actions and URLs are not accepted',async()=>{
  await assert.rejects(requestTemporalGp({action:'https://evil.example',apiKey:'a'}),/Unsupported/);
});
test('authentication errors are clear',async()=>{
  await assert.rejects(requestTemporalGp({action:'report',apiKey:'a',fetchImpl:async()=>json({detail:'no'},false,401)}),/not authorized/);
});
test('non JSON rejected',async()=>{
  await assert.rejects(requestTemporalGp({action:'capture',apiKey:'a',fetchImpl:async()=>({ok:true,headers:{get:()=> 'text/html'}})}),/Expected JSON/);
});
test('unexpected schema rejected',async()=>{
  await assert.rejects(requestTemporalGp({action:'report',apiKey:'a',fetchImpl:async()=>json({records:[]})}),/Invalid report/);
});
test('metric does not invent a number',()=>{
  assert.equal(metric(null),'Unavailable');assert.equal(metric(Infinity),'Unavailable');assert.equal(metric(2.345,1),'2.3');
});
