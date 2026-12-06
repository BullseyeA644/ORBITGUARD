import test from 'node:test';
import assert from 'node:assert/strict';
import { suggestedPresetBurn } from './presentationPresetBurn.js';
const epoch = '2026-11-12T19:30:00Z';
const event={scenario:{scenario_type:'coordination_tradeoff_v1'},evaluation_start_utc:epoch,evaluation_end_utc:'2026-11-12T19:45:00Z'};
test('coordination tradeoff prefill is future and in the fixed window',()=>{
 const result=suggestedPresetBurn(event,Date.parse('2026-11-12T19:00:00Z'));
 assert.deepEqual(result,{direction:'radial_out',deltaV:'0.5',plannedUtc:'2026-11-12T19:34:00.000Z'});
});
test('no prefill on other scenarios or expired simulation',()=>{
 assert.equal(suggestedPresetBurn({...event,scenario:{scenario_type:'same_track_closing_v1'}},Date.parse('2026-11-12T19:00:00Z')),null);
 assert.equal(suggestedPresetBurn(event,Date.parse('2026-11-12T19:36:00Z')),null);
});
