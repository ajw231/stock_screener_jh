import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {Store} from '../src/store.mjs';
import {createApp} from '../src/server.mjs';
import {companies,universe} from '../src/catalog.mjs';
import {revenueComposition} from '../public/company-model.mjs';

const baseline=JSON.parse(readFileSync(new URL('./fixtures/market-baseline-2026-12-02.json',import.meta.url),'utf8'));
const requester=server=>(url,{method='GET',host='127.0.0.1:4173'}={})=>{
  const result={};
  server.emit('request',{url,method,headers:{host}},{writeHead(status,headers){result.status=status;result.headers=headers;},end(body){result.body=String(body);}});
  return result;
};

test('storage separates live/demo and preserves forecast vintages',()=>{
  const store=new Store(':memory:');
  try{
    store.saveBundle('demo',{company:{ticker:'A'},capturedAt:'today',financials:[1]});
    assert.equal(store.bundle('live','A'),null);
    store.forecast('A',{asOf:'2026-12-01',rows:[1]});store.forecast('A',{asOf:'2026-12-01',rows:[2]});
    assert.equal(store.db.prepare('SELECT COUNT(*) AS n FROM forecast_vintages').get().n,2);
    store.valuation('live','A',{status:'unavailable',asOf:'2026-12-01',per:20,pbr:2});
    assert.equal(store.history('live','A').length,0);
  }finally{store.close();}
});

test('request handler serves assets, separates modes and refuses secret paths and writes',()=>{
  const store=new Store(':memory:'),server=createApp({store}),request=requester(server);
  try{
    for(const asset of ['/','/app.mjs','/styles.css','/forecast-model.mjs','/company-model.mjs','/screener-model.mjs'])assert.equal(request(asset).status,200);
    assert.equal(JSON.parse(request('/api/snapshot/DEMO01?mode=demo').body).mode,'demo');
    const listed=JSON.parse(request('/api/companies?mode=live').body);
    assert.equal(listed.length,companies.length);
    assert.equal(listed.length,universe.expectedCount);
    assert.deepEqual(new Set(listed.map(row=>row.ticker)),new Set(companies.map(row=>row.ticker)));
    const screener=JSON.parse(request('/api/screener?mode=live').body);
    assert.equal(screener.universe.complete,true);assert.equal(screener.rows.length,listed.length);
    const indexed=new Map(screener.rows.map(row=>[row.ticker,row]));
    for(const company of listed)assert.equal(company.dashboardAvailable,indexed.get(company.ticker).financialsAvailable,company.ticker);
    const chosen=listed.find(row=>row.dashboardAvailable);
    assert.ok(chosen,'At least one validated financial company is required for publication');
    const live=JSON.parse(request('/api/snapshot/'+chosen.ticker+'?mode=live').body);
    assert.equal(live.mode,'live');assert.equal(live.company.ticker,chosen.ticker);
    assert.ok(live.financials.length>0);
    // Live collection may add prices at any time; null is valid only when the
    // valuation is unavailable. Keep the API and screener consistent.
    assert.equal(live.valuation.method,'annual_actual');
    assert.equal(indexed.get(chosen.ticker).per,live.valuation.per);
    if(live.valuation.status==='ok'){
      assert.ok(Number.isFinite(live.valuation.price) && live.valuation.price>0);
      assert.ok(Number.isFinite(live.valuation.eps) && live.valuation.eps>0);
      assert.equal(live.valuation.per,live.valuation.price/live.valuation.eps);
    }else{
      assert.equal(live.valuation.status,'unavailable');
      assert.equal(live.valuation.per,null);
      assert.ok(live.valuation.reason);
    }
    assert.equal(typeof live.profile.headline,'string');
    if(live.quote){
      assert.ok(Number.isFinite(live.quote.price) && live.quote.price>0);
      assert.ok(live.quote.asOf || live.quote.observedAt);
    }
    assert.equal(JSON.parse(request('/api/screener?mode=demo').body).universe.complete,false);
    assert.equal(request('/api/snapshot/DEMO01?mode=live').status,404);
    assert.equal(request('/api/snapshot/'+chosen.ticker+'?mode=banana').status,400);
    for(const file of ['/.env','/data/snapshot.sqlite','/src/providers/kis.mjs'])assert.equal(request(file).status,404);
    assert.equal(request('/api/status',{method:'POST'}).status,405);
    assert.equal(request('/api/status',{host:'evil.example'}).status,403);
  }finally{store.close();}
});

