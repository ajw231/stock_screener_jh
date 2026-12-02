# 첫 배포 갱신 오류 수정 (2026-12-02)

이 패치는 기존 저장소의 코드 4개와 회귀 테스트 3개를 교체합니다. API 키와 데이터 파일은 포함하지 않습니다.

1. ZIP을 압축 해제합니다.
2. 안의 `.github`, `scripts`, `test`, `docs` 폴더를 GitHub Desktop의 Repository → Show in Explorer로 연 저장소 폴더에 복사하고 같은 파일을 덮어씁니다.
3. GitHub Desktop에서 변경 파일 확인 → Summary에 `Fix first refresh` 입력 → Commit to main → Push origin.
4. GitHub 웹 Actions → Refresh market and deploy → Run workflow → main, full_refresh 체크 → 실행합니다. 이전 실패 실행의 Re-run jobs 대신 새 실행을 시작해야 새 커밋이 적용됩니다.

## 수정 내용

- DART: 일부 보고서가 API에 아직 반영되지 않으면 해당 기업·연도의 기존 자료를 보존하고, 정상 수집된 다른 기업·연도는 저장합니다. 대기 중인 공시는 처리 완료로 표시하지 않으며 조회 시작점을 유지해 재시도합니다. 모든 대상이 대기 중이면 성공으로 표시하지 않습니다.
- NAVER: EUC-KR 주가 XML을 먼저 디코딩한 후 파싱합니다. 한 구성요소의 파싱 오류가 다른 구성요소의 정상 수집 결과를 버리지 않도록 수정합니다. 접근 차단 및 요청 제한은 계속 즉시 중지합니다.
- 오류 보고: `local_error` 등 기존에 누락되던 허용 오류 코드를 표시합니다. 원문 응답, 인증키, 예외 메시지는 공개하지 않습니다.
- 배포: 사용 가능한 정상 자료가 있는 부분 갱신은 배포한 뒤 경고로 표시합니다. 데이터가 모두 최신이라는 의미는 아니며 웹의 갱신 상태와 report에 부분 갱신이 남습니다.

검증: Python 111개, Node 57개 테스트 통과. 실제 NAVER 응답에 대한 수정 효과와 온라인 배포 성공 여부는 새 GitHub 실행에서 확인해야 합니다. 첨부 로그만으로 NAVER 예외의 정확한 원인은 확정되지 않았습니다.
