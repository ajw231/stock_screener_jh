const isNumber = value => typeof value === 'number' && Number.isFinite(value);
const numericKeys = new Set(['marketCap','revenue','operatingProfit','netIncome','opm','revenueYoy','operatingYoy','per','pbr','perPercentile','pbrPercentile']);
const threshold = value => value === '' || value === null || value === undefined ? null : Number(value);

export function ttmPer(row) {
  return ['annual_actual','ttm'].includes(String(row.valuationBasis || '').toLowerCase()) && isNumber(row.per) && row.per > 0 ? row.per : null;
}

export function screenRows(rows, filters = {}, sort = { key:'marketCap', direction:'desc' }) {
  const query = String(filters.query || '').trim().toLocaleLowerCase('ko-KR');
  const limits = Object.fromEntries(['capMin','capMax','revenueYoyMin','operatingYoyMin','opmMin','perMax','pbrMax','perPercentileMax','pbrPercentileMax'].map(key => [key, threshold(filters[key])]));
  if (Object.values(limits).some(value => value !== null && !Number.isFinite(value))) return [];
  if (limits.capMin !== null && limits.capMax !== null && limits.capMin > limits.capMax) return [];
  const atLeast = (value, bound, factor = 1) => bound === null || (isNumber(value) && value >= bound * factor);
  const atMost = (value, bound, factor = 1) => bound === null || (isNumber(value) && value <= bound * factor);
  const filtered = rows.filter(row => {
    if (query && !`${row.name} ${row.ticker}`.toLocaleLowerCase('ko-KR').includes(query)) return false;
    if (filters.market && filters.market !== 'all' && row.market !== filters.market) return false;
    if (filters.sector && filters.sector !== 'all' && row.sector !== filters.sector) return false;
    if (filters.coverage === 'financials' && !row.financialsAvailable) return false;
    if (filters.coverage === 'valuation' && !row.perHistoryAvailable && !row.pbrHistoryAvailable) return false;
    if (filters.coverage === 'missing' && row.financialsAvailable) return false;
    if (filters.profitable && (!isNumber(row.operatingProfit) || row.operatingProfit <= 0)) return false;
    return atLeast(row.marketCap, limits.capMin, 1e9) && atMost(row.marketCap, limits.capMax, 1e9)
      && atLeast(row.revenueYoy, limits.revenueYoyMin) && atLeast(row.operatingYoy, limits.operatingYoyMin) && atLeast(row.opm, limits.opmMin)
      && atMost(ttmPer(row), limits.perMax) && atMost(row.pbr,limits.pbrMax)
      && atMost(row.perPercentile,limits.perPercentileMax) && atMost(row.pbrPercentile,limits.pbrPercentileMax);
  });
  const key = ['name','ticker','market','sector','financialPeriod',...numericKeys].includes(sort.key) ? sort.key : 'marketCap';
  const direction = sort.direction === 'asc' ? 1 : -1;
  const value = row => key === 'per' ? ttmPer(row) : row[key];
  return filtered.sort((a,b) => {
    const av = value(a), bv = value(b);
    const missingA = numericKeys.has(key) ? !isNumber(av) : av === null || av === undefined || av === '';
    const missingB = numericKeys.has(key) ? !isNumber(bv) : bv === null || bv === undefined || bv === '';
    if (missingA !== missingB) return missingA ? 1 : -1;
    const delta = missingA ? 0 : numericKeys.has(key) ? av - bv : String(av).localeCompare(String(bv),'ko');
    return delta * direction || String(a.ticker).localeCompare(String(b.ticker));
  });
}

export function pageRows(rows, requestedPage = 1, requestedSize = 50) {
  const pageSize = Math.max(1, Math.min(100, Math.trunc(Number(requestedSize)) || 50));
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.max(1, Math.min(pages, Math.trunc(Number(requestedPage)) || 1));
  return { rows:rows.slice((page - 1) * pageSize, page * pageSize), page, pages, pageSize, total:rows.length };
}

export function coverageStats(rows) {
  return { total:rows.length, financials:rows.filter(row=>row.financialsAvailable).length,
    valuation:rows.filter(row=>row.perHistoryAvailable || row.pbrHistoryAvailable).length, quotes:rows.filter(row=>isNumber(row.marketCap)).length,
    kospi:rows.filter(row=>row.market==='KOSPI').length, kosdaq:rows.filter(row=>row.market==='KOSDAQ').length };
}
