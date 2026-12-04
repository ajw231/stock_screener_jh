import test from 'node:test';
import assert from 'node:assert/strict';
import {renderPerBand} from '../public/per-band-model.mjs';
const band={status:'ok',method:'annual_actual',metric:'eps',multiples:[5,10],from:'2021-01-01',to:'2026-12-05',points:[
 {date:'2024-01-31',price:6000,eps:1000,ratio:6,values:[5000,10000]},
 {date:'2024-02-29',price:8000,eps:1000,ratio:8,values:[5000,10000]},
 {date:'2024-03-29',price:12000,eps:1500,ratio:8,values:[7500,15000]}
]};
test('price band shows price and separate EPS multiple curves; ratio view shows the multiple',()=>{
  const price=renderPerBand(band,{view:'band'}),ratio=renderPerBand(band);
  assert.equal((price.match(/<polyline /g)||[]).length,3);
  assert.match(price,/data-series="주가"/);assert.match(price,/data-series="5배"/);
  assert.match(ratio,/data-series="PER"/);assert.doesNotMatch(ratio,/data-series="주가"/);
  for(const html of [price,ratio]){assert.match(html,/2021/);assert.doesNotMatch(html,/NaN|Infinity|undefined/);}
});
test('negative EPS and missing months break chart lines, including stale incoming band values',()=>{
  const input=structuredClone(band);
  input.points[1].eps=-10;
  const html=renderPerBand(input,{view:'band'});
  assert.equal((html.match(/<polyline data-series="5배"/g)||[]).length,0);
  input.points[1].date='2025-08-01';input.points[2].date='2026-08-01';
  assert.doesNotMatch(renderPerBand(input),/<polyline/);
});
test('BPS chart is independent of EPS and errors are escaped',()=>{
  const b={...band,metric:'bps',points:band.points.map(r=>({...r,bps:2000,eps:-1,ratio:r.price/2000}))};
  assert.match(renderPerBand(b),/data-series="PBR"/);
  const html=renderPerBand({status:'unavailable',reason:'<script>bad</script>'});
  assert.doesNotMatch(html,/<svg|<script>/);assert.match(html,/&lt;script&gt;/);
});
