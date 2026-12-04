import test from 'node:test';
import assert from 'node:assert/strict';
import {number,ratio,growth,enrichFinancials,forwardValuation,forecastGrowth,dashboard,samePeriodPrevious} from '../src/metrics.mjs';
import {normalizeDart,fourthQuarter} from '../src/providers/dart.mjs';
import {demoCompanies,makeDemo} from '../src/demo.mjs';

test('missing, zero, loss transitions and invalid denominators stay distinct',()=>{
  assert.equal(number('0'),0);assert.equal(number('1,234'),1234);
  for(const s of ['',null,undefined,'-','N/A'])assert.equal(number(s),null);
  assert.equal(ratio(10,0),null);assert.equal(ratio(10,-2),null);
  assert.equal(growth(10,-2).status,'흑자전환');assert.equal(growth(-1,10).status,'적자전환');
  assert.equal(growth(-1,-2).status,'적자지속');assert.equal(growth(-1,0).status,'비교불가');
  assert.equal(growth(0,10).value,-100);assert.equal(growth(null,10).value,null);
});
test('quarterly YoY uses same quarter, basis and currency',()=>{
  const base={frequency:'quarterly',basis:'CFS',currency:'KRW'};
  const rows=enrichFinancials([
    {...base,year:2025,quarter:1,revenue:100},
    {...base,year:2025,quarter:2,revenue:200},
    {...base,year:2026,quarter:2,revenue:300,operatingProfit:30,grossProfit:90,liabilities:10,equity:0},
    {...base,basis:'OFS',year:2026,quarter:2,revenue:400}
  ]);
  assert.equal(rows[2].revenueYoy,50);assert.equal(rows[2].opm,10);assert.equal(rows[2].gpm,30);
  assert.equal(rows[2].debtRatio,null);assert.equal(rows[3].revenueYoy,null);
});
test('YoY rejects changed fiscal year ends and accepts leap-year month ends',()=>{
  const previous={frequency:'annual',basis:'CFS',currency:'KRW',year:2025,quarter:null,fiscalMonth:6,periodEnd:'2025-06-30',revenue:100};
  const current={...previous,year:2026,fiscalMonth:12,periodEnd:'2026-12-31',revenue:150};
  assert.equal(enrichFinancials([previous,current])[1].revenueYoy,null);
  assert.equal(samePeriodPrevious(previous,{...current,fiscalMonth:6}),false);
  assert.equal(samePeriodPrevious(previous,{...current,fiscalMonth:6,periodEnd:'2026-06-30'}),true);
  assert.equal(samePeriodPrevious({...previous,year:2023,fiscalMonth:2,periodEnd:'2023-02-28'},{...current,year:2024,fiscalMonth:2,periodEnd:'2024-02-29'}),true);
  assert.equal(samePeriodPrevious(previous,{...current,fiscalMonth:6,periodEnd:null}),false);
});
function dartRaw(revenue,cumulative,cash=45){return {list:[
  {sj_div:'IS',account_id:'ifrs-full_Revenue',thstrm_amount:String(revenue),thstrm_add_amount:String(cumulative),currency:'KRW',rcept_no:'filing'},
  {sj_div:'BS',account_id:'ifrs-full_CashAndCashEquivalents',thstrm_amount:String(cash),currency:'KRW'},
  {sj_div:'BS',account_id:'ifrs-full_Equity',thstrm_amount:'100',currency:'KRW'}
]};}
test('DART Q2 is the reported standalone quarter, not six-month cumulative',()=>{
  const q2=normalizeDart(dartRaw(120,220),{year:2025,quarter:2});
  assert.equal(q2.record.revenue,120);assert.equal(q2.cumulative.revenue,220);
});
test('DART Q4 subtracts 9M cumulative while preserving year-end cash balances',()=>{
  const annual=normalizeDart(dartRaw(600,600,80),{year:2025});
  const third=normalizeDart(dartRaw(150,400,60),{year:2025,quarter:3});
  const q4=fourthQuarter(annual,third);
  assert.equal(q4.revenue,200);assert.equal(q4.cash,80);assert.equal(q4.equity,100);
  assert.equal(q4.netIncome,null);assert.equal(q4.derived,true);
  assert.equal(fourthQuarter(annual,{...third,record:{...third.record,basis:'OFS'}}),null);
});
test('conflicting accounts and foreign currencies fail safely',()=>{
  const raw=dartRaw(100,100);raw.list.push({...raw.list[0],thstrm_amount:'999'});
  assert.equal(normalizeDart(raw,{year:2025}).record.revenue,null);
  raw.list[0].currency='USD';assert.throws(()=>normalizeDart(raw,{year:2025}),/KRW/);
});
test('forward valuation rejects annual estimates, own estimates and inconsistent dates/share basis',()=>{
  const quote={price:100,asOf:'2026-12-01',shareBasis:'adjusted'};
  const fwd={eps:5,bps:50,method:'provider_12m',sourceKind:'market_consensus',asOf:quote.asOf,shareBasis:quote.shareBasis};
  assert.equal(forwardValuation(quote,fwd).per,20);assert.equal(forwardValuation(quote,fwd).pbr,2);
  for(const variation of [{method:'annual'},{sourceKind:'broker_estimate'},{asOf:'2026-11-01'},{shareBasis:'old'}, {shareBasis:null}])assert.equal(forwardValuation(quote,{...fwd,...variation}).status,'unavailable');
  assert.equal(forwardValuation(quote,{...fwd,eps:-5}).per,null);
  assert.equal(forwardValuation(quote,{...fwd,bps:0}).pbr,null);
});
test('forecast growth requires the previous year in the same snapshot',()=>{
  const g=forecastGrowth({rows:[{year:2026,revenue:100},{year:2027,status:'estimate',revenue:130}]});
  assert.ok(Math.abs(g[0].revenueGrowth.value-30)<1e-10);
  assert.equal(g[1].revenueGrowth.value,null);
});
test('demo is fictional and its complete payload produces actual financial and valuation inputs',()=>{
  for(const company of demoCompanies){const {bundle,history}=makeDemo(company);const d=dashboard(bundle,history);
    assert.match(company.ticker,/^DEMO/);assert.equal(bundle.mode,'demo');assert.equal(Object.hasOwn(d,'forecasts'),false);
    assert.ok(d.financials.length>12);assert.equal(d.perBand.points.length,72);
    assert.equal(d.valuation.method,'annual_actual');assert.equal(d.perBand.status,'ok');
    assert.ok(d.valuation.per>0);assert.equal(d.pbrBand.status,'ok');assert.ok(d.valuation.pbr>0);
  }
});
