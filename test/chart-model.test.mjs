import test from 'node:test';
import assert from 'node:assert/strict';
import {amountUnit,niceScale,financialChart,companyLogo} from '../public/chart-model.mjs';

test('company amount unit uses billion won; annual sales above ten trillion switch all detail values',()=>{
  assert.equal(amountUnit({financials:[{revenue:10e12,frequency:'annual',status:'actual'}]}).divisor,1e9);
  assert.equal(amountUnit({financials:[{revenue:10e12+1,frequency:'annual',status:'actual'}]}).divisor,1e12);
  assert.equal(amountUnit({financials:[{revenue:300e12,frequency:'annual',status:'actual'},{revenue:75e12,frequency:'quarterly',status:'actual'}]}).label,'조원');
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
test('estimate rows are absent from financial charts',()=>{
  const rows=[{label:'25A',status:'actual',revenue:100e9,opm:10},{label:'26E',status:'estimate',revenue:120e9,opm:12},{label:'27E',status:'estimate',revenue:null,opm:null},{label:'28E',status:'estimate',revenue:0,opm:0}];
  const html=financialChart(rows,'revenue','opm',{id:'revenue',barName:'매출액',lineName:'이익률'});
  assert.doesNotMatch(html,/estimate|26E|27E|28E|pattern|stroke-dasharray/);
  assert.equal((html.match(/<rect data-status=/g)||[]).length,1);
  assert.doesNotMatch(html,/NaN|Infinity|undefined/);assert.match(html,/>십억원</);
});
test('unpublished revenues cannot change the actual company amount unit',()=>{
  assert.equal(amountUnit({financials:[{status:'actual',frequency:'annual',revenue:1e12}],forecasts:{rows:[{revenue:100e12}]}}).divisor,1e9);
});

test('logos use ticker images and never industry initials',()=>{
  assert.match(companyLogo({ticker:'003230',name:'삼양식품',sector:'통신'}),/Stock003230\.svg/);
  assert.doesNotMatch(companyLogo({ticker:'003230',name:'삼양식품',sector:'통신'}),/>통</);
  assert.doesNotMatch(companyLogo({ticker:'../bad'}),/<img/);
});
