import test from 'node:test';
import assert from 'node:assert/strict';
import {actualValuation} from '../src/actual-valuation.mjs';

const annual = (year,eps,extra={}) => ({year,eps,status:'actual',frequency:'annual',currency:'KRW',basis:'CFS',fiscalMonth:12,periodEnd:`${year}-12-31`,...extra});
const price = (date,close,extra={}) => ({date,close,...extra});

test('annual actual EPS yields genuine price-multiple curves, current year uses the last actual year',()=>{
  const result = actualValuation({financials:[annual(2024,100),annual(2025,200)],prices:[price('2024-06-28',1200),price('2025-06-30',2500),price('2026-06-30',3000)],quote:{price:3200,asOf:'2026-07-01'}});
  assert.equal(result.valuation.per,16);
  assert.equal(result.valuation.year,2025);
  assert.equal(result.perBand.method,'annual_actual');
  assert.deepEqual(result.perBand.points.map(row=>row.year),[2024,2025,2025]);
  assert.deepEqual(result.perBand.points[0].values,[500,1000,1500,2000,2500]);
  assert.deepEqual(result.perBand.points[2].values,[1000,2000,3000,4000,5000]);
  assert.match(result.perBand.note,/사후 확정/);
  assert.equal(result.perBand.adjustmentVerified,false);
});

test('forecasts never become actual EPS and loss years remain gaps without using older profitable EPS',()=>{
  const result = actualValuation({financials:[annual(2023,100),annual(2024,-20),annual(2025,0),annual(2026,500,{status:'estimate'})],prices:[price('2024-06-28',1000),price('2025-06-30',1200),price('2026-06-30',1500)]});
  assert.equal(result.valuation.per,null);
  assert.equal(result.valuation.year,2025);
  assert.match(result.valuation.reason,/0 이하/);
  assert.ok(result.perBand.points.every(row=>row.values.every(value=>value===null)));
});

test('older missing years are gaps and prices are clipped to a five-year window',()=>{
  const result = actualValuation({financials:[annual(2020,80),annual(2022,100),annual(2025,200)],prices:[price('2020-12-01',500),price('2021-01-04',700),price('2022-01-04',800),price('2023-01-04',900),price('2026-12-02',2000)]},{asOf:'2026-12-02'});
  assert.deepEqual(result.perBand.points.map(row=>row.date),['2022-01-04','2023-01-04','2026-12-02']);
  assert.deepEqual(result.perBand.points[1].values,[null,null,null,null,null]);
});

test('daily close replaces a stale or missing quote, never a zero price',()=>{
  const bundle={financials:[annual(2025,100)],prices:[price('2026-11-30',1500),price('2026-12-01',0)],quote:{price:1000,asOf:'2026-10-30'}};
  assert.equal(actualValuation(bundle).valuation.per,15);
  assert.equal(actualValuation({...bundle,quote:{price:null}}).valuation.asOf,'2026-11-30');
  const received = actualValuation({...bundle,quote:{price:1600,observedAt:'2026-12-02T01:00:00Z'}}).valuation;
  assert.equal(received.per,16);
  assert.equal(received.asOf,null);
  assert.equal(received.observedAt,'2026-12-02T01:00:00Z');
});

test('explicit price/EPS adjustment mismatch and unresolved splits suppress unsafe comparisons',()=>{
  const bundle={financials:[annual(2025,100,{epsShareBasis:'raw'})],prices:[price('2026-06-30',1200,{priceBasis:'adjusted'})],quote:{price:1200,asOf:'2026-06-30',priceBasis:'adjusted'}};
  assert.equal(actualValuation(bundle).valuation.per,null);
  assert.equal(actualValuation(bundle).perBand.status,'unavailable');
  const split={financials:[annual(2025,100)],prices:[price('2026-06-30',600)],corporateActions:[{date:'2026-03-01',type:'split',adjusted:false}]};
  assert.equal(actualValuation(split).valuation.per,null);
  assert.equal(actualValuation(split).perBand.points[0].values[0],null);
});

test('matched adjusted inputs are marked verified while foreign currency and wrong accounting basis are excluded',()=>{
  const bundle={company:{basis:'CFS'},financials:[annual(2025,100,{epsShareBasis:'adjusted'}),annual(2025,200,{basis:'OFS'}),annual(2025,300,{currency:'USD'})],prices:[price('2026-06-30',1200,{priceBasis:'adjusted'})]};
  const result=actualValuation(bundle);
  assert.equal(result.valuation.per,12);
  assert.equal(result.perBand.adjustmentVerified,true);
});

test('non-December current annual PER is allowed but calendar-year band mapping is withheld',()=>{
  const result=actualValuation({financials:[annual(2025,100,{fiscalMonth:3,periodEnd:'2025-03-31'})],prices:[price('2026-01-05',1200)]});
  assert.equal(result.valuation.per,12);
  assert.equal(result.perBand.status,'unavailable');
  assert.match(result.perBand.reason,/12월 결산/);
});

test('ambiguous duplicate EPS and price observations are never selected by input order',()=>{
  const bundle={financials:[annual(2025,100),annual(2025,200)],prices:[price('2026-06-30',1200)]};
  assert.equal(actualValuation(bundle).valuation.per,null);
  const duplicatePrices=actualValuation({financials:[annual(2025,100)],prices:[price('2026-06-30',1200),price('2026-06-30',1300)]});
  assert.equal(duplicatePrices.perBand.points.length,0);
});

test('newer explicitly dated restatement supersedes the previous annual EPS',()=>{
  const result=actualValuation({financials:[annual(2025,100,{asOf:'2026-03-10'}),annual(2025,110,{asOf:'2026-04-10'})],prices:[price('2026-06-30',1210)]});
  assert.equal(result.valuation.per,11);
});

test('explicit cutoff excludes future quote, future price and future annual actuals',()=>{
  const result=actualValuation({financials:[annual(2025,100),annual(2026,200)],prices:[price('2026-06-30',1200),price('2027-01-04',3000)],quote:{price:4000,asOf:'2027-02-01'}},{asOf:'2026-07-01'});
  assert.equal(result.valuation.per,12);
  assert.equal(result.valuation.asOf,'2026-06-30');
  assert.equal(result.valuation.year,2025);
  assert.deepEqual(result.perBand.points.map(row=>row.date),['2026-06-30']);
});
