const finite = v => typeof v === 'number' && Number.isFinite(v);
const date = v => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) && Number.isFinite(Date.parse(v)) ? v : null;

// Annual public estimates, NOT a historical point-in-time or rolling 12m series.
// A missing accounting basis may be displayed explicitly, never relabelled CFS.
export function estimateValuation(bundle={}) {
  const source=bundle.forecasts || {}, all=source.rows || [];
  const observed=date(source.asOf)||date(source.observedAt?.slice(0,10))||date(bundle.quote?.asOf)||date(bundle.checkedAt);
  const eligible=all.filter(r=>r.status==='estimate'&&r.currency==='KRW'&&Number.isInteger(r.year)&&(!r.basis||!bundle.company?.basis||r.basis===bundle.company.basis)&&(!observed||r.year>=Number(observed.slice(0,4))));
  const grouped=new Map();
  for(const row of eligible){if(!grouped.has(row.year))grouped.set(row.year,row);else grouped.set(row.year,null);}
  const rows=[...grouped.entries()].sort(([a],[b])=>a-b).slice(0,3).map(([year,row])=>row||{year,eps:null,bps:null,status:'estimate'});
  const prices=(bundle.prices || []).filter(p=>date(p.date)&&finite(p.close)&&p.close>0&&(!observed||p.date<=observed)).sort((a,b)=>a.date.localeCompare(b.date));
  const latest=prices.at(-1),quote=bundle.quote;
  const useQuote=finite(quote?.price)&&quote.price>0&&(!observed||!date(quote.asOf)||quote.asOf<=observed)&&(!latest||!date(quote.asOf)||quote.asOf>=latest.date);
  const price=useQuote?quote.price:latest?.close??null;
  const asOf=useQuote?date(quote.asOf):latest?.date;
  const selected=rows.find(r=>r.year>Number(observed?.slice(0,4))) || rows[0];
  const basis=source.basis || selected?.basis || null;
  const make=(metric,multiples)=>{
    const points=rows.map(r=>({date:date(r.periodEnd)||`${r.year}-12-31`,year:r.year,status:'estimate',
      [metric]:finite(r[metric])?r[metric]:null,values:multiples.map(m=>finite(r[metric])&&r[metric]>0?r[metric]*m:null)}));
    const available=points.some(p=>p.values.some(finite));
    return {status:available?'ok':'unavailable',method:'annual_estimate',metric,multiples,points,currentPrice:price,priceAsOf:asOf,
      asOf:source.asOf || null,observedAt:source.observedAt || null,basis,
      reason:available?null:rows.length?`양수인 예상 ${metric.toUpperCase()}가 없습니다.`:'아직 공개 전망치를 수집하지 못했거나 해당 종목에 제공되지 않습니다.',
      note:`공개된 연간 예상 ${metric.toUpperCase()} × 배수입니다. 과거 12개월 선행 밴드가 아니며, 현재 전망에 따른 연도별 참고 가격입니다.`+(!basis?' 연결·별도 기준은 원문에 미표기입니다.':''),source:source.source || null};
  };
  return {estimateValuation:{method:'annual_estimate',year:selected?.year||null,price,asOf,basis,
    per:price&&finite(selected?.eps)&&selected.eps>0?price/selected.eps:null,
    pbr:price&&finite(selected?.bps)&&selected.bps>0?price/selected.bps:null,
    source:source.source||null},estimatePerBand:make('eps',[5,10,15,20,25]),estimatePbrBand:make('bps',[.5,1,1.5,2,3])};
}
