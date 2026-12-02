import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { companies, universe, companySnapshot, screenRow, marketScreen } from '../src/catalog.mjs';
import { dashboard } from '../src/metrics.mjs';

const read = path => JSON.parse(readFileSync(new URL(path,import.meta.url),'utf8'));
const raw = read('../config/market-financials.json');
const baseline = read('./fixtures/market-baseline-2026-12-02.json');
const emptyStore = {bundle:()=>null,history:()=>[]};
const fields=['revenue','grossProfit','operatingProfit','netIncome','netIncomeParent','cash','liabilities','equity'];
const hasFlows = rows => rows.some(row=>['revenue','operatingProfit','netIncome'].some(field=>Number.isFinite(row[field])));
const fixedSnapshot = ticker => dashboard(structuredClone(baseline.snapshots[ticker]));

test('official issuer universe agrees with its independently recorded count and market totals',()=>{
  assert.equal(universe.complete,true);
  assert.ok(Number.isInteger(universe.expectedCount) && universe.expectedCount>0);
  assert.equal(companies.length,universe.expectedCount);
  assert.equal(new Set(companies.map(company=>company.ticker)).size,companies.length);
  assert.equal(companies.filter(company=>company.market==='KOSPI').length,universe.marketCounts.KOSPI);
  assert.equal(companies.filter(company=>company.market==='KOSDAQ').length,universe.marketCounts.KOSDAQ);
  assert.ok(companies.every(company=>['KOSPI','KOSDAQ'].includes(company.market) && /^[0-9A-Z]{6}$/.test(company.ticker)));
  assert.equal(baseline.snapshots['0175C0'].company.name,'유캐스트');
});

