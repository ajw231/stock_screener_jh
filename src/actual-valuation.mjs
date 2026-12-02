// An illustrative price band from annual realised EPS. These are deliberately
// not forward estimates or a reconstruction of information known on each date.
const MULTIPLES = Object.freeze([5, 10, 15, 20, 25]);
const finite = value => typeof value === 'number' && Number.isFinite(value);
const positive = value => finite(value) && value > 0;
const isoDate = value => {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0,10) === value ? value : null;
};
const observedDate = quote => isoDate(quote?.asOf) || isoDate(quote?.observedDate) ||
  (typeof quote?.observedAt === 'string' && /T/.test(quote.observedAt) && Number.isFinite(Date.parse(quote.observedAt)) ? isoDate(quote.observedAt.slice(0,10)) : null);
const basisTag = value => {
  if (!value || ['provider_unspecified','reported_weighted_average','unknown'].includes(value)) return null;
  if (['adjusted','split_adjusted','current_share_basis'].includes(value)) return 'adjusted';
  if (['raw','unadjusted','historical_share_basis'].includes(value)) return 'raw';
  return value;
};
const epsBasis = row => basisTag(row.epsPriceBasis || row.epsShareBasis || row.shareBasis || row.priceBasis);
const priceBasis = (price,bundle) => basisTag(price?.priceBasis || price?.shareBasis || bundle.priceBasis);

function compatibility(row, price, date, bundle) {
  const earningsBasis = epsBasis(row), tradingBasis = priceBasis(price,bundle);
  if (earningsBasis && tradingBasis && earningsBasis !== tradingBasis) {
    return {compatible:false,verified:false,reason:'가격과 EPS의 주식수 조정 기준이 다릅니다.'};
  }
  const verified = !!earningsBasis && earningsBasis === tradingBasis;
  const end = row.periodEnd;
  const actions = Array.isArray(bundle.corporateActions) ? bundle.corporateActions : [];
  const unresolvedSplit = actions.some(action => {
    const actionDate = isoDate(action.date);
    if (!actionDate || !['split','reverse_split','stock_split','stock_consolidation'].includes(action.type) || action.adjusted === true) return false;
    return date && end && ((date < actionDate && actionDate <= end) || (end < actionDate && actionDate <= date));
  });
  if (unresolvedSplit && !(verified && earningsBasis === 'adjusted')) {
    return {compatible:false,verified:false,reason:'주식분할 전후 가격과 EPS의 조정이 확인되지 않았습니다.'};
  }
  return {compatible:true,verified,reason:null};
}

function annualRows(bundle) {
  const rows = (Array.isArray(bundle.financials) ? bundle.financials : []).filter(row =>
    row?.frequency === 'annual' && row.status === 'actual' && Number.isInteger(row.year) && finite(row.eps) &&
    row.currency === 'KRW' && isoDate(row.periodEnd) &&
    (!bundle.company?.basis || !row.basis || bundle.company.basis === row.basis));
  const grouped = new Map();
  for (const row of rows) {
    const existing = grouped.get(row.year);
    if (!existing) grouped.set(row.year,row);
    else {
      const previousDate = isoDate(existing.asOf), nextDate = isoDate(row.asOf);
      if (previousDate && nextDate && previousDate !== nextDate) {
        if (nextDate > previousDate) grouped.set(row.year,row);
      } else if (existing.eps !== row.eps || existing.periodEnd !== row.periodEnd || existing.basis !== row.basis) {
        // An ambiguous duplicate must not silently choose whichever file was read last.
        grouped.set(row.year,{...existing,eps:null,conflicting:true});
      }
    }
  }
  return [...grouped.values()].sort((a,b)=>a.periodEnd.localeCompare(b.periodEnd));
}

function priceRows(bundle) {
  const grouped = new Map();
  for (const row of Array.isArray(bundle.prices) ? bundle.prices : []) {
    if (!isoDate(row?.date) || !positive(row.close)) continue;
    const previous = grouped.get(row.date);
    if (!previous) grouped.set(row.date,row);
    else if (previous.close !== row.close) grouped.set(row.date,{...previous,close:null});
  }
  return [...grouped.values()].filter(row=>positive(row.close)).sort((a,b)=>a.date.localeCompare(b.date));
}

