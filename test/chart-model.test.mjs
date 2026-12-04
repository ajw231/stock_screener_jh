import test from 'node:test';
import assert from 'node:assert/strict';
import {amountUnit,niceScale,financialChart,companyLogo} from '../public/chart-model.mjs';
import {outlookDisplayRows,annualDisplayRows} from '../public/forecast-model.mjs';

test('company amount unit uses billion won; annual sales above ten trillion switch all detail values',()=>{
  assert.equal(amountUnit({financials:[{revenue:10e12,frequency:'annual'}]}).divisor,1e9);
  assert.equal(amountUnit({financials:[{revenue:10e12+1,frequency:'annual'}]}).divisor,1e12);
  assert.equal(amountUnit({financials:[{revenue:300e12,frequency:'annual'},{revenue:75e12,frequency:'quarterly'}]}).label,'조원');
});
test('independent nice axes enclose large, negative, tiny and constant observations',()=>{
  for(const values of [[195.25321,190],[126.9,110],[-22,40],[.01,.03],[0,0],[-.02,-.01]]){
    const scale=niceScale(values);
    assert.ok(scale.min<=Math.min(...values));assert.ok(scale.max>=Math.max(...values));
    assert.ok(scale.max>scale.min);assert.ok(scale.ticks.length<=7);
    assert.ok(scale.ticks.every(Number.isFinite));
  }
  assert.deepEqual(niceScale([126.9]).ticks,[0,50,100,150]);
  assert.deepEqual(niceScale([195.25321]).ticks,[0,50,100,150,200]);
  assert.ok(niceScale([18.3]).ticks.every(value=>value%10===0));
  assert.ok(niceScale([90]).ticks.every(value=>value%10===0));
});
test('estimates are hatched, actual-estimate joins dashed, missing lines stay gaps',()=>{
  const rows=[{label:'25A',status:'actual',revenue:100e9,opm:10},{label:'26E',status:'estimate',revenue:120e9,opm:12},{label:'27E',status:'estimate',revenue:null,opm:null},{label:'28E',status:'estimate',revenue:0,opm:0}];
  const html=financialChart(rows,'revenue','opm',{id:'revenue',barName:'매출액',lineName:'이익률'});
  assert.match(html,/fill="url\(#estimate-revenue\)"/);assert.match(html,/stroke-dasharray="5 4"/);
  assert.equal((html.match(/<path data-status=/g)||[]).length,1);
  assert.doesNotMatch(html,/NaN|Infinity|undefined/);assert.match(html,/>십억원</);
});
test('unknown-basis forecasts get their own chart instead of disappearing or joining DART',()=>{
  const s={company:{basis:'CFS'},financials:[{year:2025,status:'actual',frequency:'annual',currency:'KRW',basis:'CFS',revenue:100e9}],forecasts:{rows:[{year:2025,status:'actual',currency:'KRW',basis:null,revenue:99e9},{year:2026,status:'estimate',currency:'KRW',basis:null,revenue:110e9}]}};
  assert.equal(annualDisplayRows(s).length,1);assert.equal(outlookDisplayRows(s).length,2);
  assert.ok(outlookDisplayRows(s)[1].revenueYoy>11);
});
test('logos use ticker images and never industry initials',()=>{
  assert.match(companyLogo({ticker:'003230',name:'삼양식품',sector:'통신'}),/Stock003230\.svg/);
  assert.doesNotMatch(companyLogo({ticker:'003230',name:'삼양식품',sector:'통신'}),/>통</);
  assert.doesNotMatch(companyLogo({ticker:'../bad'}),/<img/);
});
