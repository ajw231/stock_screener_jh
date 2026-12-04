import test from 'node:test';
import assert from 'node:assert/strict';
import {formatSeoulTime,quoteTimeLabel,refreshSummary} from '../public/update-model.mjs';

test('batched refresh shows four-hour schedule only when enabled',()=>{
  const schedule={enabled:true,intervalHours:4,time:'02:17',timezone:'Asia/Seoul'};
  assert.match(refreshSummary({schedule}).modeLabel,/4시간 간격/);
  assert.match(refreshSummary({schedule:{...schedule,intervalHours:6,time:'03:37'}}).modeLabel,/6시간 간격 · 03:37 KST/);
  assert.doesNotMatch(refreshSummary({schedule:{...schedule,enabled:false}}).modeLabel,/4시간 간격/);
});

test('observed quote time is Seoul reception time and never fabricated as a trading date',()=>{
  assert.equal(formatSeoulTime('2026-12-01T17:17:00Z'),'2026-12-02 02:17');
  assert.equal(quoteTimeLabel({asOf:null,observedAt:'2026-12-01T17:17:00Z'}),'수신 2026-12-02 02:17 KST');
  assert.equal(quoteTimeLabel({asOf:'2026-12-01',observedAt:'2026-12-01T17:17:00Z'}),'기준 2026-12-01');
  assert.equal(quoteTimeLabel({asOf:null,observedAt:'not-a-date'}),'');
  assert.equal(formatSeoulTime('2026-12-01'),null);
  assert.equal(quoteTimeLabel({observedAt:'2026-12-01'}),'');
});

test('a configured schedule is not active unless enabled, and a first run needs success evidence',()=>{
  const unset=refreshSummary({status:'not_configured',schedule:{time:'02:17',timezone:'Asia/Seoul',enabled:false}});
  assert.equal(unset.scheduled,false);
  assert.match(unset.text,/자동 갱신 미설정/);
  const pending=refreshSummary({schedule:{time:'02:17',timezone:'Asia/Seoul',enabled:true}});
  assert.equal(pending.scheduled,true);
  assert.match(pending.text,/매일 02:17 KST 예약/);
  assert.match(pending.text,/갱신 성공 기록 없음/);
});

test('partial failure reports retained data and preserves independent source success times',()=>{
  const state=refreshSummary({status:'partial',lastAttemptAt:'2026-12-02T17:17:00Z',lastSuccessfulAt:'2026-12-02T17:17:00Z',schedule:{enabled:true,time:'02:17',timezone:'Asia/Seoul'},sources:{dart:{status:'ok',lastSuccessfulAt:'2026-12-02T17:17:00Z'},kis:{status:'failed',lastSuccessfulAt:'2026-12-01T17:17:00Z'}}});
  assert.match(state.resultLabel,/일부 자료 갱신 실패 · 이전 자료 유지/);
  assert.equal(state.sources[0].successfulAt,'2026-12-03 02:17');
  assert.equal(state.sources[1].successfulAt,'2026-12-02 02:17');
  assert.match(state.sources[1].status,/실패/);
  const manual=refreshSummary({status:'ok',lastSuccessfulAt:'2026-12-01T17:17:00Z',schedule:{enabled:false}});
  assert.match(manual.modeLabel,/수동 갱신/);
  assert.equal(manual.scheduled,false);
});

test('old deployed success timestamps become stale after 48 hours even without a new failed deployment',()=>{
  const state={status:'ok',lastSuccessfulAt:'2026-12-01T17:17:00Z',schedule:{enabled:true,time:'02:17',timezone:'Asia/Seoul'},sources:{dart:{status:'ok',lastSuccessfulAt:'2026-11-30T17:17:00Z'},kis:{status:'ok',lastSuccessfulAt:'2026-12-01T17:17:00Z'}}};
  const boundary=refreshSummary(state,Date.parse('2026-12-03T17:17:00Z'));
  assert.equal(boundary.stale,false);
  const late=refreshSummary(state,Date.parse('2026-12-03T17:17:01Z'));
  assert.equal(late.stale,true);
  assert.match(late.text,/48시간 넘게 갱신 성공 없음/);
  assert.equal(late.sources[0].stale,true);
  assert.equal(late.sources[1].stale,true);
  assert.equal(refreshSummary({lastSuccessfulAt:null},Date.parse('2026-12-10T00:00:00Z')).stale,false);
});
