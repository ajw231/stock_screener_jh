import { niceScale } from './chart-model.mjs';
// Price curves use actual annual EPS. The calculation is a retrospective view,
// not historical analyst estimates or a point-in-time trading backtest.
export function renderPerBand(band) {
  const numeric = value => typeof value === 'number' && Number.isFinite(value);
  const safe = value => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));
  const estimate=band?.method==='annual_estimate', metric=band?.metric || 'eps';
  const label=estimate?`예상 ${metric==='bps'?'PBR':'PER'} 밴드`:'실적 기준 PER 밴드';
  const emptyBand = reason => `<div class="empty"><strong>${label}</strong><span>${safe(reason || '연간 EPS와 주가가 확보되면 표시합니다.')}</span></div>`;
  if (band?.status !== 'ok' || !['annual_actual','annual_estimate'].includes(band.method)) return emptyBand(band?.reason);
  const multiples = (band.multiples || []).filter(value=>numeric(value) && value>0);
  const rows = (band.points || []).filter(row=>/^\d{4}-\d{2}-\d{2}$/.test(row.date || '') && Number.isFinite(Date.parse(row.date))).sort((a,b)=>a.date.localeCompare(b.date));
  if (!rows.length || !multiples.length) return emptyBand();
  const colors = ['#14a6a0','#3976ee','#7657d5','#df8a19','#e45f81'];
  const bandValue = (row,index) => numeric(row[metric]) && row[metric]>0 && numeric(row.values?.[index]) && row.values[index]>0 ? row.values[index] : null;
  const series = multiples.map((multiple,index)=>({label:`${multiple}배`,color:colors[index%colors.length],kind:'band',values:rows.map(row=>bandValue(row,index))}));
  series.push({label:estimate?'현재 주가 기준선':'주가',color:'#172d4f',kind:'price',values:rows.map(row=>estimate?(numeric(band.currentPrice)&&band.currentPrice>0?band.currentPrice:null):(numeric(row.price)&&row.price>0?row.price:null))});
  const numbers = series.flatMap(item=>item.values).filter(numeric);
  if (!numbers.length || !series.some(item=>item.kind==='band' && item.values.some(numeric))) return emptyBand('양수인 연간 EPS가 있는 구간에서만 밴드를 표시합니다.');
  const width=640,height=270,left=66,right=15,top=22,bottom=30;
  const plotWidth=width-left-right,plotHeight=height-top-bottom;
  const axis=niceScale(numbers,{minimumStep:10}), maximum=axis.max;
  const first=Date.parse(rows[0].date),last=Date.parse(rows.at(-1).date);
  const x=index=>first===last?left+plotWidth/2:left+(Date.parse(rows[index].date)-first)/(last-first)*plotWidth;
  const y=value=>top+plotHeight-value/maximum*plotHeight;
  const format=value=>value.toLocaleString('ko-KR',{maximumFractionDigits:0});
  let svg=`<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${label}"><title>${safe(estimate?band.note:'해당 연도 실제 EPS에 배수를 곱한 참고 가격과 주가. 적자·EPS 누락 구간은 밴드가 끊깁니다.')}</title>`;
  svg+=`<text x="${left}" y="13" text-anchor="start">원</text>`;
  for(const value of axis.ticks){
    const position=y(value);
    svg+=`<line x1="${left}" x2="${width-right}" y1="${position}" y2="${position}" stroke="#e9eef1"/><text x="${left-9}" y="${position+4}" text-anchor="end">${format(value)}</text>`;
  }
  for(const item of series){
    let segment=[];
    const flush=()=>{
      if(segment.length>1) svg+=`<polyline data-series="${safe(item.label)}" class="per-band-line ${item.kind}" points="${segment.join(' ')}" fill="none" stroke="${item.color}" stroke-width="${item.kind==='price'?2.8:1.8}"${estimate&&item.kind==='band'?' stroke-dasharray="6 4"':''}/>`;
      if(segment.length===1){const [cx,cy]=segment[0].split(',');svg+=`<circle data-series="${safe(item.label)}" cx="${cx}" cy="${cy}" r="2.3" fill="${item.color}"/>`;}
      segment=[];
    };
    item.values.forEach((value,index)=>{if(numeric(value))segment.push(`${x(index)},${y(value)}`);else flush();});
    flush();
  }
  const labels=[...new Set([0,...rows.map((row,index)=>index&&row.date.slice(0,4)!==rows[index-1].date.slice(0,4)?index:null).filter(index=>index!==null),rows.length-1])];
  const shown=labels.filter((index,position)=>position===0 || position===labels.length-1 || x(index)-x(labels[position-1])>50);
  for(const index of shown)svg+=`<text x="${x(index)}" y="${height-8}" text-anchor="middle">${safe(estimate?rows[index].year+'E':rows[index].date.slice(2,7))}</text>`;
  svg+='</svg>';
  return svg+`<div class="per-band-legend">${series.filter(item=>item.values.some(numeric)).map((item,index)=>`<span><i style="background:${item.color}"></i>${safe(item.label)}</span>`).join('')}</div>`;
}
