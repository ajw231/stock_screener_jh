// Manually verified public snapshots, not an API or a live feed.
// Amounts from filings are KRW; IR quarters are rounded to KRW 100 million.
const filing2025 = { label: '2025 사업보고서 · 연결 재무제표', url: 'https://kind.krx.co.kr/external/2026/03/18/000999/20260318004792/11011.htm' };
const filing2022 = { label: '2022 연결 재무제표 · 주총 공시', url: 'https://kind.krx.co.kr/external/2023/03/09/000393/20230309001201/00660.htm' };
const ir = { label: 'SK바이오팜 2026년 3분기 IR · 4쪽', url: 'https://www.skbp.com/kor/invest/presentationView.do?boardSeq=122' };
const broker = { label: '하나증권 · 2026-11-06 보고서', url: 'https://file.hanaw.com/download/research/FileServer/WEB/industry/enterprise/2026/11/05/261106_Skbio_3Q26re.pdf' };

export function publicSnapshot(company) {
  if (company.ticker !== '326030') return null;
  const annual = [
    [2021,418644529122,396308534722,94958200240,64845640322,null,225922278257,199464892917,444187446379],
    [2022,246179120020,208410986425,-131078028191,-139430877684,null,104059702567,347680678987,316560460441],
    [2023,354891555524,320809058306,-37522197049,-35379488498,-32882849242,239700042448,402219382621,320951194568],
    [2024,547596283214,504495368894,96339659521,226973435375,240738037875,322806911402,462826530311,573984249312],
    [2025,706740960308,663839535134,203938471064,253253847619,266950497803,307770519305,372039049706,826269525829]
  ].map(([year,revenue,grossProfit,operatingProfit,netIncome,netIncomeParent,cash,liabilities,equity]) => ({
    year,quarter:null,period:String(year),frequency:'annual',status:'actual',basis:'CFS',currency:'KRW',
    revenue,grossProfit,operatingProfit,netIncome,netIncomeParent,cash,liabilities,equity,
    source:year<2023?filing2022:filing2025
  }));
  const quarterly = [
    [2025,1,1444,1339,257,196], [2025,2,1763,1664,619,295],
    [2025,3,1917,1842,701,714], [2025,4,1944,1794,463,1327],
    [2026,1,2279,2136,898,1027], [2026,2,2474,2324,971,851],
    [2026,3,2584,2494,1163,543]
  ].map(([year,quarter,revenue,grossProfit,operatingProfit,netIncome]) => ({
    year,quarter,period:`${year}Q${quarter}`,frequency:'quarterly',status:'actual',basis:'CFS',currency:'KRW',
    revenue:revenue*1e8,grossProfit:grossProfit*1e8,operatingProfit:operatingProfit*1e8,netIncome:netIncome*1e8,
    netIncomeParent:null,cash:null,liabilities:null,equity:null,source:ir,roundedUnit:1e8
  }));
  // Use the report's complete estimated statements (p. 5), consistently.
  // Its p. 3 quarterly model differs slightly due to displayed rounding.
  const estimates = [
    [2024,547.6,504.5,96.3,227.0,240.7,3074,6975],
    [2025,706.7,663.8,203.9,253.3,267.0,3409,10382],
    [2026,960.3,909.8,359.5,292.3,294.8,3764,14382],
    [2027,1177.1,1119.6,455.7,383.5,383.5,4896,19278],
    [2028,1458.9,1392.7,575.2,499.2,499.2,6374,25652]
  ].map(([year,revenue,grossProfit,operatingProfit,netIncome,netIncomeParent,eps,bps]) => ({
    year,status:year<2026?'actual':'estimate',basis:'CFS',currency:'KRW',
    revenue:Math.round(revenue*1e9),grossProfit:Math.round(grossProfit*1e9),operatingProfit:Math.round(operatingProfit*1e9),
    netIncome:Math.round(netIncome*1e9),netIncomeParent:Math.round(netIncomeParent*1e9),eps,bps
  }));
  return {
    company,mode:'live',sourceKind:'public_snapshot',capturedAt:null,checkedAt:'2026-12-01',
    financials:[...annual,...quarterly],sources:[filing2022,filing2025,ir,broker],
    quote:{price:90600,marketCap:7095.2e9,asOf:'2026-11-05',source:broker,status:'historical_snapshot'},
    forecasts:{provider:'HANA',label:'하나증권 자체 추정',sourceKind:'broker_estimate',status:'ok',asOf:'2026-11-06',dateKind:'report_date',source:broker,rows:estimates,forward12m:null},
    consensus:{status:'ok',label:'시장 컨센서스 · 하나증권 보고서 수록',asOf:'2026-11-06',dateKind:'report_date',source:broker,netIncomeLabel:'순이익 (원문 표기)',rows:[
      {year:2026,revenue:979.0e9,operatingProfit:354.6e9,netIncome:320.0e9,eps:4109,bps:14558},
      {year:2027,revenue:1178.9e9,operatingProfit:468.3e9,netIncome:398.4e9,eps:5221,bps:19554}
    ]},
    issues:['보조 전망은 2026-11-06 하나증권 보고서의 고정 자료입니다. 시세와 전망의 수집 시각을 각각 확인하세요.']
  };
}
