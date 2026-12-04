import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
test('active interface contains actual valuation controls and no forecast panels or bindings',()=>{
  const html=readFileSync(new URL('../public/index.html',import.meta.url),'utf8');
  const app=readFileSync(new URL('../public/app.mjs',import.meta.url),'utf8');
  assert.doesNotMatch(html,/forecast|consensus|estimate|선행|추정|전망/i);
  assert.doesNotMatch(app,/forecast|consensus|estimate|forwardHistory/i);
  const ids=new Set([...html.matchAll(/id="([^"]+)"/g)].map(m=>m[1]));
  for(const m of app.matchAll(/\$\('([^']+)'\)/g))assert.ok(ids.has(m[1]),'Missing DOM element '+m[1]);
  for(const id of ['per-chart','pbr-chart','per-position','pbr-position','screen-pbr-max','screen-per-position','screen-pbr-position'])assert.ok(ids.has(id),id);
});
