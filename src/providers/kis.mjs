import { jsonRequest } from './http.mjs';
import { number } from '../metrics.mjs';
const ORIGIN = 'https://openapi.koreainvestment.com:9443';
// Read-only quote/estimate endpoints. Never expose app keys, tokens or raw errors to the frontend.
export class KisProvider {
  constructor({ appKey, appSecret, fetcher = fetch }) { this.appKey=appKey; this.appSecret=appSecret; this.fetcher=fetcher; this.token=null; this.expires=0; this.tokenPending=null; }
  async authorize() {
    if (!this.appKey || !this.appSecret) throw new Error('KIS_APP_KEY와 KIS_APP_SECRET을 로컬 .env에 설정하세요.');
    if (this.token && Date.now() < this.expires) return this.token;
    if (this.tokenPending) return this.tokenPending;
    this.tokenPending = (async()=>{
      const data=await jsonRequest(`${ORIGIN}/oauth2/tokenP`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({grant_type:'client_credentials',appkey:this.appKey,appsecret:this.appSecret})},this.fetcher);
      if (!data.access_token) throw new Error('한국투자증권 인증 실패: 키와 서비스 신청 상태를 확인하세요.');
      this.token=data.access_token; this.expires=Date.now()+Math.max(0,Number(data.expires_in || 3600)-120)*1000;
      return this.token;
    })();
    try { return await this.tokenPending; } finally { this.tokenPending=null; }
  }
  async get(path,trId,params) {
    const token=await this.authorize();
    let continuation=null;
    const data=await jsonRequest(`${ORIGIN}${path}?${new URLSearchParams(params)}`,{headers:{authorization:`Bearer ${token}`,appkey:this.appKey,appsecret:this.appSecret,tr_id:trId,custtype:'P','Content-Type':'application/json'}},this.fetcher,response=>{continuation=response.headers.get('tr_cont');});
    if (data.rt_cd !== '0') throw new Error('한국투자증권 데이터 조회 실패: 서비스 권한·조회 제한·종목 지원 여부를 확인하세요.');
    return {...data,_continuation:continuation};
  }
  async estimates(ticker) { return this.get('/uapi/domestic-stock/v1/quotations/estimate-perform','HHKST668300C0',{SHT_CD:ticker}); }
  async quote(ticker) {
    const raw=await this.get('/uapi/domestic-stock/v1/quotations/inquire-price','FHKST01010100',{FID_COND_MRKT_DIV_CODE:'J',FID_INPUT_ISCD:ticker});
    return {raw, normalized:{price:number(raw.output?.stck_prpr),marketCap: number(raw.output?.hts_avls) === null ? null : number(raw.output.hts_avls)*1e8, observedAt:new Date().toISOString(),asOf:null,shareBasis:null,provider:'KIS'}};
  }
}
const METRICS = new Set(['revenue','operatingProfit','netIncome','netIncomeParent','eps','bps']);
export function normalizeKisEstimates(raw, profile) {
  if (['M','F'].includes(raw._continuation)) throw new Error('KIS 응답에 연속 조회가 필요합니다. 현재 버전에서는 부분 응답을 지표로 변환하지 않습니다.');
  const list=value=>Array.isArray(value)?value:value&&typeof value==='object'&&Object.keys(value).length?[value]:[];
  raw={...raw,output2:list(raw.output2),output3:list(raw.output3),output4:list(raw.output4)};
  const base={provider:'KIS',sourceKind:'broker_estimate',label:'한국투자증권 자체 추정',asOf:null,rows:[],forward12m:null,status:'mapping_required'};
  if (!raw.output2?.length && !raw.output3?.length) return {...base,status:'no_coverage'};
  if (!profile?.verified) return base;
  if (!['CFS','OFS'].includes(profile.basis) || !Array.isArray(profile.columns) || !profile.columns.length || !Object.keys(profile.metrics || {}).length || !(profile.moneyMultiplier>0)) throw new Error('KIS 매핑 프로필의 연결/별도·단위·행·열 검증이 필요합니다.');
  const summary=Array.isArray(raw.output1)?raw.output1[0]:raw.output1;
  const date=String(summary?.[profile.asOfField] ?? '').replaceAll('-','').replaceAll('/','');
  if (!/^\d{8}$/.test(date)) throw new Error('KIS 추정 기준일을 확인할 수 없습니다.');
  base.asOf=`${date.slice(0,4)}-${date.slice(4,6)}-${date.slice(6,8)}`;
  const parsedDate=new Date(`${base.asOf}T00:00:00Z`);
  if (!Number.isFinite(parsedDate.getTime()) || parsedDate.toISOString().slice(0,10)!==base.asOf) throw new Error('유효하지 않은 KIS 추정 기준일입니다.');
  const years=new Set();
  const rows=profile.columns.map(col=>{
    if (!/^data[1-5]$/.test(col.field) || !Number.isInteger(col.periodIndex) || col.periodIndex<0 || !['actual','estimate'].includes(col.status)) throw new Error('KIS 열 매핑이 유효하지 않습니다.');
    const period=String(raw.output4?.[col.periodIndex]?.dt ?? '').replace(/[^0-9]/g,'');
    if (!/^\d{6}$/.test(period) || period.slice(4)!=='12') throw new Error('12월 결산 연간 추정치만 지원합니다.');
    const row={year:Number(period.slice(0,4)),status:col.status,basis:profile.basis,currency:'KRW'};
    if (years.has(row.year)) throw new Error('중복된 KIS 추정 연도입니다.');
    years.add(row.year);
    for(const [metric,mapping] of Object.entries(profile.metrics)) {
      if (!METRICS.has(metric) || !['output2','output3'].includes(mapping.output) || !Number.isInteger(mapping.row) || mapping.row<0) throw new Error('허용되지 않은 KIS 지표 매핑입니다.');
      const source=raw[mapping.output]?.[mapping.row];
      if (!source || !(col.field in source)) throw new Error('실응답과 KIS 매핑 프로필의 구조가 다릅니다.');
      const value=number(source[col.field]);
      row[metric]=value===null?null:value*(['eps','bps'].includes(metric)?1:profile.moneyMultiplier);
    }
    return row;
  });
  return {...base,rows:rows.sort((a,b)=>a.year-b.year),status:'ok',basis:profile.basis};
}
