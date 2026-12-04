import test from 'node:test';
import assert from 'node:assert/strict';
import {simpleSector,conciseProfile} from '../public/research-model.mjs';
import {screenRows} from '../public/screener-model.mjs';

test('simple industry groups classify business products without treating every chemical maker as a battery stock',()=>{
  assert.equal(simpleSector({sector:'기타 화학제품 제조업',products:'계면활성제,황산,도료첨가제'}),'화학·소재');
  assert.equal(simpleSector({sector:'기타 화학제품 제조업',products:'이차전지 양극재'}),'이차전지');
  assert.equal(simpleSector({sector:'특수 목적용 기계 제조업',products:'반도체 검사장비'}),'반도체');
  assert.equal(simpleSector({sector:'자동차 신품 부품 제조업'}),'자동차');
  assert.equal(simpleSector({name:'테스트스팩',sector:'금융 지원 서비스업'}),'스팩');
});

test('profit growth filter combines with sales and margin; missing or turnaround profits do not become zero growth',()=>{
  const rows=[{ticker:'a',operatingYoy:20,revenueYoy:15,opm:10},{ticker:'b',operatingYoy:0,revenueYoy:20,opm:10},{ticker:'c',operatingYoy:null,revenueYoy:20,opm:10}];
  assert.deepEqual(screenRows(rows,{operatingYoyMin:10,revenueYoyMin:10,opmMin:10}).map(r=>r.ticker),['a']);
  assert.equal(screenRows(rows,{operatingYoyMin:0}).length,2);
  assert.equal(screenRows(rows,{operatingYoyMin:''}).length,3);
  assert.equal(screenRows(rows,{operatingYoyMin:'invalid'}).length,0);
});

test('profiles remain concise and retain original evidence rather than inventing missing business facts',()=>{
  const profile=conciseProfile({company:{name:'미원상사',sector:'기타 화학제품 제조업',products:'계면활성제,분황,황산,도료첨가제,프라스틱첨가제 제조'},profile:{sourceKind:'listing_metadata',details:['원문 설명']}});
  assert.equal(profile.industry,'화학·소재');assert.ok(profile.headline.length<100);assert.ok(profile.summary.includes('계면활성제'));
  assert.deepEqual(profile.original,['원문 설명']);assert.equal(profile.products.length,4);
  assert.equal(conciseProfile({company:{name:'빈 기업'}}).summary,'확인된 주요 제품 설명이 아직 없습니다.');
});

