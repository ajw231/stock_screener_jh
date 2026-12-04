const finite = n => typeof n === 'number' && Number.isFinite(n);
const safe = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const format = (v, digits=1) => finite(v) ? v.toLocaleString('ko-KR',{maximumFractionDigits:digits}) : '—';

// One amount unit per company, shared by KPIs, charts, tables and CSV exports.
export function amountUnit(snapshot) {
  const rows = [...(snapshot?.financials || []), ...(snapshot?.forecasts?.rows || [])];
  const annual = rows.filter(r => r.frequency !== 'quarterly' && finite(r.revenue));
  return annual.some(r => r.revenue > 1e13)
    ? {divisor:1e12,label:'조원',digits:2}
    : {divisor:1e9,label:'십억원',digits:1};
}

export function niceScale(values, {minimumStep=0.1}={}) {
  const numbers=values.filter(finite);
  const min=Math.min(0,...numbers), max=Math.max(0,...numbers);
  if(min===max) return {min:0,max:1,step:0.25,ticks:[0,.25,.5,.75,1]};
  const raw=(max-min)/4, power=10**Math.floor(Math.log10(raw));
  let step=Math.max(minimumStep,max-min>=10?10:0,[1,2,5,10].find(n=>n*power>=raw)*power);
  let low=Math.floor(min/step)*step, high=Math.ceil(max/step)*step;
  // Use pleasant decimal ticks, including on the independent percentage axis.
  const clean=n=>Number(n.toPrecision(12));
  const ticks=[];
  for(let v=low;v<=high+step/100;v+=step)ticks.push(clean(v));
  return {min:clean(low),max:clean(high),step:clean(step),ticks};
}

export function financialChart(rows, barKey, lineKey, {unit={divisor:1e9,label:'십억원',digits:1},id='financial',lineUnit='%',lineName='',barName=''}={}) {
  if(!rows.some(r=>finite(r[barKey])||finite(r[lineKey])))return '<div class="empty"><strong>표시할 데이터가 없습니다</strong><span>해당 항목의 공개 자료가 없습니다.</span></div>';
  const w=480,h=245,left=64,right=53,top=24,bottom=35,pw=w-left-right,ph=h-top-bottom;
  const bars=rows.map(r=>finite(r[barKey])?r[barKey]/unit.divisor:null), lines=rows.map(r=>r[lineKey]);
  const br=niceScale(bars),lr=niceScale(lines),hasLines=lines.some(finite);
  const y=(v,r)=>top+ph-(v-r.min)/(r.max-r.min)*ph,x=i=>left+pw*(i+.5)/rows.length;
  const text=(tx,ty,v,anchor='end')=>`<text x="${tx}" y="${ty}" text-anchor="${anchor}">${safe(v)}</text>`;
  const pattern=`estimate-${id.replace(/[^a-z0-9-]/gi,'')}`;
  let svg=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${safe(barName+' · '+lineName)}"><title>${safe(barName)}: 실적은 단색, 추정은 빗금. ${safe(lineName)}: 실적은 실선, 추정은 점선.</title><defs><pattern id="${pattern}" width="7" height="7" patternUnits="userSpaceOnUse"><rect width="7" height="7" fill="#e7efff"/><path d="M-2 2L2-2M0 7L7 0M5 9L9 5" stroke="#3976ee" stroke-width="1.4"/></pattern></defs>`;
  for(const value of br.ticks){const py=y(value,br);svg+=`<line x1="${left}" x2="${w-right}" y1="${py}" y2="${py}" stroke="#e8edf5"/>`+text(left-9,py+4,format(value,2));}
  if(hasLines)for(const value of lr.ticks)svg+=text(w-right+9,y(value,lr)+4,format(value,2),'start');
  svg+=text(left,12,unit.label,'start');if(hasLines)svg+=text(w-right,12,lineUnit);
  const firstEstimate=rows.findIndex(r=>r.status==='estimate');
  if(firstEstimate>=0){const boundary=left+pw*firstEstimate/rows.length;svg+=`<line x1="${boundary}" x2="${boundary}" y1="${top}" y2="${top+ph}" stroke="#9badc8" stroke-dasharray="3 4"/>`;}
  const bw=Math.min(32,pw/rows.length*.57);
  bars.forEach((v,i)=>{if(!finite(v))return;const estimate=rows[i].status==='estimate';svg+=`<rect data-status="${estimate?'estimate':'actual'}" x="${x(i)-bw/2}" y="${Math.min(y(0,br),y(v,br))}" width="${bw}" height="${Math.abs(y(0,br)-y(v,br))}" rx="3" fill="${estimate?`url(#${pattern})`:'#3976ee'}"${estimate?' stroke="#3976ee" stroke-width=".8"':''}><title>${safe(rows[i].label)} ${safe(barName)} ${format(v,unit.digits)}${unit.label}</title></rect>`;});
  // A segment touching an estimate is estimated. Missing rows always break it.
  lines.forEach((v,i)=>{if(!finite(v))return;if(i&&finite(lines[i-1])){const estimate=rows[i].status==='estimate'||rows[i-1].status==='estimate';svg+=`<path data-status="${estimate?'estimate':'actual'}" d="M${x(i-1)} ${y(lines[i-1],lr)}L${x(i)} ${y(v,lr)}" fill="none" stroke="#d57516" stroke-width="2.4"${estimate?' stroke-dasharray="5 4"':''}/>`;}svg+=`<circle cx="${x(i)}" cy="${y(v,lr)}" r="3.2" fill="${rows[i].status==='estimate'?'#fff':'#d57516'}" stroke="#d57516" stroke-width="1.5"><title>${safe(rows[i].label+' '+lineName)} ${format(v,1)}${safe(lineUnit)}</title></circle>`;});
  rows.forEach((r,i)=>svg+=text(x(i),h-10,r.label,'middle'));
  return svg+'</svg>';
}

export function companyLogo(company) {
  const ticker=company?.ticker || '';
  const placeholder='<svg class="logo-placeholder" viewBox="0 0 32 32" aria-label="기업 로고 미제공"><path d="M7 28V8l12-4v24M19 13h6v15M4 28h24M11 11h3m-3 5h3m-3 5h3m7-4h1m-1 5h1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
  if(!/^[0-9A-Z]{6}$/.test(ticker))return placeholder;
  return `<img class="company-logo" src="https://ssl.pstatic.net/imgstock/fn/real/logo/stock/Stock${ticker}.svg" alt="${safe(company.name)} 로고" loading="lazy" referrerpolicy="no-referrer">`+placeholder;
}
