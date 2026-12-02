import { readFileSync,existsSync } from 'node:fs';
import path from 'node:path';
import { ROOT } from './server.mjs';
import { Store } from './store.mjs';
import { KisProvider,normalizeKisEstimates } from './providers/kis.mjs';
import { DartProvider,normalizeDart,fourthQuarter } from './providers/dart.mjs';
import { forwardValuation } from './metrics.mjs';
const args=process.argv.slice(2);
const option=(name,fallback)=>{const i=args.indexOf(name);return i>=0?args[i+1]:fallback;};
const ticker=option('--ticker','005930');
const company=JSON.parse(readFileSync(path.join(ROOT,'config/companies.json'),'utf8')).find(c=>c.ticker===ticker);
if(!company){console.error('config/companies.json에 기업을 먼저 등록하세요.');process.exit(1);}
const source=option('--source','all');
if(!['all','kis','dart'].includes(source)){console.error('--source는 all, kis, dart 중 하나입니다.');process.exit(1);}
const range=option('--years',`2021:${new Date().getFullYear()}`);
if(!/^\d{4}:\d{4}$/.test(range)){console.error('--years 형식: 2021:2026');process.exit(1);}
const [start,end]=range.split(':').map(Number);
if(start<2015||end>new Date().getFullYear()||start>end||end-start>15){console.error('연도 범위를 확인하세요.');process.exit(1);}
const store=new Store(path.join(ROOT,'data/snapshot.sqlite'));
const previous=store.bundle('live',ticker);
const bundle=previous?structuredClone(previous):{company,mode:'live',financials:[],quote:null,forecasts:{provider:'KIS',sourceKind:'broker_estimate',label:'한국투자증권 자체 추정',rows:[],status:'not_connected'},issues:[]};
bundle.issues=[];
try {
  if(source==='all'||source==='kis'){
    const kis=new KisProvider({appKey:process.env.KIS_APP_KEY,appSecret:process.env.KIS_APP_SECRET});
    try {const quote=await kis.quote(ticker);store.raw('KIS_quote',ticker,quote.raw);bundle.quote=quote.normalized;} catch(e){bundle.issues.push(e.message);}
    try {
      const raw=await kis.estimates(ticker);store.raw('KIS_estimates',ticker,raw);
      const mappingPath=path.resolve(ROOT,process.env.KIS_MAPPING_PATH || 'config/kis-mapping.json');
      const profile=existsSync(mappingPath)?JSON.parse(readFileSync(mappingPath,'utf8')):null;
      bundle.forecasts=normalizeKisEstimates(raw,profile);
      store.forecast(ticker,bundle.forecasts);
      if(bundle.forecasts.status==='mapping_required')bundle.issues.push('추정실적 응답 수신 완료. 지표·연도·단위를 대조한 뒤 매핑을 확정해야 합니다.');
      if(bundle.forecasts.status==='no_coverage')bundle.issues.push('이 종목의 한국투자증권 추정실적이 없습니다.');
    } catch(e){bundle.issues.push(e.message);}
  }
  if(source==='all'||source==='dart'){
    const dart=new DartProvider({apiKey:process.env.DART_API_KEY});
    try {
      if(company.fiscalMonth!==12)throw new Error('현재 수집기는 12월 결산 기업만 지원합니다.');
      const collected=[];
      for(let year=start;year<=end;year++){
        let annual,third;
        for(const [code,quarter] of [['11011',null],['11013',1],['11012',2],['11014',3]]){
          const raw=await dart.financials(company.corpCode,year,code,company.basis);
          if(raw){store.raw('DART',ticker,raw);const item=normalizeDart(raw,{year,quarter,basis:company.basis});collected.push(item.record);if(quarter===null)annual=item;if(quarter===3)third=item;}
          await new Promise(resolve=>setTimeout(resolve,250));
        }
        const q4=fourthQuarter(annual,third);if(q4)collected.push(q4);
        console.log(`${company.name}: ${year}년 보고서 확인`);
      }
      const merged=new Map(bundle.financials.map(r=>[r.period,r]));
      for(const row of collected)merged.set(row.period,row);
      bundle.financials=[...merged.values()].sort((a,b)=>a.period.localeCompare(b.period));
    }catch(e){bundle.issues.push(e.message);}
  }
  bundle.capturedAt=new Date().toISOString();store.saveBundle('live',bundle);
  store.valuation('live',ticker,forwardValuation(bundle.quote,bundle.forecasts?.forward12m));
  console.log(JSON.stringify({ticker,actualPeriods:bundle.financials.length,estimateStatus:bundle.forecasts.status,issues:bundle.issues},null,2));
  if(bundle.issues.length)process.exitCode=2;
}finally{store.close();}
