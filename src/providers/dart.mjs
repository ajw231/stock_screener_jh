import { jsonRequest } from './http.mjs';
import { number, finite } from '../metrics.mjs';
const ACCOUNTS={
  revenue:{ids:['ifrs-full_Revenue','ifrs_Revenue'],names:['매출액','수익(매출액)','영업수익'],sections:['IS','CIS']},
  grossProfit:{ids:['ifrs-full_GrossProfit','ifrs_GrossProfit'],names:['매출총이익','매출총이익(손실)'],sections:['IS','CIS']},
  operatingProfit:{ids:['dart_OperatingIncomeLoss'],names:['영업이익','영업이익(손실)'],sections:['IS','CIS']},
  netIncome:{ids:['ifrs-full_ProfitLoss','ifrs_ProfitLoss'],names:['당기순이익','당기순이익(손실)','분기순이익','반기순이익'],sections:['IS','CIS']},
  netIncomeParent:{ids:['ifrs-full_ProfitLossAttributableToOwnersOfParent'],names:['지배기업의 소유주에게 귀속되는 당기순이익(손실)'],sections:['IS','CIS']},
  cash:{ids:['ifrs-full_CashAndCashEquivalents','ifrs_CashAndCashEquivalents'],names:['현금및현금성자산','현금 및 현금성자산'],sections:['BS']},
  liabilities:{ids:['ifrs-full_Liabilities','ifrs_Liabilities'],names:['부채총계'],sections:['BS']},
  equity:{ids:['ifrs-full_Equity','ifrs_Equity'],names:['자본총계'],sections:['BS']}
};
const FLOWS=['revenue','grossProfit','operatingProfit','netIncome','netIncomeParent'];
function pick(rows, spec, field) {
  const candidates=rows.filter(r=>spec.sections.includes(r.sj_div));
  let matches=candidates.filter(r=>spec.ids.includes(r.account_id));
  if (!matches.length) matches=candidates.filter(r=>spec.names.includes(r.account_nm?.trim()));
  const values=[...new Set(matches.map(r=>number(r[field])).filter(v=>v!==null))];
  return values.length===1?values[0]:null;
}
export function normalizeDart(raw,{year,quarter=null,basis='CFS'}) {
  const rows=raw.list || [];
  const currencies=[...new Set(rows.map(r=>r.currency).filter(Boolean))];
  if (currencies.some(c=>c!=='KRW')) throw new Error('KRW 이외의 DART 통화는 아직 지원하지 않습니다.');
  const record={year,quarter,frequency:quarter?'quarterly':'annual',period:quarter?`${year}Q${quarter}`:String(year),basis,currency:'KRW',provider:'DART',filingId:rows[0]?.rcept_no ?? null};
  const cumulative={};
  for(const [key,spec] of Object.entries(ACCOUNTS)) {
    record[key]=pick(rows,spec,'thstrm_amount');
    if (FLOWS.includes(key)) cumulative[key]=pick(rows,spec,'thstrm_add_amount');
  }
  return {record,cumulative};
}
export function fourthQuarter(annual,third) {
  if (!annual || !third || annual.record.year!==third.record.year || annual.record.basis!==third.record.basis || annual.record.currency!==third.record.currency) return null;
  const r={...annual.record,quarter:4,frequency:'quarterly',period:`${annual.record.year}Q4`,derived:true,derivation:'annual_minus_nine_months',comparisonFilingId:third.record.filingId};
  for(const key of FLOWS) r[key]=finite(annual.record[key]) && finite(third.cumulative[key]) ? annual.record[key]-third.cumulative[key] : null;
  return r;
}
export class DartProvider {
  constructor({apiKey,fetcher=fetch}) {this.apiKey=apiKey;this.fetcher=fetcher;}
  async financials(corpCode,year,reportCode,basis='CFS') {
    if (!this.apiKey) throw new Error('DART_API_KEY를 로컬 .env에 설정하세요.');
    if (!/^\d{8}$/.test(corpCode || '')) throw new Error('기업의 DART 고유번호를 companies.json에 등록하세요.');
    const url=new URL('https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json');
    url.search=new URLSearchParams({crtfc_key:this.apiKey,corp_code:corpCode,bsns_year:String(year),reprt_code:reportCode,fs_div:basis}).toString();
    const raw=await jsonRequest(url,{},this.fetcher);
    if (raw.status==='013') return null;
    if (raw.status!=='000') throw new Error('DART 조회 실패: 인증키·요청 한도·보고서 상태를 확인하세요.');
    return raw;
  }
}
