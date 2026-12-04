import { niceScale } from './chart-model.mjs';
const validDate = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value;
const positive = value => typeof value === 'number' && Number.isFinite(value) && value > 0;
const safe = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

// Only explicitly sourced historical 12m-forward observations are admissible.
// Annual EPS, today's estimates and realised profits are never substituted.
export function forwardHistory(snapshot, asOf = new Date().toISOString().slice(0,10)) {
  const source = snapshot?.historicalForwardPer;
  const start = '2021-01-01', end = validDate(asOf) && asOf >= start ? asOf : start;
  const unavailable = {start,end,points:[],status:'unavailable',latest:null,source:source?.source || null,
    reason:'2021년 1월 이후 당시의 12개월 선행 PER 원자료를 아직 확보하지 못했습니다. 미확보 기간은 비워둡니다.'};
  if (source?.basis !== '12m_forward' || source?.pointInTime !== true || !/^https?:\/\//.test(source?.source?.url || '')) return unavailable;
  const dates = new Map();
  for (const row of source.points || []) {
    if (!validDate(row.date) || row.date < start || row.date > end) continue;
    const per = positive(row.per) ? row.per : null;
    dates.set(row.date, dates.has(row.date) && dates.get(row.date) !== per ? null : per);
  }
  const points = [...dates].sort(([a],[b])=>a.localeCompare(b)).map(([date,per])=>({date,per}));
  const available = points.filter(row=>positive(row.per));
  return {...unavailable,points,status:available.length?'ok':'unavailable',latest:available.at(-1)||null,
    reason:available.length ? '각 날짜 당시의 12개월 선행 PER · 미확보·적자 구간은 연결하지 않습니다.' : unavailable.reason};
}

export function renderForwardHistory(history) {
  const width=960,height=290,left=52,right=22,top=18,bottom=36;
  const first=Date.parse(history.start),last=Date.parse(history.end);
  const x=date=>left+(Date.parse(date)-first)/Math.max(1,last-first)*(width-left-right);
  const values=history.points.map(p=>p.per).filter(positive);
  const axis=niceScale(values.length?values:[0,20],{minimumStep:1});
  const y=value=>top+(height-top-bottom)*(1-(value-axis.min)/(axis.max-axis.min));
  let svg=`<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="2021년 이후 12개월 선행 PER 추이"><title>${safe(history.reason)}</title><text x="${left}" y="12">배</text>`;
  for(const tick of axis.ticks) svg+=`<line x1="${left}" x2="${width-right}" y1="${y(tick)}" y2="${y(tick)}" stroke="#e7edf4"/><text x="${left-10}" y="${y(tick)+4}" text-anchor="end">${tick}</text>`;
  for(let year=2021;year<=Number(history.end.slice(0,4));year++)svg+=`<text x="${x(year+'-01-01')}" y="${height-10}" text-anchor="middle">${year}</text>`;
  let segment=[],previous=null;
  const flush=()=>{if(segment.length>1)svg+=`<polyline data-series="12m-forward-per" points="${segment.join(' ')}" fill="none" stroke="#2563eb" stroke-width="2.6"/>`;segment=[];};
  for(const p of history.points){
    if(!positive(p.per)){flush();previous=null;continue;}
    if(previous && Date.parse(p.date)-Date.parse(previous)>35*86400000)flush();
    segment.push(`${x(p.date)},${y(p.per)}`);
    svg+=`<circle cx="${x(p.date)}" cy="${y(p.per)}" r="2" fill="#2563eb"><title>${p.date} · ${p.per.toFixed(2)}배</title></circle>`;
    previous=p.date;
  }
  flush();
  if(!values.length)svg+=`<text x="${width/2}" y="${height/2-5}" text-anchor="middle" class="history-empty-label">과거 12M 선행 PER 원자료 미확보</text><text x="${width/2}" y="${height/2+23}" text-anchor="middle">실제 데이터가 확보된 구간만 표시합니다</text>`;
  return svg+'</svg>';
}
