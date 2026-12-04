import test from 'node:test';
import assert from 'node:assert/strict';
test('PBR and historical position filters exclude missing observations only when a limit is set',()=>{
  const rows=[{ticker:'A',pbr:.8,perPercentile:15,pbrPercentile:20},{ticker:'B',pbr:2,perPercentile:70,pbrPercentile:85},{ticker:'C',pbr:null,perPercentile:null,pbrPercentile:null}];
  assert.equal(screenRows(rows).length,3);
  assert.deepEqual(screenRows(rows,{pbrMax:1,perPercentileMax:30,pbrPercentileMax:30}).map(r=>r.ticker),['A']);
  assert.deepEqual(screenRows(rows,{}, {key:'pbrPercentile',direction:'asc'}).map(r=>r.ticker),['A','B','C']);
});

import {screenRows,pageRows,coverageStats,ttmPer} from '../public/screener-model.mjs';
const rows = [
  {ticker:'000001',name:'테스트 하나',market:'KOSPI',sector:'제조',marketCap:100e8,revenueYoy:0,opm:10,operatingProfit:10,per:12,valuationBasis:'TTM',financialsAvailable:true,consensusAvailable:true},
  {ticker:'000002',name:'테스트 둘',market:'KOSDAQ',sector:'서비스',marketCap:500e8,revenueYoy:20,opm:0,operatingProfit:0,per:8,valuationBasis:'annual_estimate',financialsAvailable:true,consensusAvailable:false},
  {ticker:'000003',name:'테스트 셋',market:'KOSDAQ',sector:'제조',marketCap:null,revenueYoy:null,opm:null,operatingProfit:null,per:null,financialsAvailable:false,consensusAvailable:false},
  {ticker:'000004',name:'테스트 넷',market:'KOSPI',sector:'제조',marketCap:0,revenueYoy:-5,opm:-10,operatingProfit:-1,per:-2,valuationBasis:'TTM',financialsAvailable:true,consensusAvailable:false}
];
test('screen filters keep missing data distinct from zero and exclude unknown metrics only when filtered',()=>{
  assert.equal(screenRows(rows).length,4);
  assert.deepEqual(screenRows(rows,{capMin:0},{key:'ticker',direction:'asc'}).map(row=>row.ticker),['000001','000002','000004']);
  assert.deepEqual(screenRows(rows,{revenueYoyMin:0},{key:'ticker',direction:'asc'}).map(row=>row.ticker),['000001','000002']);
  assert.equal(screenRows(rows,{opmMin:0}).length,2);
  assert.equal(screenRows(rows,{profitable:true}).length,1);
  assert.equal(screenRows(rows,{capMin:200,capMax:100}).length,0);
  assert.equal(screenRows(rows,{capMin:'nonsense'}).length,0);
});
test('market, query, industry and coverage filters combine without dropping noncovered stocks by default',()=>{
  assert.equal(screenRows(rows,{market:'KOSDAQ'}).length,2);
  assert.equal(screenRows(rows,{market:'KOSDAQ',coverage:'missing'})[0].ticker,'000003');
  assert.equal(screenRows(rows,{query:' 000001 ',sector:'제조',coverage:'consensus'}).length,1);
  assert.equal(screenRows(rows,{query:'테스트',market:'KOSPI',capMin:10,capMax:10}).length,1);
  assert.equal(coverageStats(rows).financials,3);
  assert.equal(coverageStats(rows).total,4);
  assert.equal(screenRows([{...rows[0],ticker:'0175C0'}],{query:'0175c0'})[0].ticker,'0175C0');
});
test('PER filters only use positive TTM values and sorting always puts missing values last',()=>{
  assert.equal(ttmPer(rows[1]),null);
  assert.equal(ttmPer(rows[3]),null);
  assert.deepEqual(screenRows(rows,{perMax:15}).map(row=>row.ticker),['000001']);
  assert.equal(screenRows(rows,{}, {key:'marketCap',direction:'asc'}).at(-1).ticker,'000003');
  assert.equal(screenRows(rows,{}, {key:'marketCap',direction:'desc'}).at(-1).ticker,'000003');
  assert.equal(rows[0].ticker,'000001');
});
test('thousands of rows sort and paginate with stable ties, clamped pages and bounded visible results',()=>{
  const many=Array.from({length:3000},(_,i)=>({...rows[i%4],ticker:String(i).padStart(6,'0'),name:`테스트 ${i}`,marketCap:Math.floor(i/2)*1e8}));
  const all=screenRows(many,{}, {key:'marketCap',direction:'desc'});
  const first=pageRows(all,1), last=pageRows(all,10000);
  assert.equal(first.rows.length,50);
  assert.equal(last.page,60);
  assert.equal(new Set(Array.from({length:60},(_,i)=>pageRows(all,i+1).rows).flat().map(row=>row.ticker)).size,3000);
  assert.equal(pageRows(all,0,10000).rows.length,100);
  assert.deepEqual(all.slice(0,2).map(row=>row.ticker),['002998','002999']);
  assert.equal(pageRows([],999).page,1);
});
