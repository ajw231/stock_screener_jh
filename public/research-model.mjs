// A navigation aid derived from the exchange's industry/products, not investment themes.
export function simpleSector(company = {}) {
  const sector = company.originalSector || company.sector || '';
  const products = company.products || '';
  if (/스팩|기업인수목적/.test(company.name || '')) return '스팩';
  if (/지주|홀딩스/.test(company.name || '') && /금융|회사 본부/.test(sector)) return '지주사';
  if (/이차전지|2차전지|리튬이온|양극재|음극재|전해액|배터리/.test(products) || /이차전지/.test(sector)) return '이차전지';
  if (/반도체/.test(sector) || /반도체|웨이퍼|프로브카드|디램|낸드/.test(products)) return '반도체';
  if (/디스플레이|OLED|LCD|액정표시/.test(products)) return '디스플레이';
  const groups = [
    ['자동차', /자동차|타이어/], ['제약·바이오', /의약|의료용품/],
    ['의료기기', /의료용 기기/], ['조선', /선박|보트/], ['우주·방산', /항공기|우주선|무기|총포탄/],
    ['음식료', /식품|식료|음료|사료|육류|도축|수산|어업|곡물|낙농|담배|작물|과실|채소|떡, 빵/],
    ['화학·소재', /화학|플라스틱|고무|비료|농약/], ['철강·금속', /철강|금속|금속 주조/],
    ['건설·건자재', /건설|건축|시멘트|유리|요업|석회|토목|기반조성|건물설비|전기 및 통신 공사/],
    ['에너지·유틸리티', /석유|연료|전기업|증기|가스/], ['금융', /금융|은행|보험|신탁|집합투자/],
    ['IT·소프트웨어', /소프트웨어|프로그래밍|시스템 통합|정보 서비스|자료처리|호스팅|포털/],
    ['통신', /전기 통신/], ['전자·부품', /전자부품|통신 및 방송 장비|컴퓨터 및 주변|영상 및 음향|광학|조명|가정용 기기|전구/],
    ['기계·전기장비', /기계|장비|전동기|발전기|전기 변환|전기장비|측정|절연선|케이블/],
    ['미디어·엔터', /영화|방송|영상|오디오|광고|창작|예술/], ['교육', /교육|학원|출판/],
    ['패션·소비재', /섬유|의복|신발|가죽|가방|귀금속|장신용품|가구|악기|직물|방적|운동 및 경기/],
    ['유통', /소매|도매|중개/], ['운송·물류', /운송|여객/], ['여행·레저', /여행|숙박|스포츠|유원지|오락/],
    ['종이·포장', /종이|펄프|골판지|목재|나무제품|인쇄/], ['환경', /폐기물|원료 재생/],
    ['서비스·기타', /서비스|사업지원|임대|부동산|연구개발|회사 본부|제품 제조|기록매체/]
  ];
  if (/화장품|미용/.test(products)) return '화장품';
  return groups.find(([,pattern]) => pattern.test(sector))?.[0] || '서비스·기타';
}

const tidy = value => String(value || '').replace(/\s+/g, ' ').trim();
const shorten = (text, max) => text.length <= max ? text : text.slice(0, max - 1).trimEnd() + '…';
export function conciseProfile(snapshot) {
  const company = snapshot?.company || {}, profile = snapshot?.profile || {};
  const products = tidy(company.products).split(/[,，;·]|\s*\/\s*/).map(item => item.trim()).filter(Boolean);
  const primary = [...new Set(products)].slice(0, 4);
  const paragraphs = [profile.summary, ...(profile.details || [])].filter(value => typeof value === 'string').map(tidy).filter(Boolean);
  const useful = paragraphs.flatMap(text => text.split(/(?<=[.!?다])\s+/)).filter(text => text.length > 18 && !/상장일|소재 지역|거래소에 등록|거래소 분류|연결대상|법적.*명칭/.test(text));
  const industry = company.simpleSector || simpleSector(company);
  const headline = primary.length ? `${company.name} · ${shorten(primary.slice(0, 3).join(' · '), 72)}` : `${company.name || '기업'} · ${industry}`;
  const summary = profile.sourceKind !== 'listing_metadata' && useful.length ? shorten(useful[0], 180)
    : primary.length ? `${company.name}의 주요 사업은 ${shorten(primary.join(', '), 140)}입니다.` : '확인된 주요 제품 설명이 아직 없습니다.';
  const businesses = (profile.businesses || []).filter(item => item.name && item.description && !['주요 제품·사업','사업 개요'].includes(item.name)).slice(0, 3)
    .map(item => ({name:shorten(tidy(item.name), 40),description:shorten(tidy(item.description), 110)}));
  return {headline, summary, industry, products:primary, businesses,
    detail: useful.find(text => text !== useful[0] && !summary.includes(text)) ? shorten(useful.find(text => text !== useful[0] && !summary.includes(text)), 180) : '',
    original:paragraphs, sourceKind:profile.sourceKind};
}
