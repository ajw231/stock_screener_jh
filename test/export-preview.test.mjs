import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,readFileSync,writeFileSync,mkdirSync,existsSync,rmSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {Script} from 'node:vm';
import {exportPreview} from '../scripts/export-preview.mjs';

function outputDirectory(t) {
  const tempRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..','deliverables');
  mkdirSync(tempRoot,{recursive:true});
  const output=mkdtempSync(path.join(tempRoot,'equity-static-test-'));
  t.after(()=>{
    // Cleanup is restricted to the exact fresh temporary directory created above.
    assert.equal(path.dirname(path.resolve(output)),tempRoot);
    assert.ok(path.basename(output).startsWith('equity-static-test-'));
    rmSync(output,{recursive:true,force:true});
  });
  return output;
}
function fixtureRequest(companies) {
  return input=>{
    const url=new URL(input,'http://localhost');
    const list=url.searchParams.get('mode')==='live'?companies:[];
    if(url.pathname==='/api/companies') return list;
    if(url.pathname==='/api/status') return {kisConfigured:true,dartConfigured:true,liveConnectionVerified:true,publicSnapshotTickers:companies.map(row=>row.ticker)};
    if(url.pathname==='/api/screener') return {universe:{complete:false,loadedCount:list.length},rows:list};
    const ticker=url.pathname.split('/').at(-1);
    return {company:list.find(row=>row.ticker===ticker),financials:[{revenue:123}],notes:'SNAPSHOT_ONLY_MARKER',forecasts:{rows:[]}};
  };
}

test('static export keeps detail payloads outside HTML and every lazy manifest target resolves',t=>{
  const output=outputDirectory(t);
  const snapshotDir=path.join(output,'data','snapshots');
  mkdirSync(snapshotDir,{recursive:true});
  writeFileSync(path.join(snapshotDir,'live-REMOVED.json'),'{}');
  writeFileSync(path.join(snapshotDir,'keep-notes.txt'),'preserve');
  const result=exportPreview({siteBuild:true,directory:output,requestData:fixtureRequest([{ticker:'0175C0',name:'기업 </script> 문자열'},{ticker:'326030',name:'두 번째 기업'}])});
  const html=readFileSync(result.file,'utf8');
  assert.equal(result.snapshotFiles,2);
  assert.ok(!html.includes('SNAPSHOT_ONLY_MARKER'));
  const data=JSON.parse(html.match(/<script id="preview-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
  assert.equal(data['/api/companies?mode=live'].length,2);
  assert.equal(data['/api/screener?mode=live'].rows.length,2);
  assert.equal(data['/api/status?mode=live'].kisConfigured,false);
  assert.equal(data['/api/status?mode=live'].liveConnectionVerified,false);
  assert.equal(Object.keys(data.__files).length,2);
  for(const [apiUrl,relative] of Object.entries(data.__files)) {
    assert.ok(!Object.hasOwn(data,apiUrl));
    const target=path.resolve(output,relative);
    assert.equal(path.dirname(target),snapshotDir);
    const snapshot=JSON.parse(readFileSync(target,'utf8'));
    assert.equal(snapshot.company.ticker,apiUrl.split('/').at(-1).split('?')[0]);
  }
  assert.equal(existsSync(path.join(snapshotDir,'live-REMOVED.json')),false);
  assert.equal(readFileSync(path.join(snapshotDir,'keep-notes.txt'),'utf8'),'preserve');
  const scripts=[...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)];
  assert.equal(scripts.length,3);
  for(const [,attributes,code] of scripts) if(!attributes.includes('application/json')) new Script(code);
  assert.ok(html.includes('function screenRows'));
});

test('preview mode emits the same lazy bundle without pretending to be a single portable HTML file',t=>{
  const output=outputDirectory(t);
  const result=exportPreview({directory:output,requestData:fixtureRequest([{ticker:'ABC123',name:'테스트'}])});
  assert.equal(path.basename(result.file),'equity-snapshot-preview.html');
  assert.equal(existsSync(path.join(output,'data','snapshots','live-ABC123.json')),true);
  assert.equal(readFileSync(result.file,'utf8').includes('id="site-release"'),false);
});

test('static export rejects path traversal and duplicate ticker filenames',t=>{
  const output=outputDirectory(t);
  assert.throws(()=>exportPreview({directory:output,requestData:fixtureRequest([{ticker:'../escape'}])}),/Unsafe company code/);
  assert.throws(()=>exportPreview({directory:output,requestData:fixtureRequest([{ticker:'000001'},{ticker:'000001'}])}),/Duplicate company code/);
});
