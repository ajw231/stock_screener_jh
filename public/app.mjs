import { forecastRows, forecastYears, compareForecast, annualDisplayRows } from './forecast-model.mjs';
import { profitSeries, revenueComposition } from './company-model.mjs';
import { screenRows, pageRows, coverageStats, ttmPer } from './screener-model.mjs';
import { refreshSummary, formatSeoulTime, quoteTimeLabel } from './update-model.mjs';
import { renderPerBand } from './per-band-model.mjs';
const $ = id => document.getElementById(id);
const finite = n => typeof n === 'number' && Number.isFinite(n);
const fmt = (n, digits = 0) => finite(n) ? n.toLocaleString('ko-KR', { maximumFractionDigits: digits }) : '—';
const won = n => finite(n) ? fmt(n / 1e8, 1) : '—';
const percent = n => finite(n) ? `${n > 0 ? '+' : ''}${fmt(n, 1)}%` : '—';
const escape = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ratio = (a, b) => finite(a) && finite(b) && b > 0 ? a / b * 100 : null;
let companies = [], snapshot = null, frequency = 'annual', requestId = 0;
let loading = false, error = null, connection = null, selectedYear = null;
let currentView = 'screener', screening = null, screeningError = null, screenPage = 1;
let screenSort = { key:'name', direction:'asc' }, recentTickers = [];
const initialParams = new URLSearchParams(location.search);
let initialTicker = initialParams.get('ticker') || '326030';
const mode = () => $('mode').value;
const embeddedData = document.getElementById('preview-data');
const previewData = embeddedData ? JSON.parse(embeddedData.textContent) : null;
const hostedStatic = !!document.getElementById('site-release');
const empty = message => `<div class="empty"><strong>표시할 데이터가 없습니다</strong><span>${escape(message)}</span></div>`;

function syncAddress() {
  if (!['http:', 'https:'].includes(location.protocol)) return;
  const url = new URL(location.href);
  url.searchParams.set('mode', mode());
  const ticker = snapshot?.company?.ticker || $('company').value;
  if (ticker) url.searchParams.set('ticker', ticker);
  url.searchParams.set('view', currentView);
  history.replaceState(null, '', url);
}

