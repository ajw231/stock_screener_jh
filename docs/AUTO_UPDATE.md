# 데이터 수집과 배포 설정

확인일: 2026-12-02

직접 발급받아 입력할 값은 **DART 인증키 하나**입니다. 기업 검색·최근 5년 실적·향후 2~3년 공개 전망을 보는 범위로 구성했습니다. PER 밴드는 과거 연간 실제 EPS에 배수를 곱해 계산합니다.

## 1. Dart API

### 1. 왜 필요한가

기업이 공시한 매출액·영업이익·순이익 등 실제 실적을 갱신하기 위해 사용합니다. 과거 실적은 초기 자료에 포함되어 있고, 이후 신규·정정 공시를 확인합니다. 공시 실적을 전망치와 구분하는 기준 자료입니다.

### 2. 어떻게 수집할 수 있는가 — 경로

1. [Open DART 인증키 신청](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do) → **인증키 신청/관리 → 인증키 신청**.
2. **개인**을 선택하고 이메일·비밀번호·용도를 입력합니다. 용도 예: `개인용 국내 상장기업 실적 스크리닝 페이지`.
3. **인증키 신청/관리 → 인증키 관리**에서 발급된 키를 확인합니다.
4. GitHub 저장소의 **Settings → Secrets and variables → Actions → Secrets → New repository secret**을 엽니다.
5. **Name: `DART_API_KEY`**, **Secret: 발급받은 인증키**로 저장합니다.

이후 코드는 DART 공시 목록과 재무제표 API를 호출합니다. 사용자가 기업별로 파일을 다운로드하거나 키를 반복 입력할 필요는 없습니다. 로컬에서만 시험하려면 프로젝트의 `.env.example`을 `.env`로 복사해 `DART_API_KEY=발급키`를 입력합니다. `.env.example` 자체에는 실제 키를 쓰지 않습니다.

## 2. NAVER 증권 공개 자료

### 1. 왜 필요한가

앞으로 2~3년의 공개 실적 전망, 실제 EPS·BPS, 주가 등 공시 실적만으로 채울 수 없는 간단한 기업 뷰를 보완합니다. 유료 데이터 계약이나 증권사 계좌·API 키를 준비하지 않습니다.

### 2. 어떻게 수집할 수 있는가 — 경로

[NAVER 증권](https://stock.naver.com/) → 기업 검색 → **종목분석·재무정보의 연간 예상치**, **차트·시세**를 기준으로 공개 자료를 수집합니다. 종목마다 원문 링크와 확인 시각을 함께 저장합니다. 사용자 입력값은 없습니다.

수집은 `scripts/refresh_naver.py`를 통해 실행됩니다. 공개 화면에 전망이 없거나 수집 경로가 바뀐 기업은 미확보로 표시하고 이전 정상 자료를 유지합니다. 3년치가 모두 제공되지 않으면 존재하는 연도만 표시하며, 임의로 전망치를 만들지 않습니다. 무료 공개 자료 수집 경로이므로 실제 접속·구조 검증 결과는 첫 실행 보고서에서 확인합니다.

## 3. GitHub Pages — 온라인 주소와 자동 실행

### 1. 왜 필요한가

PC를 꺼도 페이지에 접속하고 정해진 시간에 자료를 갱신하기 위해 사용합니다. GitHub Actions의 기본 인증으로 배포하므로 별도 배포 토큰을 발급받지 않습니다.

### 2. 어떻게 설정하는가 — 경로

1. GitHub에서 새 저장소를 만듭니다. **무료 GitHub Pages를 사용할 때는 Public 저장소**로 만들며, 코드와 배포 화면이 공개됩니다. 개인 비밀번호나 개인 자료는 포함하지 않습니다.
2. GitHub Desktop에서 저장소를 복제하고, 제공 ZIP의 **`source/` 폴더 안의 내용**을 저장소 최상위에 복사한 뒤 Commit → Push 합니다. `package.json`, `config/`, `src/`, `public/`, `scripts/`, `.github/`가 바로 보여야 합니다. `.github`와 `.gitignore`도 포함합니다. 큰 공시 데이터 파일이 있어 브라우저 직접 업로드보다 GitHub Desktop을 사용합니다. `.env`, 원본 `data/raw/`, 기존 `.git/`는 올리지 않습니다.
3. **Settings → Pages → Build and deployment → Source → GitHub Actions**를 선택합니다.
4. 위 안내대로 **`DART_API_KEY` 하나**를 Repository secret으로 등록합니다.
5. **Actions → Refresh market and deploy → Run workflow**를 실행합니다. 첫 실행은 **full_refresh** 체크를 켜서 전체 종목을 수집합니다. 성공 후 `deploy`의 사이트 링크 또는 **Settings → Pages → Visit site**를 엽니다.
6. 기업 검색·실적·전망 표시를 확인한 뒤 **Settings → Secrets and variables → Actions → Variables → New repository variable**에서 **Name: `AUTO_UPDATE_ENABLED`**, **Value: `true`**를 저장합니다.

매일 한국시간 **오전 2시 17분** 예약으로 자료를 수집하고 사이트를 다시 배포합니다. DART는 신규·정정 공시를 매일 확인하고, NAVER는 400개씩 순환하여 전체 종목을 약 일주일마다 확인합니다. GitHub 상황에 따라 실제 실행은 늦어질 수 있습니다. 멈추려면 `AUTO_UPDATE_ENABLED`를 `false`로 바꾸면 됩니다. `Run workflow` 수동 실행은 계속 가능합니다.

## 확인할 것

- 키 등록 전이나 실제 첫 실행 전에는 온라인 자동 갱신이 완료된 상태가 아닙니다.
- 일부 자료 수집에 실패해도 정상 자료는 유지합니다. 부분 갱신 후 배포된 경우 마지막 작업이 점검 필요 상태로 표시될 수 있으며, Actions의 `market-refresh-report`에서 원인을 확인합니다.
- EPS·전망·매출 구성이 미공시 또는 미제공인 기업은 빈칸과 원문 링크로 표시합니다.
- 실적 기준 PER 밴드는 연간 실제 EPS를 적용한 회고용 비교이며, 당시 선행 추정치로 만든 밴드나 투자 백테스트가 아닙니다.
- 무료 Pages의 Public 저장소에는 비밀키가 아닌 공개 데이터만 저장합니다. 키는 Repository secrets 또는 로컬 `.env`에 둡니다.

공식 설정 안내: [DART](https://opendart.fss.or.kr/uss/umt/EgovMberInsertView.do), [GitHub Secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets), [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages), [Pages 무료 이용 범위](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site).
