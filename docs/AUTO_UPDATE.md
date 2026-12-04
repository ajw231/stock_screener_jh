# 3시간 초과 수정 및 배포 안내 (2026-12-04)

최신 전체 종목 기업 설명·매출 구성 패치는 [적용 안내](UPDATE_2026-12-04.md)를 먼저 따르세요. 기존 DART_API_KEY를 그대로 사용합니다.

이 안내가 이전 full_refresh/하루 1회 갱신 안내를 대체합니다. 키는 DART_API_KEY 하나입니다.

## 패치 적용과 사이트 게시

1. `equity-deploy-fix-2026-12-04.zip`을 압축 해제합니다.
2. GitHub Desktop → Repository → Show in Explorer로 연 저장소 폴더에 압축 안 `.github`, `scripts`, `public`, `test`, `docs`를 복사하고 같은 파일을 덮어씁니다. 키와 데이터 파일은 패치에 포함하지 않습니다.
3. Commit → Push origin.
4. GitHub 웹 Settings → Pages → Source가 GitHub Actions인지 확인합니다.
5. Actions → **Publish site**에서 새 실행을 확인합니다. 자동 실행이 없다면 Run workflow → main으로 시작합니다. 기존 실패 실행의 Re-run jobs는 사용하지 않습니다.
6. publish 작업 성공 후 Settings → Pages → Visit site.

**Publish site는 외부 수집 없이 저장된 자료로만 게시합니다.** 게시 성공이 모든 종목의 시세·전망 수집 완료를 의미하지는 않습니다. 빈 항목과 수집 시각은 화면에 남습니다.

## 1. Dart API

### 1. 왜 필요한가
기업의 공시 실적을 갱신합니다. 초기 과거 자료는 이미 포함되어 있으며 이후 신규·정정 공시를 확인합니다.

### 2. 어떻게 수집할 수 있는가 (경로)
[Open DART](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do) → 인증키 신청/관리 → 개인 인증키 신청 → 발급 키 확인.
GitHub 저장소 → Settings → Secrets and variables → Actions → Secrets → New repository secret → Name `DART_API_KEY`, Secret에 발급 키 입력. 기존 등록 키는 그대로 사용합니다.

## 2. 네이버 공개 자료

### 1. 왜 필요한가
공개된 실적 전망, 시세, 과거 주가를 보충합니다. 없는 전망 연도는 임의로 만들지 않습니다.

### 2. 어떻게 수집할 수 있는가 (경로)
[네이버 증권](https://stock.naver.com/)의 종목 재무·시세 공개 응답을 프로그램이 읽습니다. 사용자가 발급받거나 입력할 키는 없습니다. 응답 변경이나 제한 시 일부 항목은 기존 자료 또는 빈 값으로 남습니다.

## 짧게 나누어 갱신하기

- DART 키 등록 후 Actions → **Refresh market and deploy** → Run workflow. 기존 `full_refresh` 입력은 제거했습니다.
- 출처별 약 5분의 수집 예산을 적용합니다. 이미 진행 중인 HTTP 요청이 끝나는 데 시간이 더 걸릴 수 있습니다. 전체 refresh 작업 제한은 20분입니다.
- 네이버는 한 번에 최대 400종목이며 응답 시간에 따라 더 적게 처리합니다. 예산에 도달하면 정상 자료와 위치를 저장하고 다음 실행에서 이어갑니다. 중간에 멈춘 종목은 같은 위치에서 재시도합니다.
- DART는 미반영 보고서·미처리 기업 연도를 처리 완료로 기록하지 않습니다. 확인된 기업 연도만 저장하고 나머지 공시는 다시 확인합니다.
- 정상 자료를 테스트하고 Git에 저장한 뒤 새 자료로 사이트를 배포합니다. 갱신 실패가 이미 게시된 사이트를 중단시키지 않습니다.
- 10종목/25요청 단위로 진행 로그가 출력됩니다. `market-refresh-report`에서 결과를 확인합니다. 정상 수집 후 `market-refresh-checkpoint`도 2일간 보관합니다.

자동 갱신: Settings → Secrets and variables → Actions → **Variables** → `AUTO_UPDATE_ENABLED` = `true`.
한국시간 02:17, 06:17, 10:17, 14:17, 18:17, 22:17 기준(4시간 간격)입니다. GitHub 실행 지연이 가능하며 전체 한 바퀴 소요 시간은 응답 속도에 따라 달라집니다.

무료 Pages는 Public 저장소를 사용하므로 코드와 공개 데이터가 공개됩니다. 실제 키는 Secrets에만 등록합니다.
로컬 테스트와 정적 사이트 검증은 실제 GitHub 배포 성공이나 모든 외부 응답의 정상 수집을 보증하지 않습니다. 온라인 결과는 새 실행에서 확인합니다.
