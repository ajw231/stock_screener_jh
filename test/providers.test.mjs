import test from 'node:test';
import assert from 'node:assert/strict';
import {normalizeKisEstimates,KisProvider} from '../src/providers/kis.mjs';
import {jsonRequest} from '../src/providers/http.mjs';
// Deliberately fabricated schema fixture: this is NOT an approved real KIS field mapping.
const raw={output1:[{estdate:'20261201'}],output2:[{data1:'100',data2:'120'},{data1:'10',data2:'15'}],output3:[],output4:[{dt:'202612'},{dt:'202712'}]};
const profile={verified:true,basis:'CFS',asOfField:'estdate',moneyMultiplier:1e8,columns:[{field:'data1',periodIndex:0,status:'estimate'},{field:'data2',periodIndex:1,status:'estimate'}],metrics:{revenue:{output:'output2',row:0},eps:{output:'output2',row:1}}};
test('KIS mapping gate never guesses the meaning of DATA columns',()=>{
  const result=normalizeKisEstimates(raw,null);
  assert.equal(result.status,'mapping_required');assert.deepEqual(result.rows,[]);assert.equal(result.forward12m,null);
  assert.equal(normalizeKisEstimates({output2:[],output3:[]},profile).status,'no_coverage');
});
test('verified mapping scales amounts, preserves per-share units and labels own estimates',()=>{
  const result=normalizeKisEstimates(raw,profile);
  assert.equal(result.asOf,'2026-12-01');assert.equal(result.rows[1].revenue,120e8);
  assert.equal(result.rows[1].eps,15);assert.equal(result.sourceKind,'broker_estimate');
  assert.equal(result.forward12m,null);
});
test('mapping rejects incomplete pages, invalid dates, duplicate years and missing rows',()=>{
  assert.throws(()=>normalizeKisEstimates({...raw,_continuation:'M'},profile),/연속/);
  assert.throws(()=>normalizeKisEstimates({...raw,output1:[{estdate:'20260231'}]},profile),/기준일/);
  assert.throws(()=>normalizeKisEstimates({...raw,output4:[{dt:'202612'},{dt:'202612'}]},profile),/중복/);
  assert.throws(()=>normalizeKisEstimates(raw,{...profile,metrics:{revenue:{output:'output2',row:5}}}),/구조/);
  assert.throws(()=>normalizeKisEstimates({...raw,output4:[{dt:'202603'},{dt:'202703'}]},profile),/12월/);
});
test('KIS token is shared within a process and only approved read-only endpoints are used',async()=>{
  const calls=[];
  const fetcher=async(url,opts)=>{calls.push({url:String(url),opts});return new Response(JSON.stringify(String(url).endsWith('tokenP')?{access_token:'test-token',expires_in:3600}:{rt_cd:'0',...raw}),{headers:{'Content-Type':'application/json'}});};
  const kis=new KisProvider({appKey:'local-test-key',appSecret:'local-test-secret',fetcher});
  await Promise.all([kis.estimates('005930'),kis.estimates('000660')]);
  assert.equal(calls.filter(c=>c.url.endsWith('tokenP')).length,1);
  const dataCalls=calls.filter(c=>!c.url.endsWith('tokenP'));
  assert.equal(dataCalls.length,2);
  for(const c of dataCalls){assert.equal(c.opts.headers.tr_id,'HHKST668300C0');assert.match(c.url,/estimate-perform\?SHT_CD=\d{6}$/);assert.ok(!c.opts.method || c.opts.method==='GET');}
});
test('network error messages do not reveal URLs or API keys',async()=>{
  await assert.rejects(jsonRequest('https://example.invalid/?key=secret',{},async()=>{throw new Error('secret');}),e=>!e.message.includes('secret'));
});