test('all current statements have coherent accounting basis, periods, values and public provenance',()=>{
  const sourceFiles = new Set((raw.sourceFiles || []).map(source=>source.name));
  assert.match(raw.asOf,/^\d{4}-\d{2}-\d{2}$/);
  assert.ok(Object.keys(raw.bundles).length>0);
  for(const [ticker,bundle] of Object.entries(raw.bundles)) {
    assert.match(ticker,/^[0-9A-Z]{6}$/);
    assert.equal(new Set(bundle.financials.map(row=>row.period)).size,bundle.financials.length,ticker);
    for(const row of bundle.financials) {
      assert.equal(row.basis,bundle.basis,ticker+' '+row.period);
      assert.ok(['CFS','OFS'].includes(row.basis));
      assert.equal(row.currency,'KRW');
      assert.equal(row.status,'actual');
      assert.match(row.periodEnd,/^\d{4}-\d{2}-\d{2}$/);
      assert.ok(row.periodEnd <= raw.asOf);
      assert.match(row.source.url,/^https:\/\/(?:open)?dart\.fss\.or\.kr\//);
      if(row.sourceFiles?.length)assert.ok(row.sourceFiles.every(file=>sourceFiles.has(file)),ticker+' unknown bulk archive');
      if(row.source.type==='derived'){
        assert.ok(row.componentFilings?.length && row.componentFilings.every(id=>/^\d{14}$/.test(id)),ticker+' missing derivation filings');
        assert.deepEqual(row.source.filingIds,row.componentFilings);
        assert.equal(row.derivation,'annual_minus_nine_months');
      }else if(row.source.type==='dart-api'){
        assert.match(row.filingId,/^\d{14}$/);
        assert.equal(row.source.filingId,row.filingId);
        assert.equal(new URL(row.source.url).searchParams.get('rcpNo'),row.filingId);
      }else assert.ok(row.sourceFiles?.length,ticker+' missing bulk archive provenance');
      for(const field of fields)assert.ok(row[field]===null || Number.isFinite(row[field]),ticker+' '+row.period+' '+field);
      for(const field of [...(row.conflicts || []),...(row.conflictingMetrics || [])])assert.equal(row[field],null,ticker+' conflicted '+field);
    }
  }
});

test('screening coverage follows current data without treating balance sheets or missing data as profit',()=>{
  const screen=marketScreen(companies,emptyStore,{});
  assert.equal(screen.rows.length,companies.length);
  assert.equal(new Set(screen.rows.map(row=>row.ticker)).size,companies.length);
  const rowsByTicker=new Map(screen.rows.map(row=>[row.ticker,row]));
  for(const company of companies) {
    const bundle=companySnapshot(company,emptyStore), row=rowsByTicker.get(company.ticker);
    assert.equal(row.financialsAvailable,hasFlows(bundle.financials),company.ticker);
    assert.equal(row.consensusAvailable,!!bundle.forecasts?.rows?.some(item=>item.status==='estimate') || !!bundle.consensus?.rows?.length,company.ticker);
    assert.equal(row.marketCap,bundle.quote?.marketCap ?? null,company.ticker);
    if(!row.financialsAvailable)assert.equal(row.revenue,null);
    assert.equal(row.per,bundle.valuation.per);
    assert.equal(row.valuationBasis,row.per==null ? null : 'annual_actual');
    if(row.per!=null){
      assert.ok(bundle.valuation.eps>0);
      assert.equal(row.per,bundle.valuation.price/bundle.valuation.eps);
    }
  }
  const balanceOnly=fixedSnapshot('190650');
  assert.ok(balanceOnly.financials.length>0);
  assert.equal(screenRow(balanceOnly).financialsAvailable,false);
  const foreign=fixedSnapshot('900070');
  assert.equal(foreign.financials.length,0);
  assert.equal(screenRow(foreign).revenue,null);
  assert.ok(foreign.issues.some(issue=>/통화/.test(issue)));
});

test('immutable verified baseline preserves exact financial values and separates estimates',()=>{
  const bio=fixedSnapshot('326030');
  assert.equal(bio.financials.find(row=>row.period==='2025').revenue,706740960308);
  assert.equal(bio.financials.find(row=>row.period==='2026Q3').revenue,258417543407);
  assert.equal(bio.financials.find(row=>row.period==='2026Q3').operatingProfit,116282873449);
  assert.equal(bio.forecasts.provider,'HANA');
  assert.equal(bio.consensus.rows.length,2);
  assert.equal(bio.valuation.per,null);
  const gamsung=fixedSnapshot('036620');
  assert.equal(gamsung.company.basis,'OFS');
  assert.equal(gamsung.financials.find(row=>row.period==='2026Q3').revenue,54626144067);
  assert.equal(gamsung.consensus,null);
  const kb=screenRow(fixedSnapshot('105560'));
  assert.equal(kb.financialFrequency,'annual');
  assert.equal(kb.financialPeriod,'2025');
  assert.ok(Number.isFinite(kb.netIncome));
});

test('non-December baseline retains the real period end rather than a calendar-quarter date',()=>{
  const row=fixedSnapshot('001080').financials.find(record=>record.period==='2026Q3');
  assert.equal(row.fiscalMonth,6);
  assert.equal(row.periodEnd,'2026-03-31');
  assert.equal(row.periodBasis,'fiscal_year_end');
});

test('a newer annual statement outranks an old quarter and stored accounting basis is preserved',()=>{
  const company=baseline.snapshots['005930'].company;
  const base={basis:'OFS',currency:'KRW',status:'actual',fiscalMonth:12};
  const stored={company:{...company,basis:'OFS'},financials:[
    {...base,year:2024,quarter:3,frequency:'quarterly',period:'2024Q3',periodEnd:'2024-09-30',revenue:100},
    {...base,year:2025,quarter:null,frequency:'annual',period:'2025',periodEnd:'2025-12-31',revenue:500}
  ]};
  const collected=companySnapshot(company,{bundle:()=>stored,history:()=>[]});
  assert.equal(collected.company.basis,'OFS');
  assert.equal(collected.financials[0].basis,'OFS');
  const row=screenRow(collected);
  assert.equal(row.financialPeriod,'2025');
  assert.equal(row.financialFrequency,'annual');
  assert.equal(row.revenue,500);
});

function assertQuarterReconciliation(bundles) {
  let checked=0;
  for(const [ticker,bundle] of Object.entries(bundles)) {
    for(const fourth of bundle.financials.filter(row=>row.derived && row.quarter===4)) {
      const annual=bundle.financials.find(row=>row.year===fourth.year && row.frequency==='annual');
      const firstThree=[1,2,3].map(quarter=>bundle.financials.find(row=>row.year===fourth.year && row.quarter===quarter));
      for(const field of fields.slice(0,5)) {
        if(fourth[field]===null)continue;
        assert.ok(Number.isFinite(annual?.[field]) && firstThree.every(row=>Number.isFinite(row?.[field])),ticker+' '+field+' incomplete inputs');
        const sum=firstThree.reduce((total,row)=>total+row[field],fourth[field]);
        assert.ok(Math.abs(sum-annual[field])<=1,ticker+' '+fourth.period+' '+field+' unreconciled');
        checked++;
      }
    }
  }
  return checked;
}

test('derived Q4 values reconcile independently for both the frozen regression inputs and current data',()=>{
  assert.ok(assertQuarterReconciliation(baseline.snapshots)>0);
  assertQuarterReconciliation(raw.bundles);
});

