import test from 'node:test';
import assert from 'node:assert/strict';
import {actualValuation} from '../src/actual-valuation.mjs';
test('PBR stays available for loss-making companies and never reuses an older positive denominator',()=>{
  const b={financials:[annual(2024,100,{bps:1000}),annual(2025,-20,{bps:1200})],
    prices:[price('2025-06-30',1800),price('2026-06-30',2400)]};
  const r=actualValuation(b);
  assert.equal(r.valuation.per,null);assert.equal(r.valuation.pbr,2);
  assert.equal(r.perBand.status,'unavailable');assert.equal(r.pbrBand.status,'ok');
  assert.equal(r.pbrBand.points[0].ratio,1.5);
  b.financials[1].bps=-1;
  assert.equal(actualValuation(b).valuation.pbr,null);
  b.financials[1].bps=null;
  assert.equal(actualValuation(b).valuation.pbr,null);
});

test('historical position uses only valid prior observations and needs at least twelve months',()=>{
  const prices=Array.from({length:12},(_,i)=>price('2025-'+String(i+1).padStart(2,'0')+'-28',(i+1)*100));
  const r=actualValuation({financials:[annual(2025,100,{bps:1000})],prices,quote:{price:650,asOf:'2026-01-05'}});
  assert.equal(r.perBand.percentile,50);assert.equal(r.pbrBand.percentile,50);
  assert.equal(r.perBand.sampleCount,12);
  assert.equal(r.valuation.pbr,.65);
  assert.equal(actualValuation({financials:[annual(2025,100,{bps:1000})],prices:prices.slice(1),quote:{price:650,asOf:'2026-01-05'}}).perBand.percentile,null);
});

test('current year missing annual data is a gap instead of carrying arbitrary old EPS forward',()=>{
  const r=actualValuation({financials:[annual(2021,100,{bps:1000})],prices:[price('2026-07-31',1500)]});
  assert.equal(r.perBand.points[0].ratio,null);
  assert.equal(r.pbrBand.points[0].ratio,null);
});

test('BPS adjustment mismatches are checked independently of EPS',()=>{
  const r=actualValuation({financials:[annual(2025,100,{epsShareBasis:'adjusted',bps:1000,bpsShareBasis:'raw'})],
    prices:[price('2026-01-30',1500,{priceBasis:'adjusted'})]});
  assert.equal(r.valuation.per,15);assert.equal(r.valuation.pbr,null);
});

test('an explicitly labelled valuation basis never mixes consolidated and separate annual denominators',()=>{
  const r=actualValuation({company:{basis:'CFS'},valuationBasis:'OFS',
    valuationActuals:[annual(2025,100,{bps:1000,basis:'OFS'}),annual(2025,200,{bps:9000,basis:'CFS'})],
    prices:[price('2026-01-30',1500)]});
  assert.equal(r.valuation.per,15);assert.equal(r.valuation.pbr,1.5);
  assert.equal(r.perBand.basis,'OFS');assert.equal(r.pbrBand.basis,'OFS');
});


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

test('older missing years are gaps and prices start in January 2021',()=>{
  const result = actualValuation({financials:[annual(2020,80),annual(2022,100),annual(2025,200)],prices:[price('2020-12-01',500),price('2021-01-04',700),price('2022-01-04',800),price('2023-01-04',900),price('2026-12-02',2000)]},{asOf:'2026-12-02'});
  assert.deepEqual(result.perBand.points.map(row=>row.date),['2021-01-04','2022-01-04','2023-01-04','2026-12-02']);
  assert.deepEqual(result.perBand.points[2].values,[null,null,null,null,null]);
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

test('non-December years use the actual fiscal year end month',()=>{
  const result=actualValuation({financials:[annual(2025,100,{fiscalMonth:3,periodEnd:'2025-03-31'})],prices:[price('2026-01-05',1200)]});
  assert.equal(result.valuation.per,12);
  assert.equal(result.perBand.status,'ok');
  assert.equal(result.perBand.points[0].year,2025);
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
