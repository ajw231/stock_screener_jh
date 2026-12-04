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

function compatibility(row, price, date, bundle, metric='eps') {
  const earningsBasis = metric==='bps' ? basisTag(row.bpsShareBasis || row.shareBasis) : epsBasis(row), tradingBasis = priceBasis(price,bundle);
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
  const rows = (Array.isArray(bundle.valuationActuals) ? bundle.valuationActuals : Array.isArray(bundle.financials) ? bundle.financials : []).filter(row =>
    row?.frequency === 'annual' && row.status === 'actual' && Number.isInteger(row.year) &&
    row.currency === 'KRW' && isoDate(row.periodEnd) &&
    (!(bundle.valuationBasis || bundle.company?.basis) || !row.basis || (bundle.valuationBasis || bundle.company.basis) === row.basis));
  const grouped = new Map();
  for (const row of rows) {
    const existing = grouped.get(row.year);
    if (!existing) grouped.set(row.year,row);
    else {
      const previousDate = isoDate(existing.asOf), nextDate = isoDate(row.asOf);
      if (previousDate && nextDate && previousDate !== nextDate) {
        if (nextDate > previousDate) grouped.set(row.year,row);
      } else if (existing.eps !== row.eps || existing.bps !== row.bps || existing.periodEnd !== row.periodEnd || existing.basis !== row.basis) {
        // An ambiguous duplicate must not silently choose whichever file was read last.
        grouped.set(row.year,{...existing,eps:null,bps:null,conflicting:true});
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
    : !finite(latestAnnual.eps) ? '최근 연간 EPS 자료가 없습니다.'
    : !positive(latestAnnual.eps) ? '최근 연간 EPS가 0 이하이므로 PER을 계산하지 않습니다.'
    : !positive(currentPrice) ? '가격 자료가 없습니다.'
    : !currentCompatibility.compatible ? currentCompatibility.reason : null;
  const valuation = {
    method:'annual_actual',basis:latestAnnual?.basis || null,status:reason ? 'unavailable' : 'ok',reason,
    per:reason ? null : currentPrice / latestAnnual.eps,
    eps:finite(latestAnnual?.eps) ? latestAnnual.eps : null,year:latestAnnual?.year || null,
    price:positive(currentPrice) ? currentPrice : null,asOf:useQuote ? isoDate(quote.asOf) : currentPriceDate,
    observedAt:useQuote ? quote.observedAt || null : null,
    label:latestAnnual ? `${latestAnnual.year}년 연간 실적 PER` : '연간 실적 PER',
    adjustmentVerified:currentCompatibility.verified,source:latestAnnual?.epsSource || latestAnnual?.source || null
  };
  const cutoff = '2021-01-01';
  // Fiscal years are defined by their end month. Only the unfinished fiscal year
  // may use the latest completed year; missing older years are never backfilled.
  const fiscalYear = (date,month) => Number(date.slice(0,4)) + (Number(date.slice(5,7))>month ? 1 : 0);
  const build = metric => {
    const label=metric==='eps'?'PER':'PBR', divisor=metric==='eps'?'EPS':'BPS';
    const fiscalMonth=latestAnnual?.fiscalMonth || Number(latestAnnual?.periodEnd?.slice(5,7)) || 12;
    const latestYear=anchor ? fiscalYear(anchor,fiscalMonth) : null;
    const annualMap=new Map(eligibleAnnual.map(row=>[row.year,row]));
    const entries=prices.filter(row=>row.date>=cutoff && (!anchor || row.date<=anchor)).map(price=>{
      const year=fiscalYear(price.date,fiscalMonth);
      const row=annualMap.get(year) || (year===latestYear && latestAnnual?.year===year-1 ? latestAnnual : null);
      const match=row ? compatibility(row,price,price.date,bundle,metric) : {compatible:false,verified:false};
      const usable=positive(row?.[metric]) && match.compatible;
      return {date:price.date,price:price.close,[metric]:finite(row?.[metric])?row[metric]:null,year:row?.year || null,
        ratio:usable?price.close/row[metric]:null,adjustmentVerified:usable&&match.verified,
        reason:!row?`해당 회계연도 실제 ${divisor} 없음`:!positive(row[metric])?`${divisor} 0 이하 또는 자료 없음`:!match.compatible?match.reason:null};
    });
    const ratios=entries.map(row=>row.ratio).filter(positive).sort((a,b)=>a-b);
    const multiples=metric==='eps' ? [...MULTIPLES] : [0.5,1,1.5,2,3];
    // Keep five readable guide lines, centred around this company's own history.
    if(ratios.length>=12){
      const low=ratios[Math.floor((ratios.length-1)*.1)],high=ratios[Math.floor((ratios.length-1)*.9)];
      const raw=Math.max((high-low)/4,high/20,.01);
      const power=10**Math.floor(Math.log10(raw));
      const step=([1,2,5,10].find(n=>n*power>=raw)||10)*power;
      const start=Math.max(step,Math.floor(low/step)*step);
      multiples.splice(0,5,...Array.from({length:5},(_,i)=>Number((start+i*step).toPrecision(10))));
    }
    entries.forEach(row=>row.values=multiples.map(n=>positive(row.ratio)?row[metric]*n:null));
    const check=latestAnnual?compatibility(latestAnnual,currentPriceMetadata,currentPriceDate,bundle,metric):{compatible:false,verified:false};
    const current=positive(currentPrice)&&positive(latestAnnual?.[metric])&&check.compatible?currentPrice/latestAnnual[metric]:null;
    // Current price observation is not included in the historical percentile.
    const past=entries.filter(row=>positive(row.ratio)&&(!currentPriceDate||row.date<currentPriceDate)).map(row=>row.ratio);
    const percentile=positive(current)&&past.length>=12 ? 100*past.filter(n=>n<=current).length/past.length : null;
    const explanation=`과거에는 해당 회계연도 사후 확정 ${divisor}, 진행 중인 회계연도에는 직전 연간 ${divisor}를 사용합니다. 당시 알려진 정보만으로 계산한 지표가 아닙니다. 가격·주당지표의 주식분할 조정 일치는 미확인일 수 있습니다.`;
    return {metric,method:'annual_actual',basis:latestAnnual?.basis || null,label:`실적 기준 ${label}`,status:ratios.length?'ok':'unavailable',
      reason:ratios.length?null:`양수인 실제 ${divisor}와 주가가 겹치는 구간이 없습니다.`,
      current,currentYear:latestAnnual?.year || null,asOf:currentPriceDate,percentile,sampleCount:past.length,
      min:ratios[0]??null,max:ratios.at(-1)??null,multiples,points:entries,note:explanation,
      adjustmentVerified:!!ratios.length&&entries.filter(row=>positive(row.ratio)).every(row=>row.adjustmentVerified),
      source:latestAnnual?.[`${metric}Source`] || latestAnnual?.source || null,from:cutoff,to:anchor};
  };
  const perBand=build('eps'),pbrBand=build('bps');
  valuation.pbr=pbrBand.current;
  valuation.bps=finite(latestAnnual?.bps)?latestAnnual.bps:null;
  valuation.perPercentile=perBand.percentile;valuation.pbrPercentile=pbrBand.percentile;
  valuation.pbrReason=pbrBand.current===null ? '양수인 최근 연간 BPS와 비교 가능한 주가가 없습니다.' : null;
  return {valuation,perBand,pbrBand};
}
