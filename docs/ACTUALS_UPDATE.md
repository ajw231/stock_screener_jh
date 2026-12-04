# 실적·밸류에이션 스크리너 — 2026-12-05

전망치·컨센서스·예상 성장률·예상 PER/PBR 화면과 수집을 중단한 버전입니다.
실제 재무실적과 주가를 사용합니다.

## 이번 변경

- 2021년 1월 이후 **실적 기준 PER·PBR 배수 추이 / 가격 밴드**를 전환합니다.
- 현재 배수, 과거 최저·최고 배수, **과거 대비 현재 위치**를 표시합니다.
- 스크리너에서 PBR 상한, PER/PBR 과거 위치 상한으로도 검색합니다.
- 2,662개 등록 기업을 같은 수집 절차로 확인합니다. 종목별 확보 범위는 `docs/ACTUALS_COVERAGE.csv`에 기록합니다.
- 손실 또는 EPS가 0 이하인 기간은 PER을 계산하지 않습니다. BPS가 양수이면 PBR은 표시합니다.
- 상장 전 기간과 원자료 누락을 임의 숫자로 채우지 않습니다.

## GitHub에 적용

1. GitHub Desktop에서 저장소 `stock_screener_jh`를 선택하고 **Repository → Show in Explorer**를 누릅니다.
2. 압축파일 안의 `public`, `src`, `config`, `scripts`, `test`, `docs`, `.github` 폴더와 `package.json`, `README.md` 등 **전체 내용을 저장소 최상위에 복사하고 덮어씁니다.**
   `package.json`과 `.github`가 기존 파일과 같은 위치여야 합니다. 별도 하위 폴더에 넣지 않습니다.
3. GitHub Desktop에서 변경 목록에 `config/market-actuals.json`과 `public/app.mjs`가 있는지 확인합니다.
4. **Commit to main → Push origin**을 누릅니다.
5. GitHub **Actions → Publish site**의 새 실행이 성공하면 사이트를 새로고침합니다.

배포는 저장된 자료로 빌드하므로 수집이 끝날 때까지 기다리지 않습니다.
새 키를 발급받거나 `.env`를 업로드할 필요가 없습니다.

## 자동 갱신

- **Refresh actual valuation data**: 한국시간 03:37 / 09:37 / 15:37 / 21:37 예약. 저장한 종목별 진행 상태를 이어받습니다.
- 같은 날 이미 성공한 항목은 다시 요청하지 않습니다. 실패한 요청이 기존 성공 자료를 지우지 않습니다.
- 주가·시가총액·연간 실제 EPS/BPS 수집에는 API 키가 필요 없습니다.
- 예약을 끄려면 저장소 Actions Variables의 `AUTO_UPDATE_ENABLED`를 `false`로 설정합니다.
- 이미 설정한 `DART_API_KEY`는 분기 공시 및 사업 설명 갱신에 계속 사용합니다.
- 예전 **Fill all company consensus** 작업은 실행되지 않습니다. 남아 있는 파일도 비활성 내용으로 덮어씁니다.
- 바로 갱신하려면 **Actions → Refresh actual valuation data → Run workflow**를 누릅니다.

## 계산 기준

| 항목 | 기준 |
|---|---|
| PER | 해당 날짜 주가 ÷ 실제 연간 EPS |
| PBR | 해당 날짜 주가 ÷ 실제 연간 BPS |
| 과거 연도 | 해당 회계연도의 사후 확정 연간 실적 |
| 진행 중 회계연도 | 직전 연간 실적 |
| 주가 간격 | 월별 종가. 진행 중인 월은 수집 시 확보한 최신 거래일 |
| 과거 위치 | 계산 가능한 과거 월별 배수 중 현재 배수 이하인 관측치 비율. 최소 12개 필요 |
| 가격 밴드 | 같은 연간 EPS/BPS × 안내 배수. 안내 배수는 과거 배수 분포 참고 |
| 회계 기준 | 연결/별도 및 결산월 구분, 같은 기준 안에서 계산 |
| 금액 표시 | 기본 십억원. 연매출 10조원 초과 기업은 조원 |

**선행 PER·PBR 또는 당시 알려진 정보만으로 계산한 지표가 아닙니다.**
가격과 주당지표의 분할 조정 일치가 확인되지 않은 구간은 비교에 한계가 있습니다.
명시적으로 확인된 조정 불일치와 미해결 분할은 계산에서 제외합니다.

## 데이터 출처

1. 네이버 증권 기업분석
   1. 필요한 이유: 확정 연간 EPS/BPS, 연간 실적 보충, 주가와 시가총액.
   2. 경로: 네이버 증권 → 종목 → 종목분석 → 기업현황 → Financial Summary의 연간 실적 열. `(E)`, `(P)`, `(F)` 열은 저장하지 않습니다.
2. DART
   1. 필요한 이유: 기존 공시 실적과 분기 재무제표, 사업 개요·매출 구조.
   2. 경로: Open DART의 공시 재무자료. 자동 갱신 키는 저장소 Settings → Secrets and variables → Actions → `DART_API_KEY`에 보관합니다. 기존 설정이면 추가 작업이 없습니다.

## 개발 확인

Node.js 24 이상, Python 3.12 이상. 외부 패키지 설치 없이 실행합니다.

```text
npm run check:source
npm test
python -m unittest discover -s test -p "test_*.py"
npm run build
npm run check:static
```

`dist`가 GitHub Pages 배포 결과입니다. 생성된 JSON까지 함께 배포해야 하므로 HTML 한 개만 업로드하지 않습니다.
