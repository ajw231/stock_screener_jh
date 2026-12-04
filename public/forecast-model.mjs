const finite = value => typeof value === 'number' && Number.isFinite(value);

// Compare only the same accounting basis and currency from the same forecast vintage.
export function forecastRows(snapshot) {
  return (snapshot?.forecasts?.rows || [])
    .filter(row => (!row.basis || row.basis === snapshot.company.basis) && row.currency === 'KRW')
    .sort((a, b) => a.year - b.year);
}

export function forecastYears(snapshot) {
  return [...new Set(forecastRows(snapshot).filter(row => row.status === 'estimate').map(row => row.year))].slice(0,3);
}

// Keep unknown-basis estimates visible in a separate, same-source outlook chart.
export function outlookDisplayRows(snapshot) {
  const rows=forecastRows(snapshot);
  const ratio=(a,b)=>finite(a)&&finite(b)&&b>0?a/b*100:null;
  return rows.map(row=>({...row,label:`${String(row.year).slice(2)}${row.status==='estimate'?'E':'A'}`,
    revenueYoy:compareForecast(rows,row.year,'revenue').value,
    opm:ratio(row.operatingProfit,row.revenue),npm:ratio(row.netIncome,row.revenue)}));
}

export function compareForecast(rows, year, key) {
  const current = rows.find(row => row.year === year && row.status === 'estimate');
  const previous = current && rows.find(row => row.year === year - 1 && row.basis === current.basis && row.currency === current.currency);
  const value = current?.[key], before = previous?.[key];
  if (!finite(value) || !finite(before)) return { value: null, status: '자료 없음' };
  if (before <= 0) return { value: null, status: before < 0 && value > 0 ? '흑자전환' : before < 0 && value < 0 ? '적자지속' : '비교불가' };
  if (value < 0) return { value: null, status: '적자전환' };
  return { value: (value / before - 1) * 100, status: 'ok' };
}

export function annualDisplayRows(snapshot) {
  if (!snapshot) return [];
  const actual = snapshot.financials.filter(row => row.frequency === 'annual' && row.basis === snapshot.company.basis && row.currency === 'KRW').sort((a, b) => a.year - b.year);
  const forecasts = forecastRows(snapshot);
  const ratio = (a, b) => finite(a) && finite(b) && b > 0 ? a / b * 100 : null;
  const estimates = forecasts.filter(row => row.basis===snapshot.company.basis && row.status === 'estimate' && !actual.some(item => item.year === row.year)).slice(0,3).map(row => ({
    ...row, period: String(row.year), frequency: 'annual', revenueYoy: compareForecast(forecasts, row.year, 'revenue').value,
    gpm: ratio(row.grossProfit, row.revenue), opm: ratio(row.operatingProfit, row.revenue), npm: ratio(row.netIncome, row.revenue), parentNpm: ratio(row.netIncomeParent, row.revenue)
  }));
  return [...actual.slice(-5), ...estimates].sort((a, b) => a.year - b.year).map(row => ({ ...row, label: `${String(row.year).slice(2)}${row.status === 'estimate' ? 'E' : 'A'}` }));
}
