# 배포 파일 누락 복구 (2026-12-04)

`npm test`에서 `export-preview.test.mjs`가 `ERR_MODULE_NOT_FOUND`로 실패한 배포를 복구합니다.
기존 전달 ZIP에서 빌드 스크립트가 누락된 것을 확인했습니다. 복구 ZIP에는 전체 실행 코드·검사 코드·워크플로를 포함합니다.

1. `equity-source-repair-2026-12-04.zip` 압축을 풉니다.
2. GitHub Desktop → Repository → Show in Explorer로 연 저장소 폴더에 **압축 안 내용 전체**를 복사하고 기존 파일을 덮어씁니다. 압축 폴더 자체를 한 단계 더 넣지 않습니다.
3. Commit to main → Push origin.
4. GitHub 웹 Code → scripts에서 `export-preview.mjs`, `check-static.mjs`, `check-source.mjs`가 있는지 확인합니다.
5. Actions → Publish site의 새 실행을 확인합니다. 자동 실행이 없다면 Run workflow로 main을 실행합니다.

복구 ZIP에는 config 데이터와 실제 인증키가 들어 있지 않으므로 기존 데이터를 덮어쓰거나 DART 키를 재등록할 필요가 없습니다.
새 실행에서는 파일 존재 확인 → 테스트 → 빌드 → 정적 사이트 검증 → 게시 순서가 각각 표시됩니다.

새로 설치할 때는 `equity-snapshot-complete-2026-12-04.zip`의 source 안 내용을 사용합니다. 이미 저장소가 있으면 위 복구 ZIP을 사용합니다.
실제 GitHub 온라인 배포 결과는 새 실행에서 확인해야 합니다.