test('fixed financial snapshots retain precision, estimate separation and revenue composition through the API',()=>{
  const bioFixture=structuredClone(baseline.snapshots['326030']);
  const samsungFixture=structuredClone(baseline.snapshots['005930']);
  bioFixture.capturedAt=samsungFixture.capturedAt='2026-12-02T00:00:00Z';
  const missing={ticker:'TST001',name:'미수집 테스트 기업',market:'KOSDAQ',sector:'테스트',products:'테스트 제품',basis:null};
  const fixtureCompanies=[samsungFixture.company,bioFixture.company,missing];
  const store=new Store(':memory:');
  store.saveBundle('live',bioFixture);store.saveBundle('live',samsungFixture);
  const server=createApp({store,companies:fixtureCompanies,companyDetails:{}}),request=requester(server);
  try{
    const bio=JSON.parse(request('/api/snapshot/326030?mode=live').body);
    assert.equal(bio.sourceKind,'market_public_snapshot');
    assert.equal(bio.financials.filter(row=>row.frequency==='annual').length,5);
    assert.equal(bio.financials.filter(row=>row.frequency==='quarterly').length,7);
    assert.equal(bio.financials.find(row=>row.period==='2025').revenue,706740960308);
    assert.equal(bio.financials.find(row=>row.period==='2026Q3').operatingProfit,116282873449);
    assert.equal(bio.forecasts.provider,'HANA');
    assert.equal(bio.forecasts.rows.filter(row=>row.status==='estimate').length,3);
    assert.equal(bio.consensus.rows.length,2);
    assert.notEqual(bio.consensus.rows[0].revenue,bio.forecasts.rows.find(row=>row.year===2026).revenue);
    assert.equal(bio.quote.status,'historical_snapshot');assert.equal(bio.quote.asOf,'2026-11-05');
    assert.equal(bio.valuation.per,null);assert.equal(bio.valuationHistory.length,0);
    assert.equal(bio.revenueMix.status,'verified');
    const mix=revenueComposition(bio);assert.equal(mix.totalRevenue,2584e8);
    assert.ok(Math.abs(mix.segments[0].share-2236/2584*100)<1e-9);
    assert.match(bio.revenueMix.sourceUrl,/skbp\.com/);
    const listed=JSON.parse(request('/api/companies?mode=live').body);
    assert.equal(listed.length,fixtureCompanies.length);
    assert.equal(listed.find(row=>row.ticker==='TST001').dashboardAvailable,false);
    const newIssuer=JSON.parse(request('/api/snapshot/TST001?mode=live').body);
    assert.equal(newIssuer.company.name,missing.name);assert.equal(newIssuer.financials.length,0);
    assert.match(newIssuer.profile.sources[0].url,/kind.krx.co.kr/);
    const screen=JSON.parse(request('/api/screener?mode=live').body);
    assert.equal(screen.rows.filter(row=>row.financialsAvailable).length,2);
    assert.equal(screen.rows.filter(row=>row.consensusAvailable).length,1);
    store.saveBundle('live',{company:bio.company,capturedAt:'2026-12-01T00:00:00Z',financials:[],forecasts:{rows:[]}});
    const afterFailedSync=JSON.parse(request('/api/snapshot/326030').body);
    assert.ok(afterFailedSync.financials.length>0,'An empty failed sync must not hide the usable reference snapshot');
  }finally{store.close();}
});

test('API PER follows refreshed prices and EPS while missing or loss inputs remain unavailable',()=>{
  const company={ticker:'TSTPER',name:'Valuation fixture',market:'KOSDAQ',basis:'CFS'};
  const store=new Store(':memory:'), request=requester(createApp({store,companies:[company],companyDetails:{}}));
  try{
    for(const {price,eps,expected} of [
      {price:null,eps:100,expected:null},
      {price:2000,eps:100,expected:20},
      {price:3000,eps:100,expected:30},
      {price:3000,eps:150,expected:20},
      {price:3000,eps:null,expected:null},
      {price:3000,eps:0,expected:null},
      {price:3000,eps:-100,expected:null}
    ]){
      store.saveBundle('live',{company,capturedAt:'2026-12-04T00:00:00Z',checkedAt:'2026-12-04',
        quote:price===null ? null : {price,asOf:'2026-12-04'},financials:[{
          year:2025,period:'2025',periodEnd:'2025-12-31',fiscalMonth:12,frequency:'annual',
          status:'actual',currency:'KRW',basis:'CFS',revenue:1000,eps
        }]});
      const live=JSON.parse(request('/api/snapshot/TSTPER?mode=live').body);
      assert.equal(live.valuation.per,expected,JSON.stringify({price,eps}));
      assert.equal(live.valuation.status,expected===null?'unavailable':'ok');
      const screen=JSON.parse(request('/api/screener?mode=live').body);
      assert.equal(screen.rows[0].per,expected);
    }
  }finally{store.close();}
});

