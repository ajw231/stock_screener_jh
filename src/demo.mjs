// Entirely synthetic fixtures. None of these issuers or figures represents an investment.
export const demoCompanies=[
  {ticker:'DEMO01',name:'예시전자',market:'가상 기업',sector:'반도체',basis:'CFS'},
  {ticker:'DEMO02',name:'예시바이오',market:'가상 기업',sector:'바이오',basis:'CFS'},
  {ticker:'DEMO03',name:'예시리테일',market:'가상 기업',sector:'소비재',basis:'CFS'}
];
export function makeDemo(company) {
  const index=demoCompanies.findIndex(c=>c.ticker===company.ticker);
  const base=[8600,1500,3400][index]*1e8, growth=[1.16,1.32,1.12][index];
  const record=(year,quarter=null)=>{
    const shift=year-2021;
    const seasonal=quarter?([.21,.23,.25,.31][quarter-1]):1;
    const revenue=Math.round(base*Math.pow(growth,shift)*seasonal);
    const margin=index===1?-.18+shift*.055:.105+shift*.009+(index===2?.025:0);
    const operatingProfit=Math.round(revenue*margin),netIncome=Math.round(operatingProfit*.79);
    return {year,quarter,frequency:quarter?'quarterly':'annual',period:quarter?`${year}Q${quarter}`:String(year),basis:'CFS',currency:'KRW',provider:'synthetic',revenue,grossProfit:Math.round(revenue*(.31+shift*.013)),operatingProfit,netIncome,netIncomeParent:Math.round(netIncome*.95),cash:Math.round(base*(.20+shift*.07)),liabilities:Math.round(base*(.66+shift*.03)),equity:Math.round(base*(.85+shift*.13))};
  };
  const financials=[];
  for(let y=2021;y<=2025;y++) financials.push(record(y));
  for(let y=2022;y<=2026;y++) for(let q=1;q<=4;q++) if(y<2026||q<=3)financials.push(record(y,q));
  const rows=[];
  for(let year=2025;year<=2028;year++) {const r=record(year);rows.push({...r,status:year===2025?'actual':'estimate',eps:Math.round(3100*Math.pow(1.18,year-2025)),bps:Math.round(33000*Math.pow(1.14,year-2025))});}
  const price=[65400,39200,28700][index];
  for(const row of financials){
    const month=row.quarter ? row.quarter*3 : 12;
    row.status='actual';row.fiscalMonth=12;
    row.periodEnd=`${row.year}-${String(month).padStart(2,'0')}-${new Date(Date.UTC(row.year,month,0)).getUTCDate()}`;
    if(row.frequency==='annual'){row.eps=Math.round(row.netIncomeParent/1e7);row.epsShareBasis='synthetic_fixed';}
  }
  const prices=Array.from({length:24},(_,i)=>({date:`${2025+Math.floor(i/12)}-${String(i%12+1).padStart(2,'0')}-01`,close:Math.round(price*(.75+.25*i/23+.03*Math.sin(i))),priceBasis:'synthetic_fixed'}));
  const forecasts={provider:'synthetic',sourceKind:'demo',label:'가상 추정치 · 실제 컨센서스 아님',asOf:'2026-12-01',status:'demo',rows,forward12m:{method:'provider_12m',provider:'synthetic',sourceKind:'demo',asOf:'2026-12-01',shareBasis:'synthetic_fixed',eps:price/[15.2,22.6,10.4][index],bps:price/[1.8,3.6,1.2][index]}};
  const history=[];
  for(let i=0;i<24;i++) {const y=2025+Math.floor(i/12),m=i%12+1;history.push({asOf:`${y}-${String(m).padStart(2,'0')}-01`,per:[18,28,12][index]-i*.12+Math.sin(i*.8)*1.6,pbr:[2.2,4.3,1.4][index]-i*.018+Math.sin(i*.8)*.14,provider:'synthetic',sourceKind:'demo',status:'ok'});}
  history[history.length-1]={...history.at(-1),per:price/forecasts.forward12m.eps,pbr:price/forecasts.forward12m.bps};
  const profiles = [
    {headline:'메모리와 전자부품을 공급하는 가상 반도체 기업',summary:'서버·모바일용 메모리와 산업용 전자부품을 개발·생산하는 기업을 가정했습니다. 기업 개요와 매출 구성을 살펴보기 위한 화면 샘플입니다.',businessModel:'고객사에 메모리와 전자부품을 공급해 제품 매출이 발생하는 구조를 가정했습니다.',businesses:[{name:'메모리',description:'서버·모바일용 메모리 제품'},{name:'전자부품',description:'산업용 전자부품 및 모듈'},{name:'기타',description:'기타 제품 및 서비스'}]},
    {headline:'전문의약품과 기술이전 사업을 하는 가상 바이오 기업',summary:'자체 개발 의약품을 판매하고 파트너사와 기술이전 계약을 맺는 기업을 가정했습니다. 모든 제품과 사업 설명은 예시입니다.',businessModel:'의약품 판매와 기술이전 수익, 원료 공급으로 매출이 발생하는 구조를 가정했습니다.',businesses:[{name:'의약품 판매',description:'주요 전문의약품 직접판매'},{name:'기술이전',description:'계약금·마일스톤·로열티'},{name:'원료 공급',description:'파트너사에 원료의약품 공급'}]},
    {headline:'의류와 생활용품을 판매하는 가상 소비재 기업',summary:'자체 브랜드의 의류·신발·생활용품을 기획해 온·오프라인으로 판매하는 기업을 가정했습니다. 브랜드와 수치는 모두 가상입니다.',businessModel:'제품 기획과 외주 생산을 거쳐 자사몰 및 오프라인 유통망에서 상품을 판매하는 구조를 가정했습니다.',businesses:[{name:'의류',description:'캐주얼 의류 제품'},{name:'신발·용품',description:'신발과 패션 용품'},{name:'생활용품',description:'일상 생활용품'}]}
  ];
  const details = [
    ['메모리 사업은 서버·모바일 기기에 쓰이는 제품을, 전자부품 사업은 산업용 모듈과 부품을 공급하는 것으로 설정했습니다. 최종 소비자보다 기기를 생산하는 기업 고객을 주된 판매 대상으로 가정했습니다.', '제품을 개발·생산한 뒤 고객사에 공급하면서 매출이 발생합니다. 아래 사업 설명에서는 제품군의 차이를, 실적 대시보드에서는 해당 분기의 제품별 매출 비중과 수익성을 확인할 수 있습니다.'],
    ['자체 개발한 전문의약품은 직접 판매하고, 일부 지역에서는 파트너사에 판매·개발 권리를 제공하는 구조를 가정했습니다. 제품 판매와 기술이전은 매출이 발생하는 방식이 서로 다른 사업으로 설정했습니다.', '직접판매 매출 외에 계약금·마일스톤·로열티와 원료의약품 공급 매출을 가정했습니다. 아래 매출 구성에서는 이 항목들이 분기 총매출에서 차지하는 비중을 구분해 보여줍니다.'],
    ['의류, 신발·패션 용품, 생활용품을 기획한 뒤 외주 생산해 판매하는 기업으로 설정했습니다. 자사몰과 오프라인 유통망을 통해 최종 소비자에게 제품을 판매하는 구조를 가정했습니다.', '사업은 판매 채널이 아니라 제품군을 기준으로 나누었습니다. 아래 주요 사업 설명과 최근 분기 매출 구성을 함께 보면 어떤 제품에서 매출이 발생하는지 확인할 수 있습니다.']
  ];
  const profile={...profiles[index],details:details[index],checkedAt:'2026-12-01',sourceKind:'demo',sources:[{label:'화면 확인용 가상 기업 설명'}]};
  const shares=[[.64,.25,.11],[.82,.13,.05],[.76,.18,.06]][index],totalRevenue=record(2026,3).revenue;
  const amounts=shares.map(share=>Math.round(totalRevenue*share));amounts[amounts.length-1]=totalRevenue-amounts.slice(0,-1).reduce((a,b)=>a+b,0);
  const revenueMix={status:'demo',year:2026,quarter:3,period:'2026Q3',periodType:'quarter',basis:'CFS',currency:'KRW',dimension:'사업별',measure:'externalRevenue',totalRevenue,segments:profile.businesses.map((business,i)=>({name:business.name,revenue:amounts[i]})),sourceLabel:'화면 확인용 가상 매출 구성',checkedAt:'2026-12-01',note:'가상 수치 · 3분기 단독 매출 기준'};
  return {bundle:{company,profile,revenueMix,prices,priceBasis:'synthetic_fixed',mode:'demo',capturedAt:'2026-12-01T00:00:00.000Z',quote:{price,marketCap:price*1e8,asOf:'2026-12-01',shareBasis:'synthetic_fixed',provider:'synthetic'},financials,forecasts,issues:[]},history};
}
