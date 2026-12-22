# EQUITY RESEARCH AI v3.0

한·미 중기투자 리서치·리밸런싱 플랫폼. 통합계획서 v3.0(9-1장 포함)의 Phase 1~4 구현본입니다.
NAS의 Docker 하나로 계산 엔진, API 서버, 웹앱이 함께 돌아갑니다. **주문 기능은 없습니다.** 주문표 CSV를 보고 증권사 앱에서 직접 주문합니다.

## 구성

| 파일 | 역할 |
|---|---|
| `methodology.py` | 4개 방법론(배당·가치, 퀀트·차트·소프, 버핏, 정성) — 대시보드와 같은 계산 |
| `scorecard.py` | 100점 스코어카드, 9대 Risk Gate, 판정(후보·관찰·회피·데이터 부족) |
| `charter.py` | 투자원칙 가격 규칙: 손절가 = 방법론 손절가와 기준가 −12% 중 높은 값, 사용자 확정가 |
| `rebalance.py` | 권장 주문 수량, 20% 상한(FORCE_TRIM_CAP), 주문표 CSV(BOM) |
| `review.py` | 규칙 점검 + Claude AI 점검(의견만, 하루 호출 상한) |
| `dart.py` | Open DART 재무(연결 우선): 자기자본비율·부채비율·영업이익률 |
| `toss.py` | 토스증권 Open API 조회 전용: 현재가·환율·보유. 토큰 1개 캐시, 주문 경로는 코드에서 차단 |
| `common.py` | pykrx·yfinance 일봉·재무, 기술적 지표, 데모 데이터 |
| `pipeline.py` | 수집(하루 2회) → 조립(요청마다) → 판정 이력 저장 |
| `server.py` | FastAPI: 접속 토큰 인증, `/api/v3/*`, 웹앱 제공, 스케줄러 |
| `web/index.html` | 웹앱 7개 화면 (예시 데이터 내장 — 파일만 열어도 둘러보기 가능) |
| `config.yaml` | 투자원칙·Gate 기준·관심종목 13개·정성 점검 기본값·스케줄 |

## 1. 처음 설치 (NAS)

1. 이 폴더를 NAS에 복사합니다 (예: `/volume1/docker/equity-research`).
2. `.env.example` 을 `.env` 로 복사하고 값을 채웁니다.
   - `APP_TOKEN`: 32자 이상 무작위 문자열. 웹앱 첫 화면에 입력합니다.
   - `DART_API_KEY`, `TOSS_CLIENT_ID`·`TOSS_CLIENT_SECRET`(이 시스템 전용으로 새로 발급), `TOSS_ACCOUNT`(보유 불러오기용, 선택), `ANTHROPIC_API_KEY`(AI 점검, 선택)
3. 토스증권 WTS → 설정 → Open API → **허용 IP 관리**에 NAS의 공인 IP를 등록합니다. 안 하면 403이 납니다.
4. `mkdir data && sudo chown 1000:1000 data` (컨테이너가 uid 1000으로 실행됩니다)
5. `docker compose up -d --build`
6. 같은 네트워크의 PC·휴대폰에서 `http://<NAS_IP>:8000` 접속 → 토큰과 마스터 비밀번호 입력.

**보안 권장**
- 공유기 포트포워딩은 하지 마세요. 밖에서는 Tailscale 같은 VPN으로 접속합니다.
- 브라우저 금고(PBKDF2 60만 회 · AES-GCM 256)는 HTTPS에서만 동작합니다. 시놀로지 리버스 프록시로 HTTPS를 켜면 토큰을 기기에 암호화해 저장할 수 있고, http 에서는 매번 토큰을 입력합니다.
- 증권사·DART·Claude 키는 `.env` 에만 있고 웹앱으로 내려가지 않습니다. 백업 JSON에도 들어가지 않습니다.

## 2. 첫 실데이터 실행 때 확인할 것 (Phase 5)

작업 환경에서는 KRX·Yahoo·토스증권·DART에 접속할 수 없어 **예시 데이터로만 검증**했습니다. NAS에서 아래를 확인해 주세요.

1. `docker compose logs -f` 에서 `[오류]`·`[알림]` 줄 확인.
2. **토스증권 응답 형식**: 공개 문서에 시세 응답 필드 이름이 없어 여러 이름을 시도합니다. 설정 화면의 토스증권 상태가 '현재가 시각'이 아니라 오류면 `data/toss_last_prices.json` 내용을 보내 주세요. 필드 이름을 맞춰 드립니다. 시세 쿼리 이름이 다르면 `config.yaml` 의 `toss.price_query_param`, 종목 심볼이 다르면 관심종목의 `toss_symbol` 을 고칩니다.
3. **재무 지표 대조**: 스코어카드 → 종목을 누르면 지표와 출처가 나옵니다. 국내 종목은 사업보고서와 대조하고, 틀리면 `config.yaml` 의 `overrides` 에 적습니다.
4. 리밸런싱 화면에서 보유 수량·평균가·현금을 입력(또는 '토스증권 보유 불러오기')하고 저장합니다.

