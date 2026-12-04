import test from 'node:test';
import assert from 'node:assert/strict';
import {estimateValuation} from '../src/estimate-valuation.mjs';
import {renderPerBand} from '../public/per-band-model.mjs';
const row=(year,eps,bps,extra={})=>({year,eps,bps,basis:null,currency:'KRW',status:'estimate',...extra});
const bundle=(rows)=>({company:{basis:'CFS'},quote:{price:100000,asOf:'2026-12-04'},forecasts:{observedAt:'2026-12-04T01:00:00Z',rows}});
test('annual forward PER and PBR use explicit estimate EPS/BPS without manufacturing 12m history',()=>{
  const result=estimateValuation(bundle([row(2026,4000,20000),row(2027,5000,25000),row(2028,6000,30000)]));
  assert.equal(result.estimateValuation.year,2027);assert.equal(result.estimateValuation.per,20);assert.equal(result.estimateValuation.pbr,4);
  assert.equal(result.estimatePerBand.method,'annual_estimate');assert.deepEqual(result.estimatePbrBand.points[1].values,[12500,25000,37500,50000,75000]);
  const html=renderPerBand(result.estimatePbrBand);assert.match(html,/stroke-dasharray="6 4"/);assert.match(html,/2027E/);assert.match(html,/현재 주가 기준선/);assert.doesNotMatch(html,/NaN|undefined/);
});
test('no estimates, nonpositive EPS/BPS, conflicting years, wrong currency/basis do not create fake bands',()=>{
  for(const rows of [[],[row(2027,-10,0)],[row(2027,100,200,{currency:'USD'})],[row(2027,100,200,{basis:'OFS'})],[row(2027,100,200),row(2027,200,300)]]){
    const result=estimateValuation(bundle(rows));assert.equal(result.estimatePerBand.status,'unavailable');assert.equal(result.estimatePbrBand.status,'unavailable');
  }
});
test('price missing does not hide valid projected reference prices; stale years are excluded',()=>{
  const input=bundle([row(2025,3000,20000),row(2027,5000,25000)]);input.quote=null;
  const result=estimateValuation(input);assert.equal(result.estimateValuation.per,null);assert.equal(result.estimatePerBand.status,'ok');assert.equal(result.estimatePerBand.points.length,1);
  assert.doesNotMatch(renderPerBand(result.estimatePerBand),/data-series="현재 주가 기준선"/);
});
