import http from 'node:http';
import { readFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Store } from './store.mjs';
import { dashboard } from './metrics.mjs';
import { demoCompanies,makeDemo } from './demo.mjs';
import { companies as marketCompanies, companySnapshot, marketScreen, screenRow, financialsAvailable, refreshStatus } from './catalog.mjs';
export const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
export function createApp({store,companies=marketCompanies,companyDetails=JSON.parse(readFileSync(path.join(ROOT,'config/company-details.json'),'utf8'))}) {
  const files={'/':['index.html','text/html; charset=utf-8'],'/app.mjs':['app.mjs','text/javascript; charset=utf-8'],'/forecast-model.mjs':['forecast-model.mjs','text/javascript; charset=utf-8'],'/company-model.mjs':['company-model.mjs','text/javascript; charset=utf-8'],'/styles.css':['styles.css','text/css; charset=utf-8']};
  files['/screener-model.mjs']=['screener-model.mjs','text/javascript; charset=utf-8'];
  files['/research-model.mjs']=['research-model.mjs','text/javascript; charset=utf-8'];
  files['/forward-history-model.mjs']=['forward-history-model.mjs','text/javascript; charset=utf-8'];
  files['/update-model.mjs']=['update-model.mjs','text/javascript; charset=utf-8'];
  files['/per-band-model.mjs']=['per-band-model.mjs','text/javascript; charset=utf-8'];
  return http.createServer((req,res)=>{
    const send=(status,data)=>{res.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});res.end(JSON.stringify(data));};
    if (!/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(req.headers.host || '')) return send(403,{error:'로컬 접속만 허용합니다.'});
    if (req.method!=='GET') return send(405,{error:'조회 요청만 지원합니다.'});
    const url=new URL(req.url,'http://127.0.0.1');
    const mode=url.searchParams.get('mode') || 'live';
    if(!['demo','live'].includes(mode))return send(400,{error:'잘못된 데이터 모드입니다.'});
    try {
      if(url.pathname==='/api/status')return send(200,{refresh:refreshStatus,dartConfigured:!!process.env.DART_API_KEY,naverPublic:true,liveConnectionVerified:false,provider:{id:'NAVER',name:'네이버 증권',sourceKind:'market_consensus',label:'무료 공개 전망'}});
      if(url.pathname==='/api/companies')return send(200,mode==='demo'?demoCompanies:companies.map(company=>({...company,dashboardAvailable:financialsAvailable(companySnapshot(company,store,companyDetails))})));
      if(url.pathname==='/api/screener')return send(200,mode==='demo'?{universe:{complete:false,asOf:null,scope:'demo'},rows:demoCompanies.map(company=>{const {bundle,history}=makeDemo(company);return screenRow(dashboard(bundle,history));})}:marketScreen(companies,store,companyDetails));
      if(url.pathname.startsWith('/api/snapshot/')){
        const ticker=decodeURIComponent(url.pathname.split('/').at(-1));
        const company=(mode==='demo'?demoCompanies:companies).find(c=>c.ticker===ticker);
        if(!company)return send(404,{error:'등록되지 않은 기업입니다.'});
        if(mode==='demo'){const {bundle,history}=makeDemo(company);return send(200,dashboard(bundle,history));}
        return send(200,companySnapshot(company,store,companyDetails));
      }
      const asset=files[url.pathname];
      if(!asset)return send(404,{error:'찾을 수 없는 경로입니다.'});
      res.writeHead(200,{'Content-Type':asset[1],'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'"});
      res.end(readFileSync(path.join(ROOT,'public',asset[0])));
    } catch {send(500,{error:'데이터를 불러오지 못했습니다.'});}
  });
}
if(process.argv[1] && path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const store=new Store(path.join(ROOT,'data/snapshot.sqlite'));
  const server=createApp({store});
  const port=Number(process.env.PORT || 4173);
  server.listen(port,'127.0.0.1',()=>console.log(`Local: http://127.0.0.1:${port}\n코스피·코스닥 ${marketCompanies.length}개 상장법인. 갱신 상태는 화면의 마지막 성공 시각을 확인하세요.`));
  for(const signal of ['SIGINT','SIGTERM'])process.on(signal,()=>server.close(()=>{store.close();process.exit(0);}));
}
