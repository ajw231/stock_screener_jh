import test from 'node:test';
import assert from 'node:assert/strict';
import { revenueComposition, profitSeries } from '../public/company-model.mjs';
import { demoCompanies, makeDemo } from '../src/demo.mjs';

const sample = () => structuredClone(makeDemo(demoCompanies[0]).bundle);
test('revenue mix uses the latest standalone quarter and reconciles amounts to 100 percent', () => {
  for (const company of demoCompanies) {
    const { bundle } = makeDemo(company), mix = revenueComposition(bundle);
    assert.equal(mix.status, 'ok');
    assert.equal(mix.period, '2026Q3');
    assert.equal(mix.totalRevenue, bundle.financials.find(row => row.period === '2026Q3').revenue);
    assert.ok(Math.abs(mix.segments.reduce((sum, row) => sum + row.share, 0) - 100) < 1e-9);
    assert.ok(bundle.profile.summary.length > 0);
  }
});
test('YTD, internal revenue, mismatched basis and missing source are never rendered as quarter composition', () => {
  for (const change of [{ periodType: 'ytd' }, { measure: 'segmentRevenueIncludingInternal' }, { basis: 'OFS' }, { currency: 'USD' }, { quarter: 0 }, { sourceLabel: '' }]) {
    const bundle = sample(); Object.assign(bundle.revenueMix, change);
    assert.equal(revenueComposition(bundle).status, 'unavailable');
  }
});
test('stale composition is withheld after a newer quarterly financial report arrives', () => {
  const bundle = sample();
  bundle.financials.push({year:2026,quarter:4,period:'2026Q4',frequency:'quarterly',basis:'CFS',currency:'KRW',revenue:500});
  const result = revenueComposition(bundle);
  assert.equal(result.status, 'unavailable'); assert.match(result.reason, /2026년 4분기/);
});
test('partial, negative, duplicate, or conflicting revenue categories are withheld', () => {
  for (const mutation of [
    mix => mix.segments.pop(),
    mix => { mix.segments[0].revenue = -1; },
    mix => { mix.segments[0].revenue = null; },
    mix => { mix.segments[0].name = mix.segments[1].name; },
    mix => { mix.totalRevenue *= 2; }
  ]) {
    const bundle = sample(); mutation(bundle.revenueMix);
    assert.equal(revenueComposition(bundle).status, 'unavailable');
  }
  const bundle = sample(); bundle.financials.find(row => row.period === '2026Q3').revenue *= 2;
  assert.equal(revenueComposition(bundle).status, 'unavailable');
});
test('live companies cannot fall back to sample composition', () => {
  const bundle = sample(); bundle.mode = 'live';
  assert.equal(revenueComposition(bundle).status, 'unavailable');
  assert.equal(revenueComposition({company:{basis:'CFS'},financials:[]}).status, 'unavailable');
});
test('profit switch binds each series to its corresponding margin and preserves parent income choice', () => {
  assert.equal(profitSeries('operatingProfit').margin, 'opm');
  assert.equal(profitSeries('netIncome').margin, 'npm');
  assert.equal(profitSeries('netIncomeParent').margin, 'parentNpm');
  assert.equal(profitSeries('netIncomeParent').key, 'netIncomeParent');
});
test('failed latest collection cannot advertise retained composition as current', () => {
  for(const status of ['failed','needs_review','no_report']) {
    const bundle=sample();
    bundle.businessCollection={components:{revenueMix:{status,reason:'최신 공시 확인 필요'}}};
    assert.equal(revenueComposition(bundle).status,'unavailable');
    assert.equal(revenueComposition(bundle).reason,'최신 공시 확인 필요');
  }
  assert.match(revenueComposition({company:{basis:'CFS'},businessCollection:{components:{revenueMix:{status:'not_collected'}}}}).reason,/아직 수집하지 못/);
});