export function actualValuation(bundle = {}, {asOf} = {}) {
  const annual = annualRows(bundle);
  const prices = priceRows(bundle);
  const quote = bundle.quote || {};
  const quoteDate = observedDate(quote);
  const anchor = isoDate(asOf) || [quoteDate,isoDate(bundle.asOf),isoDate(bundle.checkedAt),prices.at(-1)?.date].filter(Boolean).sort().at(-1) || null;
  const latestPrice = prices.filter(row=>!anchor || row.date <= anchor).at(-1);
  const eligibleAnnual = annual.filter(row=>!anchor || row.periodEnd <= anchor);
  const latestAnnual = eligibleAnnual.at(-1);
  // Prefer a dated daily close when the independent quote is demonstrably older.
  const useQuote = positive(quote.price) && (!anchor || !quoteDate || quoteDate <= anchor) && (!latestPrice || !quoteDate || quoteDate >= latestPrice.date);
  const currentPrice = useQuote ? quote.price : latestPrice?.close;
  const currentPriceDate = useQuote ? quoteDate : latestPrice?.date || null;
  const currentPriceMetadata = useQuote ? quote : latestPrice;
  const currentCompatibility = latestAnnual ? compatibility(latestAnnual,currentPriceMetadata,currentPriceDate,bundle) : {compatible:false,verified:false};
  let reason = !latestAnnual ? '연간 실제 EPS 자료가 없습니다.'
    : latestAnnual.conflicting ? '같은 연도의 EPS 자료가 충돌합니다.'
    : !positive(latestAnnual.eps) ? '최근 연간 EPS가 0 이하이므로 PER을 계산하지 않습니다.'
    : !positive(currentPrice) ? '가격 자료가 없습니다.'
    : !currentCompatibility.compatible ? currentCompatibility.reason : null;
  const valuation = {
    method:'annual_actual',status:reason ? 'unavailable' : 'ok',reason,
    per:reason ? null : currentPrice / latestAnnual.eps,
    eps:finite(latestAnnual?.eps) ? latestAnnual.eps : null,year:latestAnnual?.year || null,
    price:positive(currentPrice) ? currentPrice : null,asOf:useQuote ? isoDate(quote.asOf) : currentPriceDate,
    observedAt:useQuote ? quote.observedAt || null : null,
    label:latestAnnual ? `${latestAnnual.year}년 연간 실적 PER` : '연간 실적 PER',
    adjustmentVerified:currentCompatibility.verified,source:latestAnnual?.epsSource || latestAnnual?.source || null
  };
  const cutoffDate = anchor ? new Date(`${anchor}T00:00:00Z`) : null;
  if (cutoffDate) {
    const month = cutoffDate.getUTCMonth();
    cutoffDate.setUTCFullYear(cutoffDate.getUTCFullYear() - 5);
    if (cutoffDate.getUTCMonth() !== month) cutoffDate.setUTCDate(0);
  }
  const cutoff = cutoffDate?.toISOString().slice(0,10);
  const calendarAnnual = eligibleAnnual.filter(row=>row.periodEnd.endsWith('-12-31') && (row.fiscalMonth == null || row.fiscalMonth === 12));
  const byYear = new Map(calendarAnnual.map(row=>[row.year,row]));
  const latestCalendar = calendarAnnual.at(-1);
  const points = prices.filter(row=>(!anchor || row.date <= anchor) && (!cutoff || row.date >= cutoff)).map(price => {
    const year = Number(price.date.slice(0,4));
    const row = byYear.get(year) || (year === Number(anchor?.slice(0,4)) && latestCalendar && price.date > latestCalendar.periodEnd ? latestCalendar : null);
    const match = row ? compatibility(row,price,price.date,bundle) : {compatible:false,verified:false};
    const usable = row && positive(row.eps) && match.compatible;
    return {date:price.date,price:price.close,eps:finite(row?.eps) ? row.eps : null,year:row?.year || null,
      values:MULTIPLES.map(multiple=>usable ? row.eps * multiple : null),
      adjustmentVerified:usable ? match.verified : false,
      reason:!row ? '해당 연도의 실제 EPS 없음' : !positive(row.eps) ? 'EPS 0 이하 또는 자료 충돌' : !match.compatible ? match.reason : null};
  });
  const usablePoints = points.filter(point=>point.values.some(finite));
  const hasUnverified = usablePoints.some(point=>!point.adjustmentVerified);
  const bandReason = !prices.length ? '과거 가격 자료가 없습니다.' : !calendarAnnual.length ? '밴드 계산에 사용할 12월 결산 연간 실제 EPS가 없습니다.'
    : !usablePoints.length ? '선택 기간에 양수 EPS와 비교 가능한 가격 자료가 없습니다.' : null;
  const note = '연간 실제 EPS × 배수로 계산한 참고 가격입니다. 과거 연도에는 해당 연도의 사후 확정 EPS를 사용하고, 현재 연도는 최근 연간 EPS를 사용합니다. 당시 투자 판단을 재현한 차트는 아닙니다.' +
    (hasUnverified ? ' 가격·EPS의 주식분할 조정 일치는 미확인입니다.' : '');
  return {valuation,perBand:{status:bandReason ? 'unavailable' : 'ok',method:'annual_actual',multiples:[...MULTIPLES],points,
    reason:bandReason,note,adjustmentVerified:usablePoints.length > 0 && !hasUnverified,
    from:points[0]?.date || null,to:points.at(-1)?.date || null}};
}
