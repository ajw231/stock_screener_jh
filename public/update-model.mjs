export function formatSeoulTime(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return null;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(date).map(part=>[part.type,part.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

export function quoteTimeLabel({asOf,observedAt} = {}) {
  if (typeof asOf === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(asOf)) return `기준 ${asOf}`;
  const received = formatSeoulTime(observedAt);
  return received ? `수신 ${received} KST` : '';
}

export function refreshSummary(refresh,now = Date.now()) {
  const data = refresh || {};
  const nowMs = Number(now);
  const isStale = value => !!formatSeoulTime(value) && Number.isFinite(nowMs) && nowMs - Date.parse(value) > 48 * 60 * 60 * 1000;
  const successfulAt = formatSeoulTime(data.lastSuccessfulAt);
  const attemptedAt = formatSeoulTime(data.lastAttemptAt);
  const stale = !!successfulAt && isStale(data.lastSuccessfulAt);
  const staleLabel = stale ? '48시간 넘게 갱신 성공 없음 · 최신 여부 확인 필요' : '';
  const scheduled = data.schedule?.enabled === true;
  const time = /^\d{2}:\d{2}$/.test(data.schedule?.time || '') ? data.schedule.time : '02:17';
  const timezone = data.schedule?.timezone === 'Asia/Seoul' ? 'KST' : data.schedule?.timezone || 'KST';
  const interval = data.schedule?.intervalHours;
  const modeLabel = scheduled ? ([4,6].includes(interval) ? `${interval}시간 간격 · ${time} ${timezone} 기준` : `매일 ${time} ${timezone} 예약`) : successfulAt ? '수동 갱신 · 예약 꺼짐' : '자동 갱신 미설정';
  const resultLabel = data.status === 'partial' ? '일부 자료 갱신 실패 · 이전 자료 유지'
    : data.status === 'failed' ? '최근 갱신 실패 · 이전 자료 유지'
    : successfulAt ? '갱신 성공 기록 있음' : '갱신 성공 기록 없음 · 현재 자료의 자동 갱신 미연결';
  const sources = Object.entries(data.sources || {}).map(([key,source])=>({
    key,label:({dart:'DART 실적',naver:'네이버 공개 자료',actuals:'연간 실적·주가',kis:'기존 시세 자료'})[key] || key,
    status:({ok:'성공',complete:'성공',partial:'일부 성공 · 이전 자료 유지',failed:'실패 · 이전 자료 유지',not_configured:'미설정',not_collected:'첫 수집 전',skipped:'이번 실행 제외'})[source.status] || '상태 미확인',
    successfulAt:formatSeoulTime(source.lastSuccessfulAt),stale:isStale(source.lastSuccessfulAt)
  }));
  return {scheduled,successfulAt,attemptedAt,modeLabel,resultLabel,sources,stale,staleLabel,
    text:`${modeLabel} · ${resultLabel}${successfulAt ? ` · 마지막 성공 ${successfulAt} KST` : ''}${staleLabel ? ` · ${staleLabel}` : ''}`,
    limitations:Array.isArray(data.limitations)?data.limitations.filter(value=>typeof value==='string'):[]};
}
