import test from 'node:test';
import assert from 'node:assert/strict';
import { forecastRows, forecastYears, compareForecast, annualDisplayRows } from '../public/forecast-model.mjs';

const row = (year, revenue, extra = {}) => ({ year, revenue, basis: 'CFS', currency: 'KRW', status: 'estimate', ...extra });
const snapshot = rows => ({ company: { basis: 'CFS' }, financials: [], forecasts: { rows } });
test('forecast comparisons exclude mismatched accounting basis and currencies', () => {
  const data = snapshot([row(2026, 100), row(2027, 130), row(2028, 150, { basis: 'OFS' }), row(2029, 170, { currency: 'USD' })]);
  assert.deepEqual(forecastYears(data), [2026, 2027]);
  assert.ok(Math.abs(compareForecast(forecastRows(data), 2027, 'revenue').value - 30) < 1e-10);
  assert.equal(compareForecast([row(2026, 100, { basis: 'OFS' }), row(2027, 130)], 2027, 'revenue').status, '자료 없음');
});
test('missing and zero forecasts remain distinct, losses are labeled without misleading percentages', () => {
  assert.equal(compareForecast([row(2026, null), row(2027, 120)], 2027, 'revenue').status, '자료 없음');
  assert.equal(compareForecast([row(2026, 100), row(2027, 0)], 2027, 'revenue').value, -100);
  assert.equal(compareForecast([row(2026, -10), row(2027, 20)], 2027, 'revenue').status, '흑자전환');
  assert.equal(compareForecast([row(2026, 10), row(2027, -20)], 2027, 'revenue').status, '적자전환');
});
test('published actuals take precedence and forecast YoY never mixes forecast vintages with DART actuals', () => {
  const data = snapshot([row(2026, 120), row(2027, 150)]);
  data.financials = [row(2026, 99, { status: 'actual', frequency: 'annual', period: '2026' })];
  const rows = annualDisplayRows(data);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].revenue, 99);
  assert.equal(rows[0].label, '26A');
  assert.equal(rows[1].revenueYoy, 25);
  assert.equal(rows[1].opm, null);
  assert.deepEqual(forecastYears(snapshot([])), []);
});
