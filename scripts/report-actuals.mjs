import {writeFileSync,mkdirSync} from 'node:fs';
import {companies,companySnapshot,refreshStatus} from '../src/catalog.mjs';
const store={bundle:()=>null,history:()=>[]};
const snapshots=companies.map(c=>companySnapshot(c,store,{}));
const count=f=>snapshots.filter(f).length;
const summary={
  companies:snapshots.length,
  actualFinancialCompanies:count(s=>s.financials.some(r=>['revenue','operatingProfit','netIncome'].some(k=>Number.isFinite(r[k])))),
  priceHistoryCompanies:count(s=>s.prices?.length),
  marketCapCompanies:count(s=>Number.isFinite(s.quote?.marketCap)),
  sourceNoAnnualDataCompanies:count(s=>s.actualsCollection?.annual?.status==='no_data'),
  collectionPendingCompanies:refreshStatus.sources?.actuals?.counts?.pendingCompanies ?? null,
  annualEpsCompanies:count(s=>s.valuationActuals.some(r=>Number.isFinite(r.eps))),
  annualBpsCompanies:count(s=>s.valuationActuals.some(r=>Number.isFinite(r.bps))),
  perHistoryCompanies:count(s=>s.perBand.status==='ok'),
  pbrHistoryCompanies:count(s=>s.pbrBand.status==='ok'),
  currentPerCompanies:count(s=>Number.isFinite(s.valuation.per)),
  currentPbrCompanies:count(s=>Number.isFinite(s.valuation.pbr)),
  perPositionCompanies:count(s=>Number.isFinite(s.perBand.percentile)),
  pbrPositionCompanies:count(s=>Number.isFinite(s.pbrBand.percentile)),
  nonPositiveLatestEpsCompanies:count(s=>Number.isFinite(s.valuation.eps)&&s.valuation.eps<=0),
  nonPositiveLatestBpsCompanies:count(s=>Number.isFinite(s.valuation.bps)&&s.valuation.bps<=0),
  seriesFrom:'2021-01-01',
  methodology:'Monthly prices / realised annual EPS or BPS; retrospective annual mapping'
};
const cell=v=>'"'+String(v??'').replaceAll('"','""')+'"';
const rows=[['종목코드','기업명','시장','연간 실적 기간','주가 시작','주가 끝','주가 관측치','PER 관측치','PBR 관측치','현재 PER','현재 PBR','PER 과거 위치(%)','PBR 과거 위치(%)','현재 배수 실적 연도','PER 미제공 사유','PBR 미제공 사유'],
...snapshots.map(s=>["'"+s.company.ticker,s.company.name,s.company.market,s.valuationActuals.map(r=>r.year).join('/'),s.prices?.[0]?.date,s.prices?.at(-1)?.date,s.prices?.length||0,
s.perBand.points.filter(p=>p.ratio!=null).length,s.pbrBand.points.filter(p=>p.ratio!=null).length,s.valuation.per,s.valuation.pbr,s.perBand.percentile,s.pbrBand.percentile,s.valuation.year,s.valuation.reason,s.valuation.pbrReason])];
mkdirSync(new URL('../docs/',import.meta.url),{recursive:true});
writeFileSync(new URL('../docs/ACTUALS_COVERAGE.csv',import.meta.url),'\uFEFF'+rows.map(r=>r.map(cell).join(',')).join('\r\n'));
writeFileSync(new URL('../docs/ACTUALS_COVERAGE.json',import.meta.url),JSON.stringify(summary,null,2)+'\n');
console.log(JSON.stringify(summary));

