# tests/ 의 파일은 `python tests/test_*.py` 로 실행하는 스크립트형 검증입니다 (README 5장 참고).
# 저장소 루트에서 pytest 를 돌릴 때 이 폴더의 스크립트를 수집하지 않도록 합니다.
collect_ignore_glob = ["tests/*", "*.py"]
