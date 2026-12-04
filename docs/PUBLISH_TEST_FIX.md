# PER 수집 후 배포 테스트 실패 수정

오류: Test the saved source → test/server.test.mjs에서 실제 PER 숫자를 null과 비교해 실패했습니다. 데이터 수집 전 상태를 고정한 테스트가 원인입니다.

## 적용

1. stock-screener-publish-fix.zip을 압축 해제합니다.
2. GitHub Desktop → Repository → Show in Explorer로 연 기존 저장소에 압축 내용물을 덮어씁니다. package.json이 기존 파일과 같은 위치에 있어야 하며 .github 폴더도 복사합니다.
3. Commit → Push origin.
4. Actions → Publish site의 새 실행을 확인합니다. 자동 실행이 없으면 Run workflow → main. 이전 실패 실행의 Re-run jobs는 예전 코드를 다시 실행할 수 있으니 새 실행을 사용합니다.

배포만 다시 하려면 데이터를 재수집할 필요가 없습니다. 이 ZIP은 코드 수정본으로, 기존 config 데이터와 DART_API_KEY를 덮어쓰지 않습니다.

## 수정 및 검증

- 실제 종목 PER이 항상 null이어야 한다는 조건을 제거하고, 계산 가능한 경우 가격÷실제 EPS 및 목록·상세 값의 일치를 검증합니다. 미확보·적자일 때 null 검증은 유지합니다.
- 주가와 EPS가 바뀌는 경우, 미확보·0·적자 EPS가 들어오는 경우를 API 테스트에 추가했습니다.
- 독립적으로 저장한 스냅샷에 이후 수집된 기업 설명·매출 구성이 섞이지 않도록 했습니다.
- 배포 압축파일을 새 폴더에 풀어 초기 데이터와 수집 후 상태를 재현한 테스트 데이터 양쪽에서 테스트·빌드·정적 검사를 수행합니다. 테스트 데이터는 배포 ZIP에 실제 수집 결과로 넣지 않습니다.

전체 종목 수집은 Fill all company data에서 tickers를 비워 실행합니다. 항목별 수집률 확인은 UPDATE_2026-12-04.md를 참고하세요. 배포 성공이 전 종목의 모든 자료 확보 완료를 의미하지 않습니다.
