import test from 'node:test';
import assert from 'node:assert/strict';
import {realGpSummary, filteredRealGpRecords, epochStatusText, readableGpTime} from './realGpCatalogView.js';
const fake = {
  mode:'real_gp_catalog_only', provider:'CelesTrak', fetched_at_utc:'2026-11-12T10:00:00+00:00',
  cache_status:'stale_after_error', response_sha256:'abc', records:[
    {norad_id:48274,name:'Space Station BETA',element_epoch_utc:'2026-11-09T01:00:00Z',element_epoch_category:'epoch_older_than_48h'},
    {norad_id:25544,name:'ISS Alpha',element_epoch_utc:'2026-11-12T07:00:00Z',element_epoch_category:'epoch_within_48h'},
  ],
};
test('real catalogue summary reports stale provider result, not fresh', () => {
  const x=realGpSummary(fake); assert.equal(x.total,2); assert.equal(x.aged,1); assert.equal(x.hasStaleWarning,true);
});
test('synthetic event analysis is never accepted as real GP data', () => {
  assert.equal(realGpSummary({mode:'synthetic',records:fake.records}),null);
});
test('search by NORAD, case-insensitive name, and no query', () => {
  assert.deepEqual(filteredRealGpRecords(fake).map(x=>x.norad_id),[25544,48274]);
  assert.equal(filteredRealGpRecords(fake,'48274').length,1);
  assert.equal(filteredRealGpRecords(fake,'iss').length,1);
  assert.equal(filteredRealGpRecords(fake,'not there').length,0);
});
test('invalid raw records not presented as valid', () => {
  const broken={...fake,records:[...fake.records,{name:'Missing ID', element_epoch_utc:'x'}]};
  assert.equal(filteredRealGpRecords(broken).length,2);
});
test('epoch age labels are descriptive', () => {
  assert.match(epochStatusText('epoch_older_than_48h'),/48h/);
  assert.equal(epochStatusText('unknown'),'Epoch unknown');
});
test('missing dates are unknown', () => { assert.equal(readableGpTime(null),'Unknown'); });
