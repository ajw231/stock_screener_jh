import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {Store} from '../src/store.mjs';
import {createApp} from '../src/server.mjs';
import * as chart from '../public/chart-model.mjs';
import * as company from '../public/company-model.mjs';
import * as screen from '../public/screener-model.mjs';
import * as update from '../public/update-model.mjs';
import * as research from '../public/research-model.mjs';
import * as bands from '../public/per-band-model.mjs';

// Execute the real application in strict module-like scope. This catches missing
// bindings/DOM IDs that syntax checks and string-based export tests cannot catch.
function documentFixture(html) {
  class Element {
    constructor(id='',attributes=''){
      this.id=id;this.dataset={};this.handlers={};this.children=[];this.value='';this.innerHTML='';this.textContent='';this.hidden=false;
      this.classList={toggle(){},add(){},remove(){},contains(){return false;}};
      for(const m of attributes.matchAll(/data-([\w-]+)="([^"]+)"/g))this.dataset[m[1].replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=m[2];
    }
    get options(){return this.children;}
    addEventListener(type,handler){(this.handlers[type]??=[]).push(handler);}
    async emit(type,event={}){for(const handler of this.handlers[type]||[])await handler({target:this,preventDefault(){},...event});}
    replaceChildren(...children){this.children=children;if(!children.some(c=>c.value===this.value))this.value=children[0]?.value||'';}
    append(child){this.children.push(child);}
    setAttribute(name,value){this[name]=value;}
    get previousElementSibling(){return this.previous??=new Element();}
    closest(){return this.parent??=new Element();}
    querySelector(selector){
      if(selector==='[data-custom-sort]')return this.children.find(c=>c.dataset.customSort)||null;
      const match=selector.match(/^\[value="([^"]+)"\]$/);
      return match?this.children.find(c=>c.value===match[1])||null:new Element();
    }
    remove(){} focus(){} scrollIntoView(){} reset(){}
  }
  const ids=new Map(),elements=[];
  for(const m of html.matchAll(/<([\w-]+)\b([^>]*?)>/g)){
    const id=m[2].match(/\bid="([^"]+)"/)?.[1],el=new Element(id,m[2]);elements.push(el);
    if(id)ids.set(id,el);
  }
  for(const match of html.matchAll(/<select\b[^>]*id="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)){
    const element=ids.get(match[1]);
    element.replaceChildren(...[...match[2].matchAll(/<option\s+value="([^"]*)"[^>]*>([\s\S]*?)<\/option>/g)].map(m=>new Option(m[2],m[1])));
  }
  function Option(text,value){const el=new Element();el.textContent=text;el.value=value;return el;}
  const selectors=new Map();
  const nav=[...html.matchAll(/<a\b([^>]*data-view[^>]*)>/g)].map(m=>{
    const el=new Element('',m[1]);el.hash=m[1].match(/href="([^"]+)"/)?.[1];return el;
  });
  const doc={
    getElementById:id=>ids.get(id)||null,
    querySelector:selector=>{
      if(!selectors.has(selector))selectors.set(selector,new Element());
      return selectors.get(selector);
    },
    querySelectorAll:selector=>{
      if(selector==='.navigation a')return nav;
      const attr=selector.match(/^\[data-([\w-]+)\]$/)?.[1];
      if(attr){const key=attr.replace(/-([a-z])/g,(_,c)=>c.toUpperCase());return elements.filter(el=>Object.hasOwn(el.dataset,key));}
      return [];
    },
    addEventListener(){},createElement:()=>new Element()
  };
  return {doc,ids,Option};
}
const companyFixture={ticker:'005930',name:'오프라인 검증기업',market:'KOSPI',basis:'CFS',products:'반도체',fiscalMonth:12};
test('real app loads lists, opens both valuation charts, filters and changes modes without undefined bindings',async()=>{
  const store=new Store(':memory:');
  const financials=[2021,2022,2023,2024,2025].map(year=>({year,period:String(year),periodEnd:year+'-12-31',fiscalMonth:12,
    frequency:'annual',status:'actual',basis:'CFS',currency:'KRW',revenue:100e9,operatingProfit:10e9,eps:100,bps:1000}));
  const prices=Array.from({length:71},(_,i)=>({date:(2021+Math.floor(i/12))+'-'+String(i%12+1).padStart(2,'0')+'-28',close:1000+i*5}));
  store.saveBundle('live',{company:companyFixture,capturedAt:'2026-12-04T10:00:00Z',financials,prices,quote:{price:1500,asOf:'2026-12-04',marketCap:100e9},checkedAt:'2026-12-04'});
  const app=createApp({store,companies:[companyFixture],companyDetails:{}});
  try{
    const html=readFileSync(new URL('../public/index.html',import.meta.url),'utf8'),{doc,ids,Option}=documentFixture(html);
    const code=readFileSync(new URL('../public/app.mjs',import.meta.url),'utf8').replace(/^import[^\n]+\n/gm,'').replace(/\nchangeMode\(\);\s*$/,'\nglobalThis.__ready=changeMode();');
    const context=vm.createContext({...chart,...company,...screen,...update,...research,...bands,document:doc,Option,
      URL,URLSearchParams,Intl,Date,Blob,structuredClone,setTimeout,clearTimeout,console,
      location:{href:'http://localhost/?mode=live&view=dashboard&ticker=005930',search:'?mode=live&view=dashboard&ticker=005930',protocol:'http:'},
      history:{replaceState(){}},
      fetch:async url=>{
        let status,body;
        const parsed=new URL(url,'http://localhost');
        app.emit('request',{url:parsed.pathname+parsed.search,method:'GET',headers:{host:'localhost'}},{writeHead(s){status=s;},end(value){body=value;}});
        return {ok:status===200,json:async()=>JSON.parse(body)};
      }
    });
    new vm.Script('"use strict";\n'+code+'\nglobalThis.__ui={openCompany,showView,renderScreen};').runInContext(context);
    await context.__ready;
    assert.equal(ids.get('company-name').textContent,'오프라인 검증기업');
    assert.match(ids.get('per-chart').innerHTML,/data-series="PER"/);
    assert.match(ids.get('pbr-chart').innerHTML,/data-series="PBR"/);
    assert.equal(ids.get('summary-per').textContent,'15배');
    assert.equal(ids.get('summary-pbr').textContent,'1.5배');
    const bandButton=doc.querySelectorAll('[data-valuation-view]').find(b=>b.dataset.valuationView==='band');
    await bandButton.emit('click');
    assert.match(ids.get('per-chart').innerHTML,/data-series="주가"/);
    context.__ui.showView('screener');
    ids.get('screen-pbr-max').value='1.4';context.__ui.renderScreen();
    assert.match(ids.get('screen-result-count').textContent,/0종목 일치/);
    ids.get('screen-pbr-max').value='';context.__ui.renderScreen();
    assert.match(ids.get('screen-result-count').textContent,/1종목 일치/);
    ids.get('mode').value='demo';await ids.get('mode').emit('change');
    assert.match(ids.get('screen-result-count').textContent,/3종목 일치/);
    await context.__ui.openCompany('DEMO01');
    assert.match(ids.get('pbr-chart').innerHTML,/<svg/);
  }finally{store.close();}
});

