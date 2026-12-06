import test from 'node:test';
import assert from 'node:assert/strict';
import { realSgp4Summary, realSgp4Pairs, readableRealSgp4Distance, readableRealSgp4Time } from './realSgp4View.js';
const fixture = { mode:'real_gp_sgp4_screening', objects_propagated:3, pairs_screened:3,
  flagged_pair_count:1, window_edge_pair_count:1, old_element_epoch_objects:1, cache_status:'cached',
  pair_results:[
    {minimum_sampled_separation_m:3000,window_edge_minimum:true,flagged_for_review:false},
    {minimum_sampled_separation_m:20,window_edge_minimum:false,flagged_for_review:true},
  ], position_states:[]};
test('rejects synthetic and missing data',()=>{assert.equal(realSgp4Summary({mode:'synthetic_demo',pair_results:[]}),null);});
test('counts real objects and pairs correctly',()=>{assert.equal(realSgp4Summary(fixture).pairs,3);assert.equal(realSgp4Summary(fixture).aged,1);});
test('nearest sorts by separation',()=>{assert.equal(realSgp4Pairs(fixture)[0].minimum_sampled_separation_m,20);});
test('flag filter works',()=>{assert.equal(realSgp4Pairs(fixture,'flagged').length,1);});
test('window edge filter works',()=>{assert.equal(realSgp4Pairs(fixture,'edge').length,1);});
test('distance displays in m or km',()=>{assert.equal(readableRealSgp4Distance(20),'20.00 m');assert.equal(readableRealSgp4Distance(3000),'3.000 km');});
test('bad date does not throw',()=>{assert.equal(readableRealSgp4Time('bad'),'—');});
