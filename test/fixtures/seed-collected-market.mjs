// Test-only refresh state. Never run against the user's actual data directory.
import assert from 'node:assert/strict';
import {readFileSync, writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {companies, companySnapshot, financialsAvailable} from '../../src/catalog.mjs';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
assert.equal(readFileSync(path.join(root,'.release-fixture-checkout'),'utf8'),'test-only');
const store={bundle:()=>null,history:()=>[]};
const company=companies.find(company=>financialsAvailable(companySnapshot(company,store)));
assert.ok(company);
const snapshot=companySnapshot(company,store);
assert.ok(Number.isFinite(snapshot.valuation.eps) && snapshot.valuation.eps>0);
const price=snapshot.valuation.eps*16.261980830670925;
const write=(name,value)=>writeFileSync(path.join(root,'config',name+'.json'),JSON.stringify(value));
write('market-public',{schemaVersion:1,testFixture:true,bundles:{[company.ticker]:{
  status:'partial',quote:{price,asOf:'2026-12-04',currency:'KRW',source:{label:'Synthetic test fixture',url:'https://example.com/test-only'}}
}}});
// A newer failed business-detail attempt must not overwrite a frozen stored fixture.
write('market-details',{schemaVersion:1,testFixture:true,bundles:{'326030':{
  profile:{headline:'Synthetic test fixture',sourceKind:'dart_report_extract'},
  components:{profile:{status:'failed'},revenueMix:{status:'needs_review',reason:'Synthetic test fixture'}}
}}});
console.log(JSON.stringify({testFixture:true,ticker:company.ticker,eps:snapshot.valuation.eps,price}));
