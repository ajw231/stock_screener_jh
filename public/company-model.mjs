const finite = value => typeof value === 'number' && Number.isFinite(value);
export function profitSeries(type) {
  return ({
    operatingProfit: { key: 'operatingProfit', margin: 'opm', name: '영업이익', marginName: '영업이익률', shortMargin: 'OPM' },
    netIncome: { key: 'netIncome', margin: 'npm', name: '순이익', marginName: '순이익률', shortMargin: 'NPM' },
    netIncomeParent: { key: 'netIncomeParent', margin: 'parentNpm', name: '지배주주 순이익', marginName: '지배주주 순이익률', shortMargin: 'NPM' }
  })[type] || profitSeries('operatingProfit');
}

// Never turn YTD, internal transactions, different accounting bases or partial totals into a pie.
export function revenueComposition(snapshot) {
  const missing = reason => ({ status: 'unavailable', reason, segments: [] });
  const mix = snapshot?.revenueMix;
  const collection = snapshot?.businessCollection?.components?.revenueMix;
  if(collection && !['collected','not_collected'].includes(collection.status)) return missing(collection.reason || '최근 공시의 매출 구성을 확인하고 있습니다.');
  if (!mix) return missing(collection?.status==='not_collected' ? '전체 종목 순차 수집 대상입니다. 이 기업의 공시 매출 구성은 아직 수집하지 못했습니다.' : '최근 단독 분기의 매출 구성 자료가 아직 없습니다.');
  if (!['verified', 'demo'].includes(mix.status) || (snapshot.mode !== 'demo' && mix.status === 'demo')) return missing('검증된 매출 구성 자료가 필요합니다.');
  if (!Number.isInteger(mix.year) || ![1, 2, 3, 4].includes(mix.quarter) || mix.period !== `${mix.year}Q${mix.quarter}` || mix.periodType !== 'quarter') return missing('단독 분기 자료가 필요합니다. 누적 수치를 분기 비중으로 표시하지 않습니다.');
  if (mix.basis !== snapshot.company.basis || mix.currency !== 'KRW' || mix.measure !== 'externalRevenue') return missing('매출 구성의 회계 기준·통화·외부고객 매출 기준을 확인해야 합니다.');
  const quarters = (snapshot.financials || []).filter(row => row.frequency === 'quarterly' && row.status !== 'estimate' && row.basis === mix.basis && row.currency === mix.currency).sort((a, b) => b.year - a.year || b.quarter - a.quarter);
  const latest = quarters[0];
  if (latest && latest.year * 4 + latest.quarter > mix.year * 4 + mix.quarter) return missing(`${latest.year}년 ${latest.quarter}분기 매출 구성은 미수신입니다. 이전 분기 수치를 최신으로 표시하지 않습니다.`);
  if (!finite(mix.totalRevenue) || mix.totalRevenue <= 0 || !Array.isArray(mix.segments) || !mix.segments.length) return missing('분기 총매출과 구성 항목을 확인해야 합니다.');
  if (mix.segments.some(row => !row.name?.trim() || !finite(row.revenue) || row.revenue < 0) || new Set(mix.segments.map(row => row.name)).size !== mix.segments.length) return missing('누락·중복·음수 항목이 있어 매출 비중을 계산하지 않습니다.');
  const total = mix.segments.reduce((sum, row) => sum + row.revenue, 0);
  const tolerance = Math.max(1, mix.totalRevenue * 0.0005);
  if (Math.abs(total - mix.totalRevenue) > tolerance) return missing('구성 항목 합계와 분기 총매출이 일치하지 않습니다.');
  if (latest?.period === mix.period && finite(latest.revenue) && Math.abs(latest.revenue - mix.totalRevenue) > tolerance) return missing('실적 자료와 매출 구성 자료의 분기 총매출이 다릅니다.');
  if (!mix.sourceLabel || (mix.status === 'verified' && !/^https?:\/\//.test(mix.sourceUrl || ''))) return missing('매출 구성의 출처를 확인해야 합니다.');
  return { ...mix, status: 'ok', segments: mix.segments.map(row => ({ ...row, share: row.revenue / mix.totalRevenue * 100, chartShare: row.revenue / total * 100 })).sort((a, b) => b.revenue - a.revenue) };
}