## 3. 매일 쓰는 흐름

메뉴는 **운영**(계좌를 관리하는 화면)과 **투자**(종목을 고르고 가격·비중을 정하는 화면)로 나뉩니다.

투자
1. **투자 방법론**: 20→7→4→3~5 단계, 판정 기준표, 4개 방법론의 점수·가격 공식, 시장 국면 규칙
2. **종목 스크리닝**: 관심종목 + CSV 후보(추천 요청문 복사 → 붙여넣기) → 기준표 통과 → 3~5개 선택(자동 선택, 업종 겹침 경고) → 매수 구간·내 매수가·손절·매도 검토가. 종목코드가 있는 후보는 '관심종목 추가'로 실데이터 수집 대상에 넣습니다.
3. **통합 신호등**: 방법론 가중치·켈리 배수·종목당 상한(≤20%)·종목 수 조정, 시장 국면 체크, 종목 플래그 → 방법론별 TOP, 신호등 카드(방법론별 가격 + 투자원칙 최종가), 켈리 비중 → **리밸런싱 목표로 보내기**
4. **스코어카드 / Risk Gate**: 100점 점수와 탈락 사유
5. **포트폴리오 확정**: 막대로 매수·매도·손절가 조정 → 규칙 점검은 즉시, AI 점검은 1.5초 뒤 자동 → 위반이 없으면 **확정**
6. **AI 에이전트 최종 점검** (포트폴리오 확정 화면 아래): 대화로 질문하면 에이전트가 점수·Gate·가격·리밸런싱을 읽기 전용 도구로 조회해 답하고, 가격을 바꿀 필요가 있으면 규칙을 통과한 값만 **제안 카드**로 보여줍니다. '슬라이더에 적용' 후 '확정'을 눌러야 저장됩니다. 대화 한 번 = AI 사용 1회 (`llm.daily_limit` 공유).

투자 화면에서 바꾼 값은 화면 안에서 바로 다시 계산되고, **NAS에 저장**을 누르면 모든 화면과 자동 계산에 반영됩니다.

운영
1. **개요**: 국내·해외·현금 비중, 통합 포트폴리오, 손절 경보·상한 초과·현금 부족·오늘 확인할 것
2. **리밸런싱 · 주문표**: 목표 비중 확인 → **주문표 CSV** → 증권사 앱에서 직접 주문
3. **운영 현황 · 설정**: 자동 계산·데이터 소스·관심종목 관리·백업

자동 계산: 매일 07:10(미국 장 마감 후)·16:10(국내 장 마감 후) 전체 계산, 장중 5분마다 토스증권 현재가 갱신. 설정 화면의 '지금 다시 계산'으로 바로 돌릴 수도 있습니다.

## 4. 바꿀 수 있는 기준 (config.yaml)

- `gates.g1_fail_markets: [KR]` — 기준표(G1)를 실패로 적용할 시장. 지금은 국내만 실패, 미국은 경고. 미국도 실패로 하려면 `[KR, US]`.
- `verdict` — 후보 60점·관찰 45점
- `charter` — 손절 12%, 상한 20%, 현금 25%, MDD 15%, 시장별 배분(국내 30·해외 45), 종목 기본 배분
- `llm.daily_limit` — 하루 AI 사용 횟수 (AI 점검·에이전트 대화 합계, 기본 60회)
- `llm.agent_model` — 에이전트만 다른 모델을 쓸 때 (기본은 `llm.model`)

## 5. 개발·검증

```bash
pip install -r requirements.txt
python tests/test_methodology.py   # 대시보드와 같은 결과
python tests/test_v3.py            # Gate·투자원칙 가격·리밸런싱(예시 화면 숫자)·AI 점검·토스·DART
python tests/test_parity.py        # 웹앱과 서버의 규칙 점검 일치 (node 필요)
python tests/test_engine_parity.py # 웹앱 계산 엔진(engine.js)과 파이썬 엔진 일치 (node 필요)
python tests/test_server.py        # API 인증·차단·확정·CSV
python tests/test_agent.py         # AI 에이전트 도구·제안·한도 (가짜 Claude 응답)
python pipeline.py --demo          # 예시 데이터로 전체 계산
ERA_DEMO=1 APP_TOKEN=$(python -c "print('d'*32)") uvicorn server:app --port 8000   # 예시 서버
python build_web.py                # web/app.html·engine.js·invest_module.js·agent_module.js 수정 후 index.html 다시 만들기
```

## 6. 데이터 파일 (data/)

`base.json`(수집 결과) · `portfolio_state.json`(보유·목표·확정가·정성 점검, **백업 대상**) · `quotes.json` · `history/날짜.json`(판정 이력) · `dart_*.json`·`toss_token.json`(캐시) · `llm_usage.json`

---
결과는 정해 둔 규칙을 계산한 참고 지표이며 투자 권유가 아닙니다. AI 점검도 의견일 뿐이며 가격·비중을 바꾸거나 주문하지 않습니다.
