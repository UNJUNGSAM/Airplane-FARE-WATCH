# 작업 규칙 (Claude Code)

## 작업 마무리: 항상 main에 합쳐 사이트에 반영
- 저장소 주인의 요청(2026-12-10): **작업이 끝나면 매번 PR을 main에 합쳐(merge) 사이트에 반영한다.** 따로 묻지 않는다.
- 순서:
  1. 테스트 4종을 통과시킨다: `python3 tests/config_test.py`, `tests/smoke_test.py`, `tests/static_check.py`, `tests/ui_helpers_test.py`.
  2. 브랜치에 push하고 PR을 만든다.
  3. GitHub CI(`test`)가 통과하고 충돌이 없으면 Ready for review로 바꾼 뒤 squash merge한다.
- CI가 실패하거나 충돌이 나면 합치지 않는다. 고친 뒤 다시 확인한다.

## 저장소 규칙
- `streamlit_app/` 또는 `app/`를 바꾸면 `requirements.txt`의 `# 갱신: ...` 줄을 올린다. 이 줄이 바뀌어야 Streamlit Cloud가 새 코드로 재시작한다.
- `data/flights.db`(실제 감시 데이터)는 커밋하지 않는다. 자동 조회 봇이 계속 갱신하는 파일이라, 커밋하면 충돌이 난다. 화면 시험은 DB 복사본(`DB_PATH` 환경 변수)으로 한다.

## 설명 방식
- 사용자는 프로그래밍 비전공자다. 결과는 한국어로, 쉬운 말로 설명한다.