async function api(path) {
  if (previewData) {
    const key = `${path}?mode=${mode()}`;
    if (Object.hasOwn(previewData,key)) return structuredClone(previewData[key]);
    const file = previewData.__files?.[key];
    if (!file) throw new Error('이 기업의 자료 경로를 찾지 못했습니다.');
    const response = await fetch(new URL(file,location.href));
    if (!response.ok) throw new Error('기업 자료를 읽지 못했습니다. 새로고침 후 다시 시도하세요.');
    return response.json();
  }
  const response = await fetch(`${path}?mode=${mode()}`);
  if (!response.ok) throw new Error('데이터를 읽지 못했습니다. 새로고침 후 다시 시도하세요.');
  return response.json();
}
function filterCompanies(preferredTicker = $('company').value) {
  const selected = preferredTicker;
  const needle = $('search').value.trim().toLowerCase();
  const filtered = companies.filter(c => `${c.name} ${c.ticker}`.toLowerCase().includes(needle));
  let visible = filtered.slice(0,100);
  const chosen = filtered.find(c=>c.ticker===selected);
  if (chosen && !visible.includes(chosen)) visible = [chosen,...visible.slice(0,99)];
  $('company').replaceChildren(...visible.map(c => new Option(`${c.name} · ${c.ticker}${mode() === 'live' ? c.dashboardAvailable ? ' · 실적 제공' : ' · 실적 미확보' : ''}`, c.ticker)));
  if (filtered.some(c => c.ticker === selected)) $('company').value = selected;
  if (!filtered.length) $('company').append(new Option('검색 결과 없음', ''));
  $('search-count').textContent = `검색 ${fmt(filtered.length)}종목${filtered.length > 100 ? ' · 선택 목록은 최대 100종목, 기업명 또는 종목코드로 범위를 좁혀주세요.' : ''}`;
}
async function changeMode() {
  const id = ++requestId;
  companies = []; connection = null; selectedYear = null; screening = null; screeningError = null; screenPage = 1; recentTickers = [];
  $('company').replaceChildren();
  snapshot = null; error = null; loading = true; render();
  try {
    const [result, status, screenerResult] = await Promise.allSettled([api('/api/companies'), api('/api/status'), api('/api/screener')]);
    if (id !== requestId) return;
    if (result.status !== 'fulfilled') throw result.reason;
    connection = status.status === 'fulfilled' ? status.value : null;
    screening = screenerResult.status === 'fulfilled' ? screenerResult.value : null;
    screeningError = screenerResult.status === 'rejected' ? '종목 스크리닝 자료를 읽지 못했습니다.' : null;
    companies = result.value; $('search').value = ''; filterCompanies(initialTicker || companies[0]?.ticker);
    const sector = $('screen-sector').value;
    $('screen-sector').replaceChildren(new Option('전체 업종','all'), ...[...new Set((screening?.rows || []).map(row=>row.sector).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ko')).map(value=>new Option(value,value)));
    if ([...$('screen-sector').options].some(option=>option.value===sector)) $('screen-sector').value=sector;
    initialTicker = null;
    loading = false;
    if (currentView !== 'screener') await loadSnapshot(); else { render(); syncAddress(); }
  } catch (e) { if (id === requestId) { loading = false; error = e.message; render(); } }
}
async function loadSnapshot() {
  const id = ++requestId;
  const ticker = $('company').value;
  snapshot = null; error = null; loading = true; render();
  if (!ticker) { loading = false; render(); return; }
  try {
    const result = await api(`/api/snapshot/${encodeURIComponent(ticker)}`);
    if (id !== requestId) return;
    snapshot = result;
    recentTickers = [ticker,...recentTickers.filter(value=>value!==ticker)].slice(0,8);
  } catch (e) { if (id !== requestId) return; error = e.message; }
  loading = false; render(); syncAddress();
}
function displayRows() {
  if (!snapshot) return [];
  const actual = snapshot.financials.filter(r => r.frequency === frequency).sort((a, b) => a.period.localeCompare(b.period));
  if (frequency === 'quarterly') return actual.slice(-12).map(r => ({ ...r, label: `${String(r.year).slice(2)}Q${r.quarter}` }));
  return annualDisplayRows(snapshot);
}
function range(values) {
  const all = values.filter(finite);
  if (!all.length) return [0, 1];
  let min = Math.min(0, ...all), max = Math.max(0, ...all);
  if (max === min) return [0, 1];
  const pad = (max - min) * .12;
  return [min < 0 ? min - pad : 0, max > 0 ? max + pad : 0];
}
// Bar and line axes are independent and explicitly labelled. Missing data produces a gap.
function chart(rows, barKey, lineKey, { lineUnit = '%', lineName = '', barName = '', lineOnly = false } = {}) {
  if (!rows.some(r => finite(r[barKey]) || finite(r[lineKey]))) return empty('수집된 원자료에서 해당 지표를 확인할 수 없습니다.');
  const w = 430, h = 210, left = 49, right = 43, top = 21, bottom = 29;
  const pw = w - left - right, ph = h - top - bottom;
  const bars = rows.map(r => finite(r[barKey]) ? r[barKey] / 1e8 : null), lines = rows.map(r => r[lineKey]);
  const br = range(bars), lr = range(lines);
  const scale = (v, r) => top + ph - (v - r[0]) / (r[1] - r[0]) * ph;
  const x = i => left + pw * (i + .5) / rows.length;
  const text = (tx, ty, value, anchor = 'end') => `<text x="${tx}" y="${ty}" text-anchor="${anchor}">${escape(value)}</text>`;
  let svg = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${escape(`${barName} ${lineName} 추이`)}"><title>${escape(`${barName} ${lineName} 추이. 상세 수치는 아래 원자료 표에서 확인할 수 있습니다.`)}</title>`;
  for (let j = 0; j <= 3; j++) {
    const y = top + ph * j / 3;
    svg += `<line x1="${left}" x2="${w - right}" y1="${y}" y2="${y}" stroke="#e9eef1"/>`;
    if (!lineOnly) svg += text(left - 7, y + 4, fmt(br[1] - (br[1] - br[0]) * j / 3));
    svg += text(w - right + 7, y + 4, fmt(lr[1] - (lr[1] - lr[0]) * j / 3, 1), 'start');
  }
  if (!lineOnly) svg += text(left, 11, '억원', 'start');
  svg += text(w - right, 11, lineUnit);
  if (!lineOnly) {
    svg += `<line x1="${left}" x2="${w - right}" y1="${scale(0, br)}" y2="${scale(0, br)}" stroke="#b8c6d0"/>`;
    const bw = Math.min(29, pw / rows.length * .57);
    bars.forEach((value, i) => {
      if (!finite(value)) return;
      svg += `<rect x="${x(i) - bw / 2}" y="${Math.min(scale(0, br), scale(value, br))}" width="${bw}" height="${Math.max(value === 0 ? 0 : 1, Math.abs(scale(0, br) - scale(value, br)))}" rx="2" fill="#3d4f69" class="${rows[i].status === 'estimate' ? 'estimate' : ''}"><title>${escape(`${rows[i].label} ${barName} ${fmt(value, 1)}억원`)}</title></rect>`;
    });
  }
  let points = [];
  const flush = () => { if (points.length > 1) svg += `<polyline class="line" points="${points.join(' ')}"/>`; points = []; };
  lines.forEach((v, i) => { if (finite(v)) points.push(`${x(i)},${scale(v, lr)}`); else flush(); }); flush();
  lines.forEach((v, i) => { if (finite(v)) svg += `<circle class="point" cx="${x(i)}" cy="${scale(v, lr)}" r="3.2"><title>${escape(`${rows[i].label} ${lineName} ${fmt(v, 2)}${lineUnit}`)}</title></circle>`; });
  rows.forEach((r, i) => { if (rows.length <= 12 || i % Math.ceil(rows.length / 7) === 0 || i === rows.length - 1) svg += text(x(i), h - 7, r.label, 'middle'); });
  return svg + '</svg>';
}
function kpi(id, row, key, secondary, secondaryName) {
  $(id).innerHTML = `<strong>${won(row?.[key])}</strong><small>억원${row ? ` · ${escape(row.label)}` : ''}</small><span class="accent">${escape(secondaryName)} ${percent(row?.[secondary])}</span>`;
}
function growthTable() {
  const rows = forecastRows(snapshot), available = forecastYears(snapshot), years = available.slice(0,3);
  const metrics = [['매출액', 'revenue', 'revenueGrowth'], ['영업이익', 'operatingProfit', 'operatingGrowth'], ['순이익', 'netIncome', 'netGrowth']];
  $('growth-years').textContent = years.map(year => `${year}E`).join(' · ') || '연간 추정';
  if (!years.length) { $('growth-table').innerHTML = empty('공개된 전망치가 없습니다.') + naverLink(); return; }
  $('growth-table').innerHTML = `<table><thead><tr><th>지표</th>${years.map(year => `<th>${year}E</th>`).join('')}</tr></thead><tbody>${metrics.map(([name, key]) => `<tr><td>${name}</td>${years.map(y => {
    const row = rows.find(v => v.year === y), growth = compareForecast(rows, y, key);
    return `<td><span class="growth-value">${won(row?.[key])}</span><span class="growth-rate ${growth?.value < 0 ? 'negative' : ''}">${escape(growth?.status === 'ok' ? percent(growth.value) : growth?.status || '자료 없음')}</span></td>`;
  }).join('')}</tr>`).join('')}</tbody></table>`;
}
function renderWatchlist() {
  $('watchlist-label').textContent = mode() === 'demo' ? '샘플 기업' : recentTickers.length ? '최근 확인한 기업' : '기업 바로 보기';
  const ordered = [...recentTickers.map(ticker=>companies.find(company=>company.ticker===ticker)).filter(Boolean),...companies.filter(company=>!recentTickers.includes(company.ticker))].slice(0,8);
  $('company-count').textContent = ordered.length;
  $('watchlist').innerHTML = ordered.map(c => `<button data-ticker="${escape(c.ticker)}" aria-pressed="${c.ticker === $('company').value && currentView !== 'screener'}"><span class="watchlist-icon">${escape(c.sector?.slice(0, 1) || c.name.slice(0, 1))}</span><span class="watchlist-name">${escape(c.name)}<small>${escape(c.ticker)} · ${mode() === 'live' ? c.dashboardAvailable ? '실적 제공' : '실적 미확보' : escape(c.sector || c.market)}</small></span></button>`).join('');
}
function renderOutlook() {
  const allRows = forecastRows(snapshot), years = forecastYears(snapshot).slice(0,3);
  const rows = allRows.filter(row=>row.status !== 'estimate' || years.includes(row.year));
  if (!years.includes(selectedYear)) selectedYear = years.find(year => year > Number(snapshot?.forecasts?.asOf?.slice(0, 4))) || years[0] || null;
  $('forecast-year').replaceChildren(...(years.length ? years.map(year => new Option(`${year}E`, year)) : [new Option('추정치 없음', '')]));
  $('forecast-year').disabled = !years.length;
  if (selectedYear) $('forecast-year').value = String(selectedYear);
  const selected = rows.find(row => row.year === selectedYear && row.status === 'estimate');
  $('forecast-highlights').innerHTML = [['매출액', 'revenue'], ['영업이익', 'operatingProfit'], ['순이익', 'netIncome']].map(([name, key]) => {
    const growth = compareForecast(rows, selectedYear, key);
    return `<div class="forecast-metric"><span>${name}</span><div class="forecast-value">${won(selected?.[key])}<small>억원</small></div><div class="forecast-change ${growth.value < 0 || growth.status === '적자전환' ? 'negative' : growth.status === '자료 없음' ? 'neutral' : ''}">${growth.status === 'ok' ? percent(growth.value) : escape(growth.status)}<small>YoY</small></div></div>`;
  }).join('');
  const forecastStamp = snapshot?.forecasts?.asOf ? `기준 ${snapshot.forecasts.asOf}` : formatSeoulTime(snapshot?.forecasts?.observedAt) ? `수집 ${formatSeoulTime(snapshot.forecasts.observedAt)} KST` : '기준일 미확인';
  const forecastBasis = snapshot?.forecasts?.basis || rows.find(row=>row.basis)?.basis;
  $('outlook-note').innerHTML = mode() === 'demo' ? '화면 확인용 가상 추정치 · 전년 대비 성장률 · 금액 억원' : `${escape(snapshot?.forecasts?.label || '공개 전망치 미확보')} · ${escape(forecastStamp)} · ${forecastBasis==='CFS' ? '연결' : forecastBasis==='OFS' ? '별도' : '연결·별도 기준 미표기'} · 공개된 연도만 표시${years.length ? '' : naverLink()}`;
  $('estimates-subtitle').textContent = mode() === 'demo' ? '화면 확인용 가상 추정치 · 실적 A / 추정 E' : `${snapshot?.forecasts?.label || '추정 자료 미등록'} · 실적 A / 추정 E`;
  const metrics = [['매출액', 'revenue', won], ['영업이익', 'operatingProfit', won], ['영업이익률', 'opm', value => finite(value) ? `${fmt(value, 1)}%` : '—'], ['순이익', 'netIncome', won], ['지배주주 순이익', 'netIncomeParent', won], ['EPS', 'eps', value => fmt(value)], ['BPS', 'bps', value => fmt(value)]];
  const cellClass = row => row.year === selectedYear ? 'highlight-col' : row.status === 'estimate' ? 'forecast-col' : '';
  $('estimate-table').innerHTML = rows.length ? `<table><thead><tr><th scope="col">지표</th>${rows.map(row => `<th scope="col" class="${cellClass(row)}">${row.year}${row.status === 'estimate' ? 'E' : 'A'}</th>`).join('')}</tr></thead><tbody>${metrics.map(([name, key, format]) => `<tr><td>${name}</td>${rows.map(row => `<td class="${cellClass(row)}">${format(key === 'opm' ? ratio(row.operatingProfit, row.revenue) : row[key])}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '';
  $('estimate-empty').hidden = !!rows.length;
  $('estimate-empty').innerHTML = loading ? '전망치를 불러오는 중입니다.' : '공개 자료에서 전망치를 확보하지 못했습니다. 없는 연도는 임의로 채우지 않습니다.' + naverLink();
}
function renderConsensus() {
  const consensus = snapshot?.consensus;
  const redundant = snapshot?.forecasts?.sourceKind === 'market_consensus';
  $('consensus-section').hidden = !consensus?.rows?.length || redundant;
  if (!consensus?.rows?.length || redundant) { $('consensus-table').innerHTML = ''; return; }
  $('consensus-caption').textContent = `${consensus.label} · ${consensus.asOf} 보고서 발행일 기준`;
  const metrics = [['매출액','revenue',won],['영업이익','operatingProfit',won],[consensus.netIncomeLabel,'netIncome',won],['EPS','eps',fmt],['BPS','bps',fmt]];
  $('consensus-table').innerHTML = `<table><thead><tr><th>지표</th>${consensus.rows.map(row=>`<th>${row.year}E</th>`).join('')}</tr></thead><tbody>${metrics.map(([label,key,format])=>`<tr><td>${escape(label)}</td>${consensus.rows.map(row=>`<td>${format(row[key])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  $('consensus-source').innerHTML = `${sourceLink(consensus.source)} · 별도 기준일의 시장 컨센서스 참고 자료입니다.`;
}
function naverLink() {
  const ticker=snapshot?.company?.ticker || $('company').value;
  return /^[A-Za-z0-9]{6}$/.test(ticker || '') ? `<a class="public-data-link" href="https://stock.naver.com/domestic/stock/${encodeURIComponent(ticker)}/info" target="_blank" rel="noopener noreferrer">네이버 증권에서 확인 ↗</a>` : '';
}
function currentRefresh() {
  if (mode() === 'demo') return null;
  return (currentView === 'screener' ? screening?.refresh : snapshot?.refresh) || connection?.refresh || null;
}
function refreshHistory(refresh) {
  const summary = refreshSummary(refresh);
  return `<div class="financial-sources"><strong>갱신 상태</strong> · ${escape(summary.text)}${summary.stale ? `<br><strong class="negative">${escape(summary.staleLabel)}</strong>` : ''}${summary.attemptedAt ? `<br>마지막 시도 ${escape(summary.attemptedAt)} KST` : ''}${summary.sources.map(source=>`<br>${escape(source.label)} · ${escape(source.status)} · 마지막 성공 ${source.successfulAt ? `${escape(source.successfulAt)} KST` : '기록 없음'}${source.stale ? '<strong class="negative"> · 48시간 초과</strong>' : ''}`).join('')}</div>`;
}
function renderConnection() {
  const refresh = currentRefresh(), update = refreshSummary(refresh), demo = mode() === 'demo';
  const count = (snapshot?.financials || []).filter(row=>row.frequency==='annual').length;
  document.querySelector('#sources .source-note').textContent = demo ? '화면 확인용 가상 자료입니다.' : 'PER 밴드는 연간 실제 EPS로 계산한 참고 가격입니다. 공개되지 않은 전망이나 매출 구성을 임의로 채우지 않습니다.';
  document.querySelector('#sources .source-heading p').textContent = demo ? '기업과 숫자는 모두 가상입니다.' : '자료별 출처와 기준일을 확인하세요.';
  $('source-company-link').innerHTML = naverLink();
  $('connection-badge').textContent = demo ? '가상 데이터' : count ? '공개 실적 자료' : '기업 개요';
  $('connection-badge').classList.toggle('connected',!demo && !!count);
  const stages = [
    ['과거 실적',count ? `최근 ${Math.min(count,5)}개년 표시` : '자료 확인 중','DART 공시 · 연결/별도 기준은 각 기업에 표시'],
    ['앞으로의 전망',snapshot?.forecasts?.label || '공개 전망치 미확보',snapshot?.forecasts?.asOf ? `기준 ${snapshot.forecasts.asOf}` : '공개된 연도와 종목만 표시'],
    ['마지막 갱신',update.successfulAt ? `${update.successfulAt} KST` : '자동 갱신 연결 전',demo ? '가상 자료' : update.resultLabel]
  ];
  $('source-status').innerHTML = stages.map(([title,state,note])=>`<div class="source-step"><span>${escape(title)}</span><strong>${escape(state)}</strong><small>${escape(note)}</small></div>`).join('') + (demo ? '' : refreshHistory(refresh)) + `<div class="financial-sources">${(snapshot?.sources || []).map(sourceLink).join(' · ')}</div>`;
}
function sourceLink(source) {
  if (!source) return '';
  try {
    const url = new URL(source.url);
    if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Unsupported protocol');
    return `<a href="${escape(url.href)}" target="_blank" rel="noopener noreferrer">${escape(source.label)}</a>`;
  } catch { return escape(source.label); }
}
function showView(view, focus = false) {
  currentView = ['screener','dashboard','overview'].includes(view) ? view : 'screener';
  const isScreen = currentView === 'screener';
  $('screener-view').hidden = !isScreen;
  $('company-detail').hidden = isScreen;
  $('open-screener').hidden = isScreen;
  $('download').hidden = isScreen;
  $('page-eyebrow').textContent = isScreen ? 'MARKET SCREENER' : 'COMPANY SNAPSHOT';
  $('page-title').textContent = isScreen ? '기업을 찾고, 흐름을 한눈에' : '무슨 회사인지, 얼마나 성장했는지';
  $('page-description').textContent = isScreen ? '회사 소개 · 과거 5년 실적 · 앞으로 2~3년의 공개 전망' : '사업 소개부터 최근 5년 실적과 앞으로의 전망까지.';
  $('company-overview').hidden = currentView !== 'overview';
  $('company-brief').hidden = currentView !== 'dashboard';
  $('dashboard-view').hidden = currentView !== 'dashboard';
  document.querySelectorAll('[data-company-view]').forEach(button => {
    const selected = button.dataset.companyView === currentView;
    button.setAttribute('aria-selected', String(selected));
    button.tabIndex = selected ? 0 : -1;
    if (focus && selected) button.focus();
  });
  document.querySelectorAll('.navigation a').forEach(link => link.classList.toggle('nav-current', link.dataset.view === currentView && (currentView !== 'dashboard' || link.hash === '#financials')));
  render();
  syncAddress();
  if (!isScreen && !snapshot && !loading && $('company').value) loadSnapshot();
}
function screeningFilters() {
  return { query:$('screen-query').value, market:$('screen-market').value, sector:$('screen-sector').value,
    coverage:$('screen-coverage').value, capMin:$('screen-cap-min').value, capMax:$('screen-cap-max').value,
    revenueYoyMin:$('screen-growth-min').value, opmMin:$('screen-opm-min').value, perMax:$('screen-per-max').value,
    profitable:$('screen-profitable').checked };
}
function screeningMatches() { return screenRows(screening?.rows || [], screeningFilters(), screenSort); }
function renderScreen() {
  const allRows = screening?.rows || [], universe = screening?.universe || {}, counts = coverageStats(allRows);
  const refresh = currentRefresh(), update = refreshSummary(refresh);
  const matches = screeningMatches(), page = pageRows(matches, screenPage);
  screenPage = page.page;
  const demo = mode() === 'demo';
  const complete = universe.complete === true;
  $('notice').classList.toggle('live', !demo);
  $('notice').textContent = loading ? '종목 목록과 실적 지표를 불러오는 중입니다.' : error || screeningError || (demo ? '샘플 모드 · 모든 기업과 숫자는 가상입니다.' : complete ? `종목 목록 적재 완료 · 실제 실적 ${fmt(counts.financials)} / ${fmt(counts.total)}종목 · 종목별 자료의 제공 범위와 기준일을 확인하세요.` : `전체 상장종목 적재 미완료 · 현재 ${fmt(counts.total)}종목 등록, 실적 ${fmt(counts.financials)}종목 제공. 이 목록을 전체 시장으로 간주하지 마세요.`);
  if (!demo && !loading && !error && !screeningError && update.stale) $('notice').textContent += ` ${update.staleLabel}.`;
  $('connection-badge').textContent = demo ? '가상 데이터' : complete ? '종목 목록 적재 완료' : '전체 목록 적재 미완료';
  $('connection-badge').classList.toggle('connected', complete && !demo);
  $('connection-badge').href = '#screener-view';
  $('universe-note').textContent = `${demo ? '가상 기업 목록' : complete ? '코스피·코스닥 등록 목록' : '수집된 종목 목록'} · 코스피 ${fmt(counts.kospi)} / 코스닥 ${fmt(counts.kosdaq)}${universe.asOf ? ` · 목록 기준 ${universe.asOf}` : ' · 전체 목록 기준일 미확인'}${universe.scope === 'listed_companies' ? ' · 상장법인 기준, 우선주를 별도 기업으로 중복 집계하지 않음' : ''}`;
  $('coverage-cards').innerHTML = [['등록 종목',counts.total],['실적 제공',counts.financials],['시가총액 제공',counts.quotes],['전망 제공',counts.consensus]].map(([label,value])=>`<div><span>${label}</span><strong>${fmt(value)}<small>종목</small></strong></div>`).join('');
  const sortLabels = { name:'기업명',market:'시장',financialPeriod:'실적 기간',marketCap:'시가총액',revenue:'매출액',operatingProfit:'영업이익',opm:'영업이익률',revenueYoy:'매출 YoY',per:'PER · 연간 실적' };
  const sortHeader = (key,label) => `<th scope="col" aria-sort="${screenSort.key === key ? screenSort.direction === 'asc' ? 'ascending' : 'descending' : 'none'}"><button type="button" data-screen-sort="${key}" aria-label="${escape(label)} ${screenSort.key === key && screenSort.direction === 'desc' ? '오름차순' : '내림차순'} 정렬">${escape(label)}<span aria-hidden="true">${screenSort.key === key ? screenSort.direction === 'asc' ? '오름' : '내림' : ''}</span></button></th>`;
  $('screen-table').innerHTML = `<table><thead><tr>${sortHeader('name','기업')}${sortHeader('market','시장 · 업종')}${sortHeader('financialPeriod','실적 기간')}${sortHeader('marketCap','시가총액')}${sortHeader('revenue','매출액')}${sortHeader('operatingProfit','영업이익')}${sortHeader('opm','영업이익률')}${sortHeader('revenueYoy','매출 YoY')}${sortHeader('per','PER · 연간 실적')}<th scope="col">자료</th><th scope="col"><span class="sr-only">기업 상세</span></th></tr></thead><tbody>${page.rows.map(row=>`<tr><td class="screen-company"><strong>${escape(row.name)}</strong><small>${escape(row.ticker)}</small></td><td class="screen-market">${escape(row.market)}<small>${escape(row.sector || '업종 미확보')}</small></td><td>${escape(row.financialPeriod || '—')}<small>${escape(row.periodEnd || '')}</small><small>${row.financialPeriod ? row.basis === 'OFS' ? '별도' : row.basis === 'CFS' ? '연결' : '기준 미확인' : ''}</small></td><td>${won(row.marketCap)}<small>${escape(quoteTimeLabel({asOf:row.quoteAsOf,observedAt:row.quoteObservedAt}))}</small></td><td>${won(row.revenue)}</td><td class="${row.operatingProfit < 0 ? 'negative' : ''}">${won(row.operatingProfit)}</td><td>${finite(row.opm) ? `${fmt(row.opm,1)}%` : '—'}</td><td class="${row.revenueYoy < 0 ? 'negative' : ''}">${percent(row.revenueYoy)}</td><td>${fmt(ttmPer(row),1)}</td><td><span class="coverage-tag ${row.financialsAvailable ? 'available' : ''}">${row.financialsAvailable ? '실적' : '실적 미확보'}</span>${row.consensusAvailable ? '<span class="coverage-tag available">전망</span>' : ''}</td><td><button class="quiet" data-open-company="${escape(row.ticker)}" aria-label="${escape(row.name)} 대시보드 보기">보기</button></td></tr>`).join('')}</tbody></table>`;
  $('screen-empty').hidden = page.total > 0;
  $('screen-empty').textContent = loading ? '종목 자료를 불러오는 중입니다.' : error || screeningError || (allRows.length ? '조건에 맞는 종목이 없습니다. 숫자 조건을 완화하거나 데이터 범위를 전체로 바꿔보세요.' : '아직 불러온 종목 자료가 없습니다.');
  $('screen-result-count').textContent = `${fmt(page.total)}종목 일치 / 등록 ${fmt(allRows.length)}종목`;
  $('screen-page').textContent = `${page.page} / ${page.pages}`;
  $('screen-page-summary').textContent = page.total ? `${fmt((page.page-1)*page.pageSize+1)}–${fmt(Math.min(page.page*page.pageSize,page.total))}종목 표시 · 페이지당 ${page.pageSize}종목` : '표시할 종목 없음';
  $('screen-prev').disabled = page.page <= 1;
  $('screen-next').disabled = page.page >= page.pages;
  $('screen-download').disabled = !matches.length || loading;
  const hasPer = allRows.some(row=>finite(ttmPer(row)));
  $('screen-per-max').disabled = !hasPer;
  $('screen-per-max').placeholder = hasPer ? '제한 없음' : '실적 PER 미확보';
  $('screen-per-max').title = hasPer ? '' : '양수인 최근 연간 EPS와 주가가 있는 기업에만 표시합니다.';
  $('universe-source').innerHTML = `${sourceLink(universe.source)}${universe.source ? ' · ' : ''}${complete ? '목록과 실적·컨센서스의 데이터 제공 범위는 서로 다릅니다.' : '전체 상장종목 목록과의 대조가 아직 완료되지 않았습니다.'}${universe.expectedCount ? ` · 원자료 대상 ${fmt(universe.expectedCount)}종목` : ''}${demo ? '' : `${refreshHistory(refresh)}<span>전망이 없는 기업도 실적과 소개를 확인할 수 있습니다.</span>`}`;
  const sortValue = `${screenSort.key}:${screenSort.direction}`;
  $('screen-sort').querySelector('[data-custom-sort]')?.remove();
  if (![...$('screen-sort').options].some(option=>option.value===sortValue)) {
    const option = new Option(`${sortLabels[screenSort.key] || screenSort.key} ${screenSort.direction === 'asc' ? '오름차순' : '내림차순'}`,sortValue);
    option.dataset.customSort = 'true'; $('screen-sort').append(option);
  }
  $('screen-sort').value = sortValue;
  $('updated').textContent = `목록 기준 ${universe.asOf || '미확인'} · ${demo ? '가상 데이터' : update.text}`;
}
async function openCompany(ticker, view = 'dashboard') {
  if (!companies.some(company=>company.ticker===ticker)) return;
  $('search').value = '';
  filterCompanies(ticker);
  const alreadyLoaded = snapshot?.company?.ticker === ticker;
  if (!alreadyLoaded) { snapshot = null; loading = true; }
  showView(view);
  if (!alreadyLoaded) await loadSnapshot();
  $('main').scrollIntoView({block:'start'});
}
function renderProfile(mix) {
  const profile = snapshot?.profile;
  $('company-brief-headline').textContent = profile?.headline || snapshot?.company?.name || '기업 소개';
  $('company-brief-copy').textContent = profile?.summary || '주요 사업 소개를 확인하는 중입니다.';
  $('profile-headline').textContent = profile?.headline || (loading ? '기업 개요를 불러오는 중입니다.' : '기업 개요가 아직 등록되지 않았습니다.');
  $('profile-summary').textContent = profile?.summary || '기업을 선택하면 주요 사업과 매출 구조를 확인할 수 있습니다.';
  const details = Array.isArray(profile?.details) ? profile.details.filter(text => typeof text === 'string' && text.trim()) : [];
  $('profile-details').innerHTML = details.map(text => `<p>${escape(text)}</p>`).join('');
  $('profile-details').hidden = !details.length;
  $('profile-model').textContent = profile?.businessModel || '확인된 사업 설명을 수집한 뒤 표시합니다.';
  $('profile-businesses').innerHTML = (profile?.businesses || []).map((business, index) => `<div class="business-item"><span class="business-icon mix-color-${index % 6}" aria-hidden="true">${escape(business.name.slice(0, 1))}</span><div><strong>${escape(business.name)}</strong><p>${escape(business.description)}</p></div></div>`).join('') || empty('주요 사업 설명이 아직 없습니다.');
  $('profile-provenance').innerHTML = `<span>${mode() === 'demo' ? '가상 기업 설명' : profile?.sourceKind === 'listing_metadata' ? '거래소 등록 업종·주요제품' : '공식 자료 요약'}${profile?.checkedAt ? ` · 확인 ${escape(profile.checkedAt)}` : ''}</span>${(profile?.sources || []).map(sourceLink).join(' · ')}`;
  const leader = mix.segments[0];
  $('profile-mix-period').textContent = mix.status === 'ok' ? `${mix.year}년 ${mix.quarter}분기 · ${mix.dimension}` : '최근 분기 매출 구성';
  $('profile-mix-leader').textContent = leader ? `${leader.name} ${fmt(leader.share, 1)}%` : '매출 구성 확인 대기';
  $('profile-mix-note').textContent = leader ? `분기 매출 ${won(mix.totalRevenue)}억원 중 ${won(leader.revenue)}억원${mode() === 'demo' ? ' · 가상 수치' : ''}` : mix.reason;
}
function renderRevenueMix(mix) {
  $('mix-period').textContent = mix.status === 'ok' ? `${mix.year} Q${mix.quarter}` : '자료 대기';
  $('mix-basis').textContent = mix.status === 'ok' ? `${mix.dimension} · ${mix.basis === 'CFS' ? '연결' : '별도'} · 단독 분기` : '연간·누적 매출로 대체하지 않습니다';
  if (mix.status !== 'ok') {
    $('revenue-mix').innerHTML = empty(loading ? '매출 구성을 불러오는 중입니다.' : mix.reason);
    $('mix-source').textContent = '분기보고서·회사 IR의 매출 구성 자료를 확인한 뒤 표시합니다.';
    return;
  }
  const colors = ['#3b6fe8', '#72b5bc', '#9f8dc5', '#70839e', '#b7c9ed', '#b5c0d3'];
  let offset = 0;
  const circles = mix.segments.map((row, index) => {
    const segment = `<circle cx="80" cy="80" r="61" fill="none" stroke="${colors[index % colors.length]}" stroke-width="20" pathLength="100" stroke-dasharray="${row.chartShare} ${100 - row.chartShare}" stroke-dashoffset="${-offset}" transform="rotate(-90 80 80)"><title>${escape(row.name)} ${fmt(row.share, 1)}% · ${won(row.revenue)}억원</title></circle>`;
    offset += row.chartShare;
    return segment;
  }).join('');
  const label = `${mix.year}년 ${mix.quarter}분기 매출 구성. ${mix.segments.map(row => `${row.name} ${fmt(row.share, 1)}%`).join(', ')}.`;
  $('revenue-mix').innerHTML = `<div class="mix-donut"><svg viewBox="0 0 160 160" role="img" aria-label="${escape(label)}"><title>${escape(label)}</title>${circles}<text x="80" y="73" text-anchor="middle" class="donut-caption">분기 매출</text><text x="80" y="95" text-anchor="middle" class="donut-total">${won(mix.totalRevenue)}</text><text x="80" y="113" text-anchor="middle" class="donut-unit">억원</text></svg></div><div class="mix-legend">${mix.segments.map((row, index) => `<div class="mix-item"><span class="mix-swatch mix-color-${index % 6}" aria-hidden="true"></span><span class="mix-item-name">${escape(row.name)}</span><strong>${fmt(row.share, 1)}%</strong><small>${won(row.revenue)}억원</small></div>`).join('')}</div>`;
  $('mix-source').innerHTML = `${sourceLink({ label: mix.sourceLabel, url: mix.sourceUrl })}<span>${escape(mix.note || '')}</span>`;
}
function tableRows() {
  return displayRows().map(r => [r.period, r.periodEnd || '—', r.fiscalMonth ? `${r.fiscalMonth}월` : '—', r.status === 'estimate' ? 'E' : 'A', r.basis, won(r.revenue), percent(r.revenueYoy), percent(r.gpm), won(r.operatingProfit), percent(r.opm), won(r.netIncome), percent(r.npm), won(r.netIncomeParent), won(r.cash), percent(r.debtRatio)]);
}
const headers = ['회계 기간', '기말일', '결산월', '구분', '기준', '매출액', 'YoY', 'GPM', '영업이익', 'OPM', '순이익', 'NPM', '지배순이익', '현금', '부채비율'];
function render() {
  if (currentView === 'screener') {
    renderScreen(); renderWatchlist();
    $('download').disabled = !snapshot;
    $('main').setAttribute('aria-busy',String(loading));
    return;
  }
  $('connection-badge').href = '#sources';
  const demo = mode() === 'demo';
  const update = refreshSummary(currentRefresh());
  const publicData = snapshot?.sourceKind === 'public_snapshot';
  const hasFinancials = !!snapshot?.financials?.length;
  $('dashboard-content').hidden = !loading && !!snapshot && !hasFinancials;
  $('dashboard-unavailable').hidden = loading || !snapshot || hasFinancials;
  $('notice').classList.toggle('live', !demo);
  const refreshNote = update.successfulAt ? update.text : `현재 자료는 고정본 · ${update.text}`;
  $('notice').textContent = loading ? '기업 자료를 불러오는 중입니다.' : error ? `자료를 읽지 못했습니다: ${error}` : demo ? '샘플 데이터 · 기업 설명과 모든 수치는 가상입니다.' : snapshot?.sourceKind === 'market_public_snapshot' ? `DART 공시 실적 · 자료별 기준일과 결산일을 확인하세요. ${refreshNote}` : publicData ? `실제 공개자료 · 추정·컨센서스 ${snapshot.forecasts?.asOf || '기준일 미확인'} 보고서 고정본 · ${refreshNote}` : hasFinancials ? `저장된 수집 자료 · 기준일과 누락 항목은 출처를 확인하세요. ${refreshNote}` : '기업 개요만 제공 · 이 기업의 원화 실적 자료를 확보하지 못했습니다.';
  $('company-name').textContent = snapshot?.company.name || (loading ? '불러오는 중…' : '기업 스냅샷');
  $('company-symbol').textContent = snapshot?.company.sector?.slice(0, 1) || snapshot?.company.name.slice(0, 1) || 'E';
  $('company-basis').textContent = snapshot?.company.basis === 'OFS' ? '별도' : snapshot?.company.basis === 'CFS' ? '연결' : '기준 미확인';
  $('company-meta').textContent = snapshot ? [snapshot.company.ticker, snapshot.company.market, snapshot.company.sector, snapshot.company.fiscalMonth && `${snapshot.company.fiscalMonth}월 결산`, snapshot.company.basis === 'CFS' ? '연결 재무제표' : snapshot.company.basis === 'OFS' ? '별도 재무제표' : '재무 기준 미확인'].filter(Boolean).join(' · ') : '';
  $('price').textContent = snapshot?.quote && finite(snapshot.quote.price) ? `${fmt(snapshot.quote.price)}원` : '—';
  const quoteTime = quoteTimeLabel(snapshot?.quote || {});
  $('price').previousElementSibling.textContent = finite(snapshot?.quote?.price) ? `참고 주가${quoteTime ? ` · ${quoteTime}` : ' · 시각 미확인'}` : '주가 미확보';
  const capTime=Object.hasOwn(snapshot?.quote || {},'marketCapAsOf') ? quoteTimeLabel({asOf:snapshot.quote.marketCapAsOf,observedAt:snapshot.quote.marketCapObservedAt}) : quoteTime;
  $('market-cap').previousElementSibling.textContent = `시가총액${finite(snapshot?.quote?.marketCap) && capTime ? ` · ${capTime}` : ''}`;
  $('forecast-date').previousElementSibling.textContent = snapshot?.forecasts?.asOf ? '전망 기준일' : '전망 수집 시각';
  $('price').title = snapshot?.quote?.observedAt ? `${quoteTimeLabel({observedAt:snapshot.quote.observedAt})} · 거래일 또는 종가 기준일을 뜻하지 않습니다.` : '';
  $('market-cap').textContent = finite(snapshot?.quote?.marketCap) ? `${won(snapshot.quote.marketCap)}억원` : '—';
  $('forecast-source').textContent = demo ? '화면 확인용 가상 추정치' : snapshot?.forecasts?.label || '추정 자료 미등록';
  $('forecast-date').textContent = snapshot?.forecasts?.asOf || formatSeoulTime(snapshot?.forecasts?.observedAt) || '확인 전';
  $('period-label').textContent = frequency === 'annual' ? '최근 5개년 + 연간 추정 · A 실적 / E 추정' : `확보된 최근 ${Math.min(12, snapshot?.financials?.filter(row => row.frequency === 'quarterly').length || 0)}분기 · 단독 분기`;
  const rows = displayRows(), actual = rows.filter(r => r.status !== 'estimate'), latest = actual.at(-1) || rows.at(-1);
  const revenueLine = $('revenue-line').value, profit = profitSeries($('profit-type').value);
  kpi('revenue-kpi', latest, 'revenue', revenueLine, revenueLine === 'gpm' ? 'GPM' : 'YoY');
  kpi('profit-kpi', latest, profit.key, profit.margin, profit.shortMargin);
  const cashRows = actual.some(row => finite(row.cash)) ? actual : (snapshot?.financials || []).filter(row => row.frequency === 'annual').sort((a,b) => a.year-b.year).slice(-5).map(row=>({...row,label:`${row.year}A`}));
  kpi('cash-kpi', cashRows.at(-1), 'cash', 'debtRatio', '부채비율');
  $('cash-basis').textContent = !actual.some(row => finite(row.cash)) && cashRows.length ? '연말 기준 · 분기 잔액 미확보' : '기말 잔액';
  $('revenue-legend').textContent = revenueLine === 'gpm' ? '매출총이익률' : 'YoY';
  $('profit-title').textContent = profit.name;
  $('profit-legend').textContent = profit.marginName;
  $('revenue-chart').innerHTML = chart(rows, 'revenue', revenueLine, { barName: '매출액', lineName: revenueLine === 'gpm' ? 'GPM' : 'YoY' });
  $('profit-chart').innerHTML = chart(rows, profit.key, profit.margin, { barName: profit.name, lineName: profit.marginName });
  $('cash-chart').innerHTML = chart(cashRows, 'cash', 'debtRatio', { barName: '현금', lineName: '부채비율' });
  const valuation=snapshot?.valuation, band=snapshot?.perBand;
  $('valuation-kpi').innerHTML = `<strong>${fmt(valuation?.per,1)}</strong><small>배${valuation?.year ? ` · ${valuation.year}년 실적 기준` : ' · 연간 실적 기준'}</small>`;
  $('valuation-chart').innerHTML = renderPerBand(band);
  $('valuation-note').textContent = demo ? '가상 데이터 · 실제 투자 자료가 아닙니다.' : band?.note || '연간 실제 EPS × 배수로 계산한 참고 가격입니다. 적자·EPS 미확보 구간은 표시하지 않습니다.';
  growthTable();
  renderWatchlist(); renderOutlook(); renderConnection(); renderConsensus();
  const mix = revenueComposition(snapshot);
  renderProfile(mix); renderRevenueMix(mix);
  $('revenue-mix-panel').hidden = mix.status !== 'ok';
  $('view-revenue-mix').hidden = mix.status !== 'ok';
  $('data-table').innerHTML = `<table><thead><tr>${headers.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${tableRows().map(r => `<tr>${r.map(v => `<td>${escape(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  $('issues').textContent = error || (snapshot?.issues || []).join(' / ');
  $('updated').textContent = demo ? snapshot?.capturedAt ? `샘플 기준 ${formatSeoulTime(snapshot.capturedAt) || '미확인'} KST` : '가상 데이터' : `${snapshot?.checkedAt ? `공개자료 확인 ${snapshot.checkedAt} · ` : ''}${update.text}`;
  $('download').disabled = !snapshot;
  $('refresh').disabled = loading || !$('company').value;
  $('main').setAttribute('aria-busy', String(loading));
}
$('mode').addEventListener('change', changeMode);
$('open-screener').addEventListener('click',()=>showView('screener'));
$('screener-filters').addEventListener('submit',event=>{event.preventDefault();const matches=screeningMatches();if(matches.length===1)openCompany(matches[0].ticker);});
$('screener-filters').addEventListener('input',()=>{screenPage=1;renderScreen();});
$('screener-filters').addEventListener('change',()=>{screenPage=1;renderScreen();});
$('screen-reset').addEventListener('click',()=>{$('screener-filters').reset();screenPage=1;renderScreen();});
$('screen-sort').addEventListener('change',()=>{const [key,direction]=$('screen-sort').value.split(':');screenSort={key,direction};screenPage=1;renderScreen();});
$('screen-table').addEventListener('click',event=>{
  const company=event.target.closest('[data-open-company]');
  if(company){openCompany(company.dataset.openCompany);return;}
  const sorter=event.target.closest('[data-screen-sort]');
  if(!sorter)return;
  const key=sorter.dataset.screenSort;
  screenSort={key,direction:screenSort.key===key&&screenSort.direction==='desc'?'asc':'desc'};
  screenPage=1;renderScreen();
});
$('screen-prev').addEventListener('click',()=>{screenPage--;renderScreen();});
$('screen-next').addEventListener('click',()=>{screenPage++;renderScreen();});
$('screen-download').addEventListener('click',()=>{
  const cell=value=>{let text=value===null||value===undefined?'':String(value);if(typeof value==='string'&&/^[=+@-]/.test(text))text=`'${text}`;return `"${text.replaceAll('"','""')}"`;};
  const amount=value=>finite(value)?value/1e8:null;
  const rows=screeningMatches();
  const csvRows=[['종목 스크리닝 결과',mode()==='demo'?'가상 데이터':'실제 공개자료','목록 기준',screening?.universe?.asOf||'미확인','전체 목록 적재 완료',String(screening?.universe?.complete===true)],
    ['목록 출처',screening?.universe?.source?.label||'',screening?.universe?.source?.url||''],
    ['적용 조건',JSON.stringify(screeningFilters()),'정렬',`${screenSort.key}:${screenSort.direction}`],
    ['종목코드','기업명','시장','업종','실적 기간','기말일','회계 기준','시가총액(억원)','시세 기준일','시세 수신시각(KST)','매출액(억원)','영업이익(억원)','순이익(억원)','영업이익률(%)','매출 YoY(%)','PER(연간 실적, 배)','실적 제공','전망 제공'],
    ...rows.map(row=>[`'${row.ticker}`,row.name,row.market,row.sector,row.financialPeriod,row.periodEnd,row.basis,amount(row.marketCap),row.quoteAsOf,formatSeoulTime(row.quoteObservedAt),amount(row.revenue),amount(row.operatingProfit),amount(row.netIncome),row.opm,row.revenueYoy,ttmPer(row),row.financialsAvailable?'있음':'미확보',row.consensusAvailable?'있음':'미확보'])];
  const content='\uFEFF'+csvRows.map(row=>row.map(cell).join(',')).join('\r\n');
  const url=URL.createObjectURL(new Blob([content],{type:'text/csv;charset=utf-8'}));
  const link=document.createElement('a');link.href=url;link.download=`equity-screen-${mode()}.csv`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
$('search').addEventListener('input', () => { const before = $('company').value; filterCompanies(); if ($('company').value !== before) loadSnapshot(); });
$('company').addEventListener('change', loadSnapshot);
$('open-covered-company').addEventListener('click', async () => { $('mode').value = 'live'; initialTicker = '326030'; await changeMode(); showView('dashboard'); });
$('refresh').addEventListener('click', loadSnapshot);
$('forecast-year').addEventListener('change', () => { selectedYear = Number($('forecast-year').value); renderOutlook(); });
$('watchlist').addEventListener('click', event => { const button = event.target.closest('[data-ticker]'); if (button) openCompany(button.dataset.ticker,currentView==='overview'?'overview':'dashboard'); });
document.querySelectorAll('.navigation a').forEach(link => link.addEventListener('click', () => { if (link.dataset.view) showView(link.dataset.view); document.querySelectorAll('.navigation a').forEach(item => item.classList.toggle('nav-current', item === link)); }));
const viewButtons = [...document.querySelectorAll('[data-company-view]')];
viewButtons.forEach((button, index) => {
  button.addEventListener('click', () => showView(button.dataset.companyView));
  button.addEventListener('keydown', event => {
    const next = ({ ArrowRight: (index + 1) % 2, ArrowLeft: (index + 1) % 2, Home: 0, End: 1 })[event.key];
    if (next === undefined) return;
    event.preventDefault(); showView(viewButtons[next].dataset.companyView, true);
  });
});
$('view-dashboard').addEventListener('click', () => { showView('dashboard', true); $('tab-dashboard').scrollIntoView({ block: 'start' }); });
$('view-revenue-mix').addEventListener('click', () => { showView('dashboard'); $('revenue-mix-panel').scrollIntoView({ block: 'center' }); $('revenue-mix-panel').focus({ preventScroll: true }); });
for (const id of ['revenue-line', 'profit-type']) $(id).addEventListener('change', render);
document.querySelectorAll('[data-frequency]').forEach(button => button.addEventListener('click', () => { frequency = button.dataset.frequency; document.querySelectorAll('[data-frequency]').forEach(b => b.setAttribute('aria-pressed', String(b === button))); render(); }));
$('download').addEventListener('click', () => {
  // Text cells starting with spreadsheet formula characters are escaped.
  const csvCell = value => { let s = String(value ?? ''); if (/^[=+@-]/.test(s)) s = `'${s}`; return `"${s.replaceAll('"', '""')}"`; };
    const provenance = [`${snapshot.company.name} (${snapshot.company.ticker})`, mode() === 'demo' ? '모든 수치 가상' : '실제 공개자료', snapshot.forecasts.label, snapshot.forecasts.asOf || '추정 기준일 미확인', '금액: 억원', '시세 기준일', snapshot.quote?.asOf || '미확인', '시세 수신시각(KST)', formatSeoulTime(snapshot.quote?.observedAt) || '미확인'];
  const estimates = forecastRows(snapshot).map(row => [row.year, row.status === 'estimate' ? 'E' : 'A', row.basis, won(row.revenue), won(row.operatingProfit), won(row.netIncome), won(row.netIncomeParent), fmt(row.eps), fmt(row.bps)]);
  const mix = revenueComposition(snapshot);
  const composition = mix.status === 'ok' ? [[], ['최근 분기 매출 구성', mix.period, mix.basis, mix.dimension, mix.sourceLabel, mix.sourceUrl || '', mix.checkedAt || ''], ['항목', '매출액(억원)', '비중(%)'], ...mix.segments.map(row => [row.name, won(row.revenue), fmt(row.share, 2)])] : [[], ['최근 분기 매출 구성', mix.reason]];
  const consensus = snapshot.consensus?.rows?.length ? [[], [snapshot.consensus.label, snapshot.consensus.asOf, snapshot.consensus.source.url], ['연도','매출액(억원)','영업이익(억원)','순이익(원문 표기, 억원)','EPS(원)','BPS(원)'], ...snapshot.consensus.rows.map(row=>[row.year,won(row.revenue),won(row.operatingProfit),won(row.netIncome),row.eps,row.bps])] : [];
  const sources = (snapshot.sources || []).map(source=>[source.label,source.url]);
  const content = '\uFEFF' + [provenance, headers, ...tableRows(), [], ['연간 추정실적 · 동일 추정자료 기준'], ['연도', '구분', '기준', '매출액', '영업이익', '순이익', '지배순이익', 'EPS(원)', 'BPS(원)'], ...estimates, ...consensus, ...composition, [], ['자료 출처'], ...sources].map(r => r.map(csvCell).join(',')).join('\r\n');
  const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a'); a.href = url; a.download = `snapshot-${snapshot.company.ticker}-${frequency}-${mode()}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
const initialMode = initialParams.get('mode');
if (hostedStatic) {
  $('mode').querySelector('[value="live"]').textContent = '기업 공개자료';
  $('refresh').hidden = true;
}
$('mode').value = ['demo', 'live'].includes(initialMode) ? initialMode : 'live';
showView(initialParams.get('view') || 'screener');
changeMode();
