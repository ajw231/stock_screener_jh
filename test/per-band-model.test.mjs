import test from 'node:test';
import assert from 'node:assert/strict';
import {renderPerBand} from '../public/per-band-model.mjs';

test('annual actual PER chart renders price and distinct EPS multiple curves',()=>{
  const html=renderPerBand({status:'ok',method:'annual_actual',multiples:[5,10],points:[
    {date:'2024-01-31',price:6000,eps:1000,values:[5000,10000]},
    {date:'2024-12-31',price:8000,eps:1000,values:[5000,10000]},
    {date:'2025-12-31',price:12000,eps:1500,values:[7500,15000]}
  ]});
  assert.equal((html.match(/<polyline /g)||[]).length,3);
  assert.match(html,/data-series="주가"/);
  assert.match(html,/data-series="5배"/);
  assert.match(html,/data-series="10배"/);
  assert.doesNotMatch(html,/NaN|Infinity|undefined/);
});

test('negative or missing EPS makes a gap even when an input has stale band prices',()=>{
  const html=renderPerBand({status:'ok',method:'annual_actual',multiples:[10],points:[
    {date:'2021-12-31',price:100,eps:10,values:[100]},
    {date:'2022-12-31',price:110,eps:-10,values:[100]},
    {date:'2023-12-31',price:120,eps:20,values:[200]},
    {date:'2024-12-31',price:140,eps:20,values:[200]}
  ]});
  assert.equal((html.match(/<polyline data-series="10배"/g)||[]).length,1);
  assert.equal((html.match(/<circle data-series="10배"/g)||[]).length,1);
  assert.match(html,/data-series="주가"/);
});

test('unavailable data never creates a fake series and its message is escaped',()=>{
  const html=renderPerBand({status:'unavailable',reason:'<script>not a number</script>'});
  assert.doesNotMatch(html,/<svg|<script>/);
  assert.match(html,/&lt;script&gt;/);
  assert.doesNotMatch(renderPerBand({status:'ok',method:'annual_actual',multiples:[10],points:[{date:'bad',eps:10,values:[100]}]}),/<svg/);
});
