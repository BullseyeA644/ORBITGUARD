import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ownedActiveIntents, toLocalInput, suggestedBurnLocal,
  validatePlan, hasMeaningfulChange, versionConflictMessage, getWindowStatus,
} from './intentPlanning.js';

const NOW = new Date('2026-11-08T10:00:00Z');
const WINDOW = { evaluation_start_utc:'2026-11-08T10:01:00Z', evaluation_end_utc:'2026-11-08T11:00:00Z' };

function draftFor(utc) { return {direction:'prograde', deltaV:'0.2', plannedLocal:toLocalInput(utc)}; }

test('owners only edit their own active satellite intent', () => {
  const intents = [
    {intent_id:'a1',operator_id:'operator_a',norad_id:10001,status:'planned'},
    {intent_id:'b1',operator_id:'operator_b',norad_id:10002,status:'planned'},
    {intent_id:'a2',operator_id:'operator_a',norad_id:10001,status:'withdrawn'},
  ];
  assert.deepEqual(ownedActiveIntents(intents,'operator_a',10001).map(x=>x.intent_id), ['a1']);
  assert.deepEqual(ownedActiveIntents(intents,'operator_b',10001), []);
});

test('datetime-local is converted to UTC and accepted inside the fixed window', () => {
  const valid = validatePlan(draftFor('2026-11-08T10:30:00Z'), WINDOW, NOW);
  assert.equal(valid.valid, true);
  assert.equal(valid.withinWindow, true);
  assert.equal(valid.plannedAtUTC, '2026-11-08T10:30:00.000Z');
});

test('reject past, zero, invalid, excessive delta-v and missing time', () => {
  for (const bad of [
    {...draftFor('2026-11-08T09:59:00Z')},
    {...draftFor('2026-11-08T10:30:00Z'),deltaV:'0'},
    {...draftFor('2026-11-08T10:30:00Z'),deltaV:'11'},
    {...draftFor('2026-11-08T10:30:00Z'),direction:'invalid'},
    {...draftFor('2026-11-08T10:30:00Z'),plannedLocal:''},
  ]) assert.equal(validatePlan(bad,WINDOW,NOW).valid,false);
});

test('future maneuver outside fixed window is flagged as unevaluable', () => {
  const valid = validatePlan(draftFor('2026-11-08T13:30:00Z'), WINDOW, NOW);
  assert.equal(valid.valid,true);
  assert.equal(valid.withinWindow,false);
  assert.equal(valid.windowKnown,true);
});

test('unchanged revision rejected; suggested time respects window if open', () => {
  const draft = draftFor('2026-11-08T10:30:00Z');
  const valid = validatePlan(draft,WINDOW,NOW);
  const active={direction:'prograde', delta_v_m_s:0.2, planned_at_utc:'2026-11-08T10:30:12Z'};
  assert.equal(hasMeaningfulChange(draft,active,valid),false);
  assert.equal(hasMeaningfulChange({...draft,direction:'retrograde'},active,valid),true);
  assert.equal(suggestedBurnLocal(WINDOW,NOW),toLocalInput('2026-11-08T10:10:00Z'));
});

test('409 messages prompt refresh rather than silently overwrite', () => {
  assert.match(versionConflictMessage({status:409}),/latest version/);
  assert.match(versionConflictMessage({status:403}),/Access denied/);
});

// Step 30: the UI must offer a feasible burn or request a fresh event.
test('expired event has no suggested time; a fresh event is required', () => {
  const expired = { evaluation_start_utc:'2026-11-07T10:00:00Z', evaluation_end_utc:'2026-11-07T10:15:00Z' };
  assert.equal(suggestedBurnLocal(expired, NOW), '');
  assert.equal(getWindowStatus(expired, NOW).expired, true);
  assert.equal(getWindowStatus(expired, NOW).hasValidFutureBurn, false);
});

test('closing window falls back from 10 minutes to a valid earlier burn', () => {
  const closing = { evaluation_start_utc:'2026-11-08T09:55:00Z', evaluation_end_utc:'2026-11-08T10:06:00Z' };
  const proposed = suggestedBurnLocal(closing, NOW);
  assert.equal(proposed, toLocalInput('2026-11-08T10:02:00Z'));
  const checked = validatePlan({ direction:'prograde', deltaV:'0.1', plannedLocal:proposed }, closing, NOW);
  assert.equal(checked.valid, true);
  assert.equal(checked.withinWindow, true);
});

test('a window too close to the present cannot offer a safe input time', () => {
  const closing = { evaluation_start_utc:'2026-11-08T09:55:00Z', evaluation_end_utc:'2026-11-08T10:01:00Z' };
  assert.equal(suggestedBurnLocal(closing, NOW), '');
  assert.equal(getWindowStatus(closing, NOW).hasValidFutureBurn, false);
});
