import {readFileSync,existsSync,readdirSync} from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const root=path.resolve(import.meta.dirname,'..');
const directory=path.join(root,'dist');
const html=readFileSync(path.join(directory,'index.html'),'utf8');
const embedded=html.match(/<script id="preview-data" type="application\/json">([\s\S]*?)<\/script>/);
if(!embedded)throw new Error('Missing static manifest');
const data=JSON.parse(embedded[1]);
const companies=data['/api/companies?mode=live'];
const screen=data['/api/screener?mode=live'];
if(!companies?.length || companies.length!==screen?.rows?.length)throw new Error('Company/screener count mismatch');
const codes=new Set(companies.map(row=>row.ticker));
if(codes.size!==companies.length)throw new Error('Duplicate company codes');
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(match=>match[1]);
if(new Set(ids).size!==ids.length)throw new Error('Duplicate HTML IDs');
for(const script of html.matchAll(/<script>([\s\S]*?)<\/script>/g))new vm.Script(script[1]);
let liveCount=0;
for(const [api,file] of Object.entries(data.__files || {})){
  const target=path.resolve(directory,file);
  if(!target.startsWith(directory+path.sep) || !existsSync(target))throw new Error('Missing or unsafe snapshot path');
  const snapshot=JSON.parse(readFileSync(target,'utf8'));
  const ticker=api.split('/').at(-1).split('?')[0];
  if(snapshot.company?.ticker!==ticker)throw new Error('Snapshot ticker mismatch');
  for(const key of ['forecasts','consensus','forward','historicalForwardPer','forecastGrowth','estimateValuation','estimatePerBand','estimatePbrBand'])
    if(Object.hasOwn(snapshot,key))throw new Error('Retired estimate field in output: '+ticker+' '+key);
  if(snapshot.financials.some(row=>row.status!=='actual'))throw new Error('Non-actual financial row in output');
  for(const [key,metric] of [['perBand','eps'],['pbrBand','bps']]){
    const band=snapshot[key];
    if(band?.method!=='annual_actual' || band.from!=='2021-01-01')throw new Error('Wrong valuation method or horizon');
    for(const point of band.points){
      if(point.ratio!=null && (!(point[metric]>0) || point.ratio!==point.price/point[metric]))throw new Error('Invalid ratio');
      if(point.values.some(value=>value!=null) && !(point[metric]>0))throw new Error('Invalid denominator');
    }
  }
  if(api.endsWith('mode=live')){
    if(!codes.has(ticker)||snapshot.mode!=='live')throw new Error('Unexpected live snapshot');
    liveCount++;
  }
}
if(liveCount!==companies.length)throw new Error('Incomplete snapshot manifest');
const visit=dir=>readdirSync(dir,{withFileTypes:true}).flatMap(item=>item.isDirectory()?visit(path.join(dir,item.name)):[path.join(dir,item.name)]);
const secrets=['DART_API_KEY','KIS_APP_KEY','KIS_APP_SECRET','NETLIFY_AUTH_TOKEN'].map(key=>process.env[key]).filter(value=>value && value.length>=8);
for(const file of visit(directory)){
  if(/(^|[\\/])(\.env(?:\..*)?|.*\.sqlite|refresh-state\.json)$/.test(file))throw new Error('Private input in deployment output');
  const content=readFileSync(file,'utf8');
  if(secrets.some(value=>content.includes(value)))throw new Error('Credential found in deployment output');
}
console.log(JSON.stringify({companies:companies.length,liveSnapshots:liveCount,status:'valid'}));
