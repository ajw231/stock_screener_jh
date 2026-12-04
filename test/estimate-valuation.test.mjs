import test from 'node:test';
import assert from 'node:assert/strict';
import {dashboard} from '../src/metrics.mjs';
import {renderPerBand} from '../public/per-band-model.mjs';
test('legacy estimate fields and future estimates are stripped from every dashboard',()=>{
  const s=dashboard({financials:[{year:2027,status:'estimate',eps:100}],forecasts:{rows:[1]},consensus:{rows:[2]},forward:{},historicalForwardPer:{},estimateValuation:{},estimatePerBand:{},estimatePbrBand:{},forecastGrowth:[]});
  for(const key of ['forecasts','consensus','forward','historicalForwardPer','estimateValuation','estimatePerBand','estimatePbrBand','forecastGrowth'])assert.equal(Object.hasOwn(s,key),false);
  assert.equal(s.financials.length,0);assert.equal(s.valuation.per,null);assert.equal(s.valuation.pbr,null);
  assert.doesNotMatch(renderPerBand({method:'annual_estimate',status:'ok',points:[{date:'2026-01-01',eps:10,values:[100]}]}),/<svg/);
});
