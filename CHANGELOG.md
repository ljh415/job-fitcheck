# Changelog

## v1.11.2 — 모바일에서 URL 등록 중 연결이 끊겨도 결과를 확인해 이동 (2026-12-01)

`fix/mobile-fetch-interrupted` 브랜치를 반영. 프론트엔드(`frontend/app.js`)만 바뀌어 재빌드는 필요 없고 새로고침으로 반영된다. 서버 동작은 그대로다.

- 문제: 모바일에서 URL 등록을 걸어 두고 다른 앱을 쓰다 돌아오면 브라우저가 백그라운드 동안 연결을 끊어 "fetch 실패" 토스트가 떴다(nginx 499). 서버는 분석·저장을 끝까지 하므로 실제로는 성공인데 실패로 보였고, 다시 누르면 분석 중에는 중복 검사를 통과해 같은 공고를 한 번 더 분석할 수 있었다.
- `frontend/app.js`: `submitUrl()`에서 fetch가 끊겨 `TypeError`가 나면 실패로 단정하지 않고 `recoverInterruptedUrl(url)`을 호출한다. 3초마다 `/api/analysis-in-progress`와 `/api/companies`를 조회해 같은 `source_url`로 저장된 공고가 있으면 상세 화면으로 이동하고, 진행 건수가 0인데도 없으면 실패로 안내한다(최대 약 5분). 확인 중 일시적인 네트워크 오류는 재시도한다. 서버는 저장 후에 진행 건수를 줄여서 건수 0 이후 목록에 없으면 실제 실패다.
- 검증: 구문 검사와 스텁으로 4가지 경로(이미 저장됨·진행 후 저장됨·실제 실패·일시 네트워크 오류) 확인. 실제 모바일 백그라운드 전환은 재현하지 못했다. `from-text`·`from-image`는 같은 구조지만 이번에 확인된 증상이 아니라 바꾸지 않았다.

## v1.11.1 — OpenAI 전용 프롬프트 반영(판정 보완·추출 칸·단수 상수 정리)과 실패 응답 전체 기록 (2026-11-28)

`feat/openai-6-migration` 브랜치의 후속 커밋 2개를 반영. 백엔드 코드가 바뀌어 반영하려면 재빌드가 필요하다. provider가 openai일 때만 프롬프트가 달라지고 Claude·Gemini 칸은 이전과 글자 단위로 같다.

- `prompts.py`: 판정 시스템 프롬프트의 openai 칸을 claude 칸 본문 뒤에 `[복합 자격요건 판정 보완]`·`[연차·수준 판정 보완]` 두 블록을 덧붙인 문자열로 바꿨다(시험에서 정답지 일치 111/120, Claude 101). 보고서 칸은 현재안 그대로다.
- `prompts.py`·`routers/companies.py`·`mcp_server.py`: 공고 추출 시스템 프롬프트를 provider별 dict `EXTRACT_COMPANY_SYSTEMS`(키 claude·openai·gemini·mcp)로 나눴다. claude 칸이 기존 본문이고 openai 칸에만 `[추출 보완 규칙]` 3개를 덧붙였다. REST는 `snap.provider_name` 칸, MCP는 `mcp` 칸을 쓴다.
- `prompts.py`·`services/fit_normalization.py`: 판정·보고서의 단수 상수(`EVALUATE_FIT_JUDGE_SYSTEM`·`EVALUATE_FIT_REPORT_SYSTEM`)를 없애고 dict만 남겼다. 이 상수를 가리키던 독스트링 한 줄도 고쳤다.
- `llm/incidents.py`·`llm/openai.py`: sol이 함수 호출 없이 끝난 시도마다 요청 본문과 응답 전체를 `data/llm_incidents/{시각}_{response_id}.json`에 저장한다(`dump_full`). 기존 `data/llm_incidents.jsonl` 요약 기록은 그대로다. 요청 본문에는 프로필·공고가 들어 있어 `data/` 안에만 둔다. 원인 확인 후 `dump_full()`과 `openai.py`의 호출 한 줄만 지우면 된다. `_responses_kwargs`는 실제 호출과 실패 기록이 같은 요청 인자를 쓰게 한 곳으로 모은 것이다.
- 검증: 가짜 provider로 REST(claude·openai·gemini)·MCP의 추출·본문·판정·보고서 `system`이 provider 칸과 일치하고 변경 전 문자열과 대조됨을 확인(비용 0). 실제 OpenAI로 원티드 3건을 앱의 `add_from_url`로 두 번 등록해 호출 경계의 `system` 해시가 openai 칸과 일치하고 `usage_log.jsonl`의 호출과 모델·`response_id`가 맞음을 확인(각 약 $0.24~0.26, 등록분은 삭제). 이 중 첫 번째 실행에서 sol 보고서 호출 1건이 함수 호출 없이 `incomplete(max_messages)`로 끝나 재시도로 정상 처리됐고, 원인은 미확인이다(전체 기록은 이번 `dump_full`로 다음 발생 때 남는다). prod 재빌드 후 로그인·설정·회사 목록·모델·사용량 200과 컨테이너 안 프롬프트 칸 확인.

## v1.11.0 — OpenAI gpt-6 계열 지원(Responses API)과 모델 허용 목록 (2026-11-27)

`feat/openai-6-migration` 브랜치를 반영. 백엔드와 프론트엔드가 바뀌어 반영하려면 재빌드가 필요하다. 전역 기본 provider(gemini)와 Claude 동작은 그대로다.

- `llm/openai.py`: 모델 이름이 `gpt-6`으로 시작하면 Responses API 경로로 호출한다(`extract_structured`·`complete`·`stream`·`run_agent` 모두). `store=False`로 서버에 저장하지 않고, `temperature`는 보내지 않으며, 출력 상한(`max_output_tokens`)은 최소 16,384에서 상한에 걸리면 두 배로 올린다. 함수 호출이 없거나 정상 완료가 아닌 응답은 최대 3회까지 다시 요청하고 끝내 실패하면 사용자용 오류를 낸다. 에이전트 루프는 이전 출력 항목(reasoning 포함)을 다음 요청에 그대로 다시 넣는다. gpt-5 이하 모델은 기존 chat/completions 경로 그대로다.
- `llm/incidents.py`(신규): 정상 완료가 아닌 응답을 `data/llm_incidents.jsonl`에 남긴다(응답 ID·요청 ID·상태·incomplete 사유·항목 종류·message 앞 500자·토큰 수, 요청 본문은 저장하지 않음). 기록 실패가 호출을 막지 않는다.
- `llm/openai.py`·`llm/router.py`·`routers/settings.py`: OpenAI 선택 가능 모델을 단계별 허용 목록으로 제한한다. High는 gpt-6.2-sol·gpt-6.1-sol·gpt-6-sol·gpt-6.2-astra·gpt-6-astra, Light는 gpt-6-luna·gpt-6.1-terra이고 의료 특화 모델은 뺐다. 설정 화면 목록(`GET /api/models`가 `tiers`도 반환)·`PUT /api/settings`·저장값을 검증하며, 허용 밖 저장값(예: gpt-5)은 기본값으로 대체된다.
- `config.py`: OpenAI 기본 모델을 gpt-5/gpt-5-mini에서 gpt-6.2-sol/gpt-6-luna로 바꿨다.
- `prompts.py`·`routers/companies.py`·`mcp_server.py`: 본문 생성 시스템 프롬프트를 provider별 dict `GENERATE_BODY_SYSTEMS`(키 claude·openai·gemini·mcp)로 나눴다. claude 칸은 기존 본문 그대로이고 openai 칸에만 `~` 범위를 en dash로 쓰라는 한 줄이 더해진다.
- `services/usage_tracker.py`·`frontend/app.js`: gpt-6 계열 단가(gpt-6-astra $10/$50, gpt-6.2-astra $8/$40, sol 3종 $2/$10, gpt-6.1-terra $1/$5, gpt-6-luna $0.10/$0.50)와 사용 기록의 `response_id`를 추가했다. 설정 화면 드롭다운은 High·Light 각각 허용 목록만 보여주고, 브라우저 모델 목록 캐시 키를 `model-cache-v3`로 바꿨다.
- `CLAUDE.md`·`README.md`: OpenAI 기본 모델과 허용 목록 설명을 갱신했다.

## v1.10.5 — 적합도 평가 시스템 프롬프트를 provider별로 고르도록 분기 복원 (2026-11-25)

`refactor/codebase-audit` 브랜치를 반영. 백엔드 코드(`prompts.py`·`services/company_analysis.py`·`mcp_server.py`)가 바뀌어 반영하려면 재빌드가 필요하다.
동작은 그대로다(모든 provider가 지금과 같은 프롬프트를 받는다).

- 문제: 평가 프롬프트는 provider마다 따로 다듬는 설계(`llm/` 아래 provider 클래스를 나눠 둔 이유)인데, v1.7.0의 판정·보고서 2단계 경로
  (`evaluate_fit_structured`)가 판정 프롬프트(`EVALUATE_FIT_JUDGE_SYSTEM`)와 보고서 프롬프트(`EVALUATE_FIT_REPORT_SYSTEM`) 하나를 모든 provider에 넘겨
  provider별로 프롬프트를 고르는 자리가 없었다. OpenAI·Gemini도 Claude 기준으로 다듬은 프롬프트를 그대로 받고 있었다.
- `prompts.py`에 provider별 dict `EVALUATE_FIT_JUDGE_SYSTEMS`·`EVALUATE_FIT_REPORT_SYSTEMS`를 추가했다. 키는 `claude`·`openai`·`gemini`·`mcp`이고
  `claude` 칸이 프롬프트 본문을 직접 갖는다. 나머지 칸은 기존 상수를 가리키는 임시 자리라 provider별 튜닝 때 그 칸만 바꾸면 된다.
  모든 칸이 이전 프롬프트와 글자 단위로 같고, 프롬프트 본문·기존 상수는 바꾸지 않았다.
- `evaluate_fit_structured`가 판정·보고서 호출의 `system`을 `snap.provider_name`으로 dict에서 꺼내 쓰고, MCP(`prepare_company_import`·`prepare_fit_report`)는
  `mcp` 칸을 쓴다. 등록되지 않은 키는 기본값으로 대체하지 않고 `KeyError`로 끝난다(분기가 빠져도 눈에 띄지 않게 되는 것을 막기 위해).
- `prompts.py`에 프롬프트별 사용 경로·provider 분기 여부를 구분하는 주석을 추가했고, `services/company_analysis.py` 모듈 설명을 지금 코드에 맞게 고쳤다.
- 옛 단일 호출 경로(`evaluate_fit()`, `EVALUATE_FIT_SYSTEM*`)와 `llm/*.py`는 건드리지 않았다. 판정·보고서 유저 프롬프트와 도구 스키마는 아직 provider 구분 없이 공통이다.
- 검증(유료 호출 없음): 상수·함수 AST 비교(추가는 dict 두 개뿐), 가짜 provider로 세 provider 모두 `system`이 이전 상수와 일치함을 확인, `fit_normalization`·`company_analysis` self-check,
  재빌드 후 헬스·설정·회사 목록 200과 컨테이너 안 import 확인.

## v1.10.4 — 잡플래닛 평점이 채용공고 페이지의 옛 값으로 저장되던 문제 수정 (2026-11-23)

`fix/jobplanet-posting-page` 브랜치를 반영. 백엔드 코드(`services/jobplanet.py`)만 바뀌어 반영하려면 재빌드가 필요하다.

- 문제: 룰루랩 공고를 URL로 등록하자 잡플래닛 평점이 2.2점(리뷰 71건)으로 저장됐는데 실제 잡플래닛 화면은 3.3점(40명)이었다. 구글에는 같은 회사의
  채용공고 페이지 제목("N.N 기업 만족도, N개 기업리뷰")에 리뷰가 삭제되기 전의 옛 값이 남아 있었고, Gemini 조회 프롬프트가 "같은 이름의 페이지가
  여럿이면 리뷰 수가 가장 많은 페이지"를 고르라고 해서 옛 값(71건)이 채택됐다. 회사명만 검증하고 어떤 페이지의 숫자인지는 보지 않았다.
- Gemini 답에 근거 제목과 URL을 함께 받도록 형식을 바꿨다(`회사명=…, 평점=…, 리뷰수=…, 제목=…, URL=…`). "리뷰 수가 가장 많은 페이지" 규칙은 없애고
  회사 리뷰 페이지의 값만 쓰게 했다.
- 채택 조건 추가: 근거 제목이 "기업리뷰 N건, N.N 리뷰평점" 형식이고 숫자가 답과 같으며, 근거 URL이 회사 리뷰 페이지(`/companies/{id}/reviews`)일 때만 채택한다.
  하나라도 안 맞으면 다음 경로(Naver, DuckDuckGo)로 넘어가고, 못 찾으면 평점은 미확인으로 저장된다. 답의 URL은 구글 중계 주소라서 리다이렉트 위치만 읽어
  실제 주소를 얻으며(`vertexaisearch.cloud.google.com/grounding-api-redirect/` 주소만 열고 잡플래닛 페이지는 열지 않는다), 채택한 근거 URL은 로그에 남는다.
- 저장되는 값(`JobplanetResult`의 평점·리뷰 수·출처)과 화면은 그대로다. self-check에 공고 페이지 제목 거절, 제목 없는 답, 숫자 불일치, URL 판별 시험을 추가했다.
  Gemini 실제 호출 7회(룰루랩 3회·카카오·에너닷·밀리의서재·없는 회사)로 새 형식을 모델이 지키고 채택 URL이 모두 회사 리뷰 페이지임을 확인했다.
- 고치지 못한 것: 구글에 남은 회사 리뷰 페이지 스냅샷 자체가 실제 화면보다 오래돼서 룰루랩은 3.0점(45건)이 나온다(실제 3.3점, 40명). 이미 저장된 룰루랩의
  2.2점/71건은 다시 채우기(refill) 전까지 그대로다.

## v1.10.3 — 비용·토큰 집계 정정, README 비용표 재측정 (2026-11-19)

`fix/usage-cost-accuracy`·`fix/pinned-status-chip` 브랜치를 반영. 사용량 로그와 설정 화면의 비용(`usage_tracker.py`)을 공식 가격표·실제
응답과 대조해 고쳤다. 분석 결과·화면 동작은 그대로이고 새로 쌓이는 비용 기록만 달라진다(기존 기록은 기록 당시 값 유지).

- OpenAI 출력 단가 정정: gpt-5 $5→$10, gpt-5-mini $1→$2, gpt-5.1 $5→$10, gpt-5.2 $7→$14, gpt-5.4 $10→$15,
  gpt-5.5 $20→$30 등 GPT-5 계열 10개(입력 단가는 맞았다). 공식 가격표 2026-11-19 기준이며 장문맥 할증은 반영 안 함.
- Gemini 사고 토큰: 응답의 `candidates_token_count`에는 사고 토큰이 빠져 있고 출력 단가로 과금되므로 `thoughts_token_count`를
  더해 센다(`llm/gemini.py` 4곳, `jobplanet.py`). `gemini-3.5-flash`로 실제 호출해 응답 2토큰·사고 254토큰을 확인.
- `gemini-3.5-flash`는 deprecated라 요청이 `gemini-3.6-flash`로 처리된다(응답 `model_version`으로 확인) — 3.6 단가
  입력 $0.75 / 출력 $3.75로 계산(2026-12-31까지의 가격, 2027-01-01부터 $1.50 / $7.50이라 그때 단가표를 다시 고쳐야 함).
- Claude 캐시 토큰: `input_tokens`에는 캐시 쓰기·읽기 토큰이 빠져 있어 Q&A(`cache_control`)의 비용이 적게 집계됐다. 쓰기(입력의
  1.25배)·읽기(0.1배, Sonnet 5.5는 0.05배)를 따로 받아 비용에 넣고 사용량 로그에 `cache_write_tokens`·`cache_read_tokens`로 남긴다.
  Haiku 5.5의 프롬프트 10만 토큰 초과 단가는 여전히 반영하지 않는다.
- README 사용 비용 추정치를 현재 코드·기본 모델로 URL 등록 기준 공고 3건씩 다시 측정해 갱신(건당 비용과 소요 시간): Claude $0.207·48~116초,
  OpenAI $0.236·266~298초, Gemini $0.062·약 66초, 프로필 생성 Claude $0.383·약 150초. `GETTING_STARTED.md`의 "공고 1건 대략 $0.1 내외"를 "$0.15~0.25"로 수정.
- 대시보드(`frontend/`): 핀 고정된 회사의 상태를 서류통과 등 핀이 바뀌지 않는 상태로 바꿔도 상단 즐겨찾기 카드의 상태 태그가 옛 값으로 남던 문제를
  고쳤다(상태 변경 즉시 화면을 다시 그림). 즐겨찾기 카드의 상태 태그를 표와 같은 상태 select로 바꿔 카드에서 바로 상태를 바꿀 수 있고(`statusSelectHtml`로 표와 코드 공유),
  결론 칸 너비를 3글자로 고정해 "조건부추천"이 2줄로 나오게 했으며, 상태 select를 폭 통일·직접 그린 화살표로 정리했다.
- 측정 중 발견했으나 이번에 고치지 않은 것: Gemini 판정 호출이 출력 한도(8192토큰)를 사고 토큰으로 다 쓰면 응답 내용이 비어
  `TypeError`로 끝남, OpenAI gpt-5가 공고 1건에 266~298초로 서버 300초 제한에 근접, Claude 판정에서 항목이 누락되면 평가를 한 번 더 호출해 비용이 두 배가 됨.

## v1.10.2 — 죽은 코드·경위 주석 정리 (2026-11-19)

`chore/dead-code-cleanup` 한 브랜치를 반영. 동작을 바꾸지 않는 정리라 기능·화면 변화는 없다.
백엔드 코드가 바뀌어 반영하려면 재빌드가 필요하다(프론트는 새로고침).

- 호출처가 없는 코드 삭제: 옛 프로필 추출 프롬프트(`prompts.py`), `JobplanetResult.to_dict`,
  `light_provider`, `make_slug_for_update`, `_unique_slug`의 `exclude`, `EVAL_COLUMNS`, 프론트
  `filterTable`·`sortTable`·빈 `initAdd`, RAG의 `full_report`·`format_report`·`search_fts5`·
  `ranked_postings_by_score`와 `rag/postgres/hybrid.py` 파일 전체.
- 읽지 않는 값 삭제: `raw_snippet`, `except ... as e`의 안 쓰는 바인딩, `append_usage` 반환값,
  `get_provider`의 기본 폴백, `build_message`의 기본 인자, RAG 후보의 `posting_id`, 매칭되지 않는
  CSS 규칙·HTML ID.
- provider 재시도 루프(`anthropic`·`openai`·`gemini`) 뒤의 도달 불가 `raise`/`return ""`와
  Gemini의 `for ... else`·`last_exc` 삭제. 가짜 클라이언트 53개 시나리오로 삭제 전후 동작이 같음을
  확인했다.
- 주석·독스트링에서 날짜·리뷰 차수·"예전엔 ~했다" 경위 표기와 `docs/` 경로 참조를 제거하고, 현재
  동작과 어긋난 설명(RAG README, 평가 독스트링 등)을 바로잡음. `CLAUDE.md`에 주석 규칙 추가.
- 알려진 후속 과제(이번에 안 건드림): MCP `create_company`가 프로필이 있으면 거부되는 문제, 웹과
  서버의 상태 로그 삽입 위치 차이로 주간 요약이 최신 날짜를 잘못 잡을 수 있는 문제.

## v1.10.1 — 로그에 텔레그램 봇 토큰이 찍히던 문제 수정 (긴급 패치, 2026-11-16)

- `httpx`가 요청마다 전체 URL을 INFO 로그에 남겨 알림 전송 때마다 텔레그램 봇 토큰(URL 경로)이 로그에
  찍혔다. 슬랙·디스코드 웹훅 주소도 같은 방식으로 찍힐 수 있었다. `httpx`·`httpcore` 로그는 경고 이상만
  남기도록 변경(`main.py`).
- 텔레그램 전송 실패 로그는 `httpx` 오류 문장에 요청 URL(봇 토큰 포함)이 들어 있어서 토큰을 `***`로 바꿔
  남긴다(`notify/telegram.py`). 가짜 전송으로 수정 전 노출·수정 후 비노출을 확인.
- 이미 로그에 찍힌 토큰은 그대로 남아 있을 수 있다 — 로그를 공유했거나 의심되면 봇 토큰을 재발급할 것.

## v1.10.0 — 스크래퍼·회사 정보 정비, 정보 없음 처리·연차 판정 개선, 재분석 개선 (2026-11-16)

v1.9.0 이후 `feat/eval-followup` 한 브랜치를 반영. 평가 입력(공고 원문·회사 정보)과 평가 방식이
함께 바뀌므로 반영 후 기존 공고는 재평가해야 새 방식의 결과가 나온다. 서버를 다시 띄우면 새 표·칸이
기존 `data/app.db`에 자동으로 추가된다(Codex 리뷰에서 합성 DB로 기존 행 보존 확인, 실제 DB는 열어보지 않음).

**스크래퍼·회사 정보** (`scraper.py`, `app_db.py`, `company_analysis.py`, `routers/companies.py`)
- 원티드·리멤버 기업 페이지에서 임직원 수·매출·상장·투자 단계 등을 받아 회사 정보 표
  `company_info`에 저장(기업 페이지 원본 + 평가용 컬럼 + 회사 이름·별칭). 단축 주소 `wntd.co`와
  리멤버 기업 페이지 수집, 상장 판단 변경, 리멤버 임직원 수 오류 수정, 수집 실패 사유 로그.
- 기업 페이지 값이 있으면 AI가 뽑은 값을 덮어쓰고 AI가 뽑은 이름은 별칭으로 남긴다. 화면·알림·응답의
  회사 이름 표시를 `company_name`으로 통일. 추출 스키마·본문 템플릿·CSV에서 50명 이상 여부·웹사이트·업종 제거.
- 공고 원문 버전 표 `posting_raw_versions`를 추가하고 평가 이력에 평가에 쓴 원문 버전을 기록.
  공고를 삭제하면 그 원문 버전과 다른 공고가 쓰지 않는 회사 정보 행도 정리.

**재분석(refill)** (`routers/companies.py`, `app.js`, `index.html`)
- URL로 등록한 공고는 사이트에서 공고 글과 회사 정보를 다시 받아 재분석한다. 원티드 동기화 버튼과
  기능은 재분석에 합쳐 제거.
- 사이트가 404·410을 주는(내려간) 공고는 재분석 없이 410과 "저장된 원문과 분석은 그대로입니다"
  안내로 응답. 그 밖의 받기 실패는 전과 같이 502·504·422. 이전에 회사 정보가 있던 공고인데 기업 페이지만
  못 받으면 재분석하지 않고 중단(502), 이력 DB를 못 읽으면 503으로 중단하고 기존 값 보존.

**잡플래닛 조회** (`jobplanet.py`)
- 구글 검색 연결(Gemini)을 먼저 쓰고 실패하면 네이버·DuckDuckGo 순서로 조회, 실패 사유를 로그에 남김.
- `company_name`으로 못 찾으면 `display_name`·별칭 등 같은 회사로 아는 다른 이름으로 차례로 다시 조회하고,
  구글 답의 회사명이 아는 이름과 같아도 채택. dev 공고 69건(쌍 60개)에서 `company_name`만으로 못 찾은
  14쌍 중 5쌍이 이 방식으로 나옴.

**적합도 평가** (`fit_normalization.py`, `prompts.py`, `company_analysis.py`, `settings` 화면)
- 정보가 없는 항목은 "조건부·미달"이 아니라 "미확인"으로 표시. 사용자 지정 기준은 한 줄에 조건 하나로
  적게 하고 줄마다 따로 판정해 점수에 반영(점수 산정 호출이 별도 단계로 반영). 점수 지침에서 잡플래닛·연봉 항목 제거.
- 경력 연차는 판정 표 한 곳에서만 판정(경력 요건에 연 단위가 있는데 필수 요건 행이 없으면 행을 추가).
  비기술 요인에서 경력 연수 항목 제거.
- 시험했으나 개선이 없어 바꾸지 않은 것: 나열·"또는"·"및" 요건 해석, 근거가 없을 때 `unmet`·`unclear` 경계
  (현재 판정 문구 유지).
- 알려진 한계: 같은 입력에서도 점수가 실행마다 흔들림, 사용자 지정 기준에 대한 점수 반응이 공고마다
  일정하지 않음, 일부 점수 보고서의 "소폭 반영" 문구 원인 미확인.

**기타**: Codex 리뷰(v1.9.0 기준 `feat/eval-followup`) 지적 1건(URL 재분석이 이력 DB 장애에 500으로 중단) 수정.

## v1.9.0 — 공고 추출·Sonnet 5.5 전환·프로필 생성·적합도 평가 개선 (2026-11-01)

v1.8.0 이후 네 브랜치(공고 추출 개선, Sonnet 5.5 전환, 프로필 생성 개선, 적합도 평가
개선)를 한 번에 반영. 평가 흐름과 점수 산정 방식이 바뀌므로 반영 후 기존 공고는 재평가해야
새 방식의 결과가 나온다.

**공고 추출** (`prompts.py`, `company_analysis.py`, `scraper.py`)
- 구조화 추출을 High 모델로 전환하고, 항목 요약과 주요 업무 상위/하위 묶음 구조를 적용.
- 원티드 경력 연차 보존, 리멤버 경력 무관 표기, 원티드 회사 페이지 URL을 공고 원문으로
  오인하던 문제 수정. 5.5에서 쪼개지던 "하나 이상" 요건 묶음을 한 항목으로 유지.

**Sonnet 5.5 전환** (`llm/anthropic.py`, `llm/router.py`, `usage_tracker.py`, `settings.py`)
- Claude 기본 High=Sonnet 5.5, Light=Haiku 5.5. 구조화 호출은 JSON outputs 경로.
- Claude 허용 모델 목록(sonnet-5, sonnet-5-5, haiku-4-5, haiku-5-5)을 도입하고 단가표와
  설정 화면 선택을 그 목록으로 제한. temperature 전송 삭제. 5.5 thinking에 대비해 출력
  한도 기본값을 8192로 상향.
- 본문 생성·적합도 평가 입력의 원문 4000자 제한 해제(입력이 늘어 비용·점수가 달라질 수 있음).

**프로필 생성** (`routers/profile.py`, `prompts.py`, `models.py`, `app.js`)
- 생성 방식을 "사실 목록 추출 → 원문 대조로 본문·요약표 작성"의 AI 2회로 변경. 원문 보존,
  회사/개인/이전 경력 구분, 희망 조건 추정 금지.
- 총 경력을 "2년 3개월" 같은 문자열로도 받고 설정 화면 미리보기에 그대로 표시. 요약표는
  이름·희망 근무지·희망 고용형태만 채운다(빈 칸은 평가·Q&A에 넘기지 않음). 안내문도 이에 맞춤.
- 기존 프로필은 자동으로 바뀌지 않는다. 새 방식은 프로필을 다시 업로드해야 적용된다.

**적합도 평가** (`fit_normalization.py`, `prompts.py`, `company_analysis.py`)
- 점수 산정을 평가 호출에서 점수 산정 호출로 이동: 평가 호출은 요건별 충족/확인 필요/미충족만
  판정하고, 점수 산정 호출이 판정 표와 비기술 요인을 보고 점수와 보고서 글을 쓴다.
  코드는 판정 표 정리와 점수→라벨 변환만 결정론적으로 처리.
- 요건 심각도(상·중·하) 제거. 판정 규칙 개선(소프트 스킬, 프로젝트 근거, 경력/학위,
  쉼표 나열은 항목별 판단). 점수 지침을 판정별로 명확화(우대·주요업무 확인 필요는 감점
  없음, 필수 확인 필요는 소폭, 필수 미충족은 명백한 감점)하고 보고서 서술 문구 정리.
- 전체 경로 6공고 비교에서 정책 위반 서술 확정/의심이 6/4(기준선) → 0/2로 줄고, 5곳에서
  가장 낫다는 평가. 같은 입력에서도 판정은 실행마다 일부 달라진다.
- 알려진 한계: 인포유 필수 "DB 설계 및 연동"에서 "및은 전부 충족" 규칙 미준수, 강조(빨강)
  불일치, 점수 산정 입력에 잡플래닛 점수가 직접 들어가지 않고 평가 호출이 쓴 상태·설명에
  의존(실측 12회 어긋남 0).

**기타**: 등록 실패 시 진행 중 표시 영역에도 실패 상태 표시(`app.js`). MCP는 점수·라벨을
반환하지 않도록 맞춤(`mcp_server.py`, 점수 반영은 후속). README·CLAUDE.md 평가·모델 설명 정정.

## v1.8.0 — MCP 구조화 저장 계약 적용 + 워크플로 캐싱 (2026-09-04)

REST(웹)이 v1.7.0에서 도입한 "판정 확정 → 정규화 → 그 결과로 보고서 작성" 2단계
구조를 MCP에도 동일하게 적용. `prepare_company_import()`의 평가 스키마를 구버전
단일 스키마에서 1단계 판정 전용(`evaluate_fit_judge`)으로 교체하고, 신규 도구
`prepare_fit_report()`가 클라이언트가 채운 판정을 REST와 동일한
`fit_normalization` 파이프라인으로 재검증·정규화한 뒤 2단계 보고서 프롬프트를
반환한다. `create_company()`는 `base_body`/`report_prose`를 분리 수신하고 저장
직전 방어적 재정규화를 한 번 더 실행하며, 항목 누락·중복(`evaluation_incomplete`)
시 저장을 거부한다.

실사용 중 "공고 1건 등록에 5시간 사용량 16%를 먹는다"는 보고를 받아 조사한 결과,
`raw_text`/`company_data`/`judge_result`를 여러 도구 호출에 걸쳐 클라이언트가
매번 통째로 재전송해야 하는 구조적 중복(8,284자)을 발견 — 서버 메모리
`workflow_id` 캐시(`backend/services/mcp_workflow_cache.py` 신규, TTL·lock·저장
성공 후에만 정리)를 도입해 `create_company`가 평가 경로에서 해당 인자를 아예 안
받고 캐시만 신뢰하도록 개편. Codex 코드 리뷰 4라운드(중간 4·낮음 4 전부 수정)와
self-check 12개 시나리오로 검증. 부수적으로 `rag/reindex_service.py`의 기존 공통
버그(`trigger_background()` 동기 예외 시 재색인 상태 영구 점유, MCP와 무관하게
웹 CRUD 재색인에도 영향)도 함께 수정.

재전송 제거로 인한 실사용량 절감폭은 실측 3회(버즈빌 기준 16%, 세이지 9%, 버즈빌
재시도 21%)를 시도했으나 매번 다른 교란변수(Sonnet 생각 수준 혼재, "5시간
사용량 %"가 그 세션이 아닌 계정 전체 누적치라 동시 작업에 오염, 재스크래핑 시
raw_text 길이 자체가 달라짐)로 신뢰 가능한 숫자를 얻지 못함. dev API 로그를
직접 대조한 결과, 캐싱이 없애는 몫(추정 3,000~4,500토큰)이 전체 흐름 비용(추출→
본문생성→판정→보고서 4단계를 접속한 클라이언트 세션이 직접 생성하는 비용,
수만 토큰)의 5~9%에 불과해 이 방법으로는 애초에 분리 측정이 어렵다는 결론 —
재전송 제거 자체는 코드 레벨(리뷰+self-check)로 검증됐으므로 이를 근거로 채택.
MCP가 서버에서 LLM을 호출하지 않고 4단계 생성을 전부 클라이언트 세션에 위임하는
구조 자체가 비용의 대부분을 차지한다는 것도 이번 조사로 확인 — 왕복 단계
축소·프롬프트 템플릿 축약 등 추가 절감은 다음 라운드 과제로 남김.

## v1.7.2 — 직무 적합도 분석 표 레이아웃 고정 (긴급 패치, 2026-09-03)

`app.js`가 h3 제목에 "충족 현황"이 포함된 표(자격요건·우대사항)에만 고정 열너비
(`fit-check-table`)를 적용해, 같은 `render_requirement_table()`로 만들어지는
"직무 적합도 분석" 표(제목에 "충족 현황"이 없음)만 자동 너비로 렌더링되던 문제
수정 — 조건에 "직무 적합도 분석"도 포함해 세 표 모두 동일 레이아웃을 쓰도록 통일.

후속 수정: 고정 레이아웃 적용 직후 실사용 중 2번째 칸("관련 경험 여부", 7자)이
기존 "충족 여부"(4자) 기준으로 고정해둔 90px 폭을 넘어 오른쪽 칸을 침범하는
현상 발견 — 항목 칸(1번째)은 그대로 두고 2번째 칸만 오른쪽으로 넓혀(데스크톱
90px→130px, 모바일 22.2%→30%, 근거 칸은 그만큼 축소) 해결. 데스크톱·모바일
너비 모두 Playwright 실제 화면으로 검증.

## v1.7.1 — 마크다운 단일 물결표(~) 취소선 오인 수정 (긴급 패치, 2026-09-03)

프론트엔드 마크다운 렌더러(`marked.js`)가 GFM 표준(`~~이중~~`)과 달리 단일 `~`
쌍도 취소선으로 해석해, "2~3개...5~10점"처럼 문장에 `~`가 두 번 나오면 그 사이
전체가 취소선으로 렌더링되고 `~` 문자 자체가 사라지는 버그가 QnA 답변 등에서
재현됨. 기존에 표 셀 텍스트(`fit_normalization._escape_cell()`)에만 있던 이스케이프를
프론트엔드의 마크다운 렌더링 단일 진입점(`parseMarkdown()`)으로 옮겨, 본문을
생성하는 모든 경로(QnA·리포트 산문·프로필 본문 등)에 한 번에 적용되도록 수정.
이미 이스케이프된 텍스트는 이중 이스케이프하지 않도록 방어. 실제 marked.js
라이브러리로 수정 전/후 렌더링 결과를 직접 비교해 검증.

## v1.7.0 — 적합도 평가 구조 개편 (2026-09-02)

기존 `evaluate_fit()`은 LLM 한 번 호출로 판정·표·gaps·종합의견을 전부 산문으로
생성해, 표에는 미충족인데 종합의견에는 충족처럼 쓰는 등 내부 모순이 반복적으로
발생했다. 1단계(판정 전용, ID 기반 정규화 배열 `item_judgments`+`decision_factors`
생성)와 2단계(보고서 산문 전용, 판정 결과를 바꾸지 못하게 역할 경계 고정)로
분리하고, 자격요건·우대사항·직무 표는 LLM이 아니라 코드가 정규화 배열에서
결정적으로 렌더링하도록 재설계(`evaluate_fit_structured()`,
`backend/services/fit_normalization.py` 신규). `_process_company`/`refit_company`
모두 이 함수로 교체.

- **완결성 보장**: LLM 응답이 스키마를 어기거나(타입 불일치, 필드 누락, 항목
  누락·중복) 아예 배열이 아닌 값을 반환해도 예외로 죽지 않고 안전한
  fallback(`code_fallback`, `evaluation_incomplete=true`)으로 처리.
- **결정론 보장**: 잡플래닛 평점(2.5/3.0 임계값)·근무지 조건부/미달 같은 고정
  매핑 가능한 판정은 LLM 값을 신뢰하지 않고 코드가 재확정(`enforce_deterministic_levels()`).
  점수→라벨 매핑도 항상 코드 계산.
- **저장·이력·QnA 계약**: 신규 판정 필드를 `CompanyFrontmatter`에 저장하되 refit
  재평가 입력과 QnA 컨텍스트에서는 제외(자기참조 편향 방지). 구
  `salary_check`/`stability_check`/`location_check` 필드는 새 `decision_factors`에서
  파생해 하위 호환 유지(CSV 내보내기·MCP 계약).
- **검증**: Claude/OpenAI/Gemini 3개 provider 고정 입력 실 API 검증, 실제 4개
  사례(스펙터·코딧·메딜리티·엑셈) 회귀 검증(도중 프롬프트-스키마 모순으로 일부
  항목이 통째로 fallback되던 실버그 발견·수정), Codex 코드 리뷰 8라운드(타입
  경계·불변조건·MCP 응답 크기 등 다수 실버그 발견·수정), 실제 prod/dev에 같은
  공고를 등록해 Claude·Codex 양쪽에 LLM Judge로 블라인드 비교 평가 — 이 개편이
  보장하는 건 "의미 판정의 정확도"가 아니라 "평가 계약의 재현성·감사
  가능성·내부 일관성"이라는 결론.
- **부수 UX 개선**: 직무 적합도 표 컬럼명을 자격요건 표와 분리("주요 업무 |
  관련 경험 여부"), 근거 문구 길이 프롬프트 지시 강화, 표 셀의 "~" 문자가
  마크다운 취소선으로 오해석되던 문제 수정, 비기술 요인(경력연수·근무지·
  기업안정성·잡플래닛·연봉·사용자지정기준) 6개를 코드가 고정된 한 줄로 항상
  노출(LLM 산문이 gap 위주라 문제없는 판정은 누락되던 문제 해결, 추가 토큰
  비용 없음).

`fit-eval-structural-redesign` 브랜치, `main`에 merge 완료(`4cdb528`). MCP는
계획대로 이번 범위 밖(REST 검증 완료 후 별도 착수 예정).

## v1.6.5 — Claude Sonnet 5 지원 + adaptive thinking 응답 처리 버그 수정 (긴급 패치, 2026-09-02)

- **Claude Sonnet 5 지원**: 기본 Claude High 모델을 `claude-sonnet-5`로 승격. Sonnet 5는
  adaptive thinking이 기본 활성화돼 `temperature` 등 비-기본 sampling 파라미터를 주면
  400 Bad Request를 반환한다(Opus 4.7+부터 있던 제약이 Sonnet까지 내려옴) — 실제로 prod에서
  사용자가 이 모델로 전환했다가 재현·확인. `_NO_TEMPERATURE_MODELS`를 추가해 해당 모델은
  `temperature`를 아예 안 보내도록 수정.
- **adaptive thinking 응답 처리 버그 수정 (심각)**: 위 작업 중 발견 — adaptive thinking이
  켜진 모델의 응답엔 실제 답변 앞에 `type="thinking"` 블록이 먼저 오는데, 이것도
  `hasattr(block, "text")`가 참이면서 값은 `None`이다. `complete()`는 이 블록을 만나는 즉시
  `None`을 반환했고(실제 답변에 도달 못 함), `run_agent()`(QnA/RAG 채팅에 사용)는
  `"".join()`에서 `TypeError`로 죽었다. 두 곳 다 `block.type == "text"`로 명확히 골라내도록
  수정. LLM Judge 스크립트를 직접 작성해 실행하던 중 재현으로 발견, 실제 API 응답으로
  수정 확인 후 반영.

## v1.6.4 — 소프트스킬 결격사유형 오분류 수정 + 복합 자격요건 판정 규칙 추가 (2026-08-31)

`EVALUATE_FIT_SYSTEM`(REST/MCP 공유) 2단계 후속 검증에서 발견된 버그 두 건.

- **소프트스킬 결격사유형 오분류 수정**: 실제 MCP 프로토콜로 2단계 검증하던 중, "협업
  능력"·"커뮤니케이션" 같은 소프트 스킬이 "결격사유형 자격 조항"(해외 출장 가능 여부처럼
  직무 역량과 무관한 형식적 조항)으로 잘못 분류돼 이력서에 근거가 없어도 자동으로 충족
  처리되는 버그 발견. `[자격요건 유형 구분]`에 "협업·커뮤니케이션·문제해결·리더십 등
  소프트 스킬은 절대 결격사유형에 해당하지 않는다"는 명시적 배제 규칙 추가. REST 재검증에서
  회귀 확인, 다만 반복 검증 중 이 배제 규칙도 약 1/3 확률로 지켜지지 않는 잔여 결함 확인 —
  프롬프트 문구를 더 추가하는 대신 판정 단계를 코드로 검증하는 구조적 개선을 논의 중.
- **복합 자격요건 판정 규칙 추가**: 위 수정을 입력 고정 방식으로 재검증하던 중, "RDB/
  MongoDB/Elasticsearch"처럼 여러 기술이 묶인 자격요건에서 자격요건 표(부분 충족)·gaps
  (일부만 갭으로 기록)·종합 의견(전부 충족으로 서술)이 서로 모순되는 내부 불일치 버그
  발견. `[복합 자격요건 판정]` 규칙 추가 — "또는"/"및"은 OR/AND로 명확히 해석하고, "/"·","
  처럼 연결 관계가 불명확한 표현은 전체 충족 처리하지 않고 🔲 불명확으로 통일 표시, 표·
  gaps·종합 의견 간 판정 일치를 요구. REST 3회·MCP 자유형 3회 총 6회 검증에서 목표 버그
  재현 안 됨 확인.

`fix/soft-skill-eligibility-misclassification` 브랜치에서 두 수정 모두 진행, Codex 설계
의견 2라운드 거쳐 `main`에 merge 완료. 상세 기록: `docs/fit-eval-consistency/PLAN.md`·
`HISTORY.md`(dev worktree, 로컬 전용)

## v1.6.3 — MCP 대화맥락 격리 지시 + 적합도 평가 프롬프트 일관성 개선 (2026-08-28)

MCP-vs-웹 적합도 점수 불일치 조사의 후속 작업 두 건.

- **MCP 대화맥락 격리 지시**: MCP 호출은 REST와 달리 이미 진행 중인 대화 안에서 일어나
  다른 맥락이 분석에 섞일 여지가 있다는 문제(v1.6.0 배포 직후 발견, `docs/planning/
  mcp_analysis_consistency.md`)에 대한 완화책. `mcp_server.py`에 `_MCP_ISOLATION_NOTICE`
  추가 — `prepare_company_import`가 반환하는 세 프롬프트(구조화 추출/본문 생성/적합도
  평가)에 "이 요청은 대화의 다른 맥락과 무관한 독립 작업"이라는 명시적 지시 삽입. REST와
  공유하는 `prompts.py`는 안 건드림(REST엔 해당 없는 지시라 원본을 불필요하게 늘릴 이유
  없음). Codex 리뷰에서 낮음 2건(격리 지시가 구조화 회사 정보를 배제하던 문제, `MCP_GUIDE.md`의
  낡은 dev 전용 안내) 발견·수정.
- **적합도 평가 프롬프트(`EVALUATE_FIT_SYSTEM`) 일관성 개선**: 위 완화책 검증 중, 원인이
  대화 맥락 오염이 아니라 **프롬프트 자체가 같은 입력을 반복 평가해도 판단이 일관되지
  않는 것**으로 드러남(REST/MCP 공유, 이번 커밋으로 양쪽 다 개선). Claude/기본용 프롬프트에
  갭 판정 원칙·심각도 기준(직무 핵심 업무 연관 갭 판정 포함)·자격요건 유형 구분(역량 요건
  vs 결격사유형 형식 조항) 규칙을 추가. 5개 버전(A~E)에 걸쳐 REST 실호출 + LLM judge 내용
  검증 + Codex 의견 2회로 반복 개선. 상세 기록: `docs/fit-eval-consistency/PLAN.md`·
  `HISTORY.md`(로컬 전용).

## v1.6.2 — MCP `create_company` 프로필 버전 이력 버그 2건 수정 (2026-08-27)

CLI로 MCP를 실사용하며 QA하던 중 발견. `create_company`가 저장 시 `fit_history`에
`profile_version_id`를 항상 `None`으로 기록해 "이전 버전 불명"으로 표시되던 문제와,
그 수정 과정에서 Codex 리뷰로 드러난 후속 타이밍 버그를 함께 수정.

- **`profile_version_id` 항상 None으로 기록**: REST 경로(`_process_company`/
  `refit_company`)는 저장 직전 프로필 스냅샷 id를 조회해 이력에 남기는데, MCP
  `create_company`만 조회 없이 `None`을 하드코딩하고 있었음(REST엔 있는 동작을 MCP가
  재사용 안 하는 반복 패턴). `routers/companies.py`의 `_resolve_profile_version_id_for_eval()`을
  공개 전환해 재사용하도록 수정.
- **프로필 버전 조회 시점이 저장 직전이라 타이밍 레이스 발생**: 위 수정을 Codex 리뷰한
  결과, `create_company`가 저장 "시점"에 조회하면 `prepare_company_import`가 프로필을
  클라이언트에 넘긴 뒤 평가하는 동안 프로필이 갱신됐을 때 실제 평가에 안 쓰인 새 버전과
  잘못 연결됨(재현 확인). 조회 시점을 `prepare_company_import`(프로필을 읽는 시점)로
  옮기고 `create_company`가 그 값을 그대로 전달받도록 변경.

dev 컨테이너 재빌드 후 실제 `create_company` 흐름을 직접 호출해 두 버그 모두 end-to-end
재현·검증(프로필 갱신 레이스는 의도적으로 재현해 고정된 값이 유지되는지 확인). Claude
서브에이전트의 추가 리뷰에서 나온 "클라이언트가 존재하지 않는 id를 보낼 수 있다"는
지적은, 프론트가 이미 그런 경우를 "삭제됨"으로 처리하는 기존 설계(REST도 동일 리스크를
이미 갖고 있음)라 false positive로 판단하고 반영하지 않음.

## v1.6.1 — MCP `list_companies` prod 장애 수정 (2026-08-26)

v1.6.0 배포 직후 발견된 별도 버그 수정. `feat/mcp-server`와는 구분되는 후속 픽스 —
**동일 버전에 슬쩍 합치지 않고 별도 버전으로 태깅한다.**

- **prod 최초 배포 직후 발견된 규모 버그**: `list_companies`가 실제 운영 데이터(116개
  회사)에서 MCP 클라이언트 라이브러리(`httpx-sse`)의 1MB SSE 이벤트 하드 리밋을 초과해
  실패 — dev 테스트 데이터(69개)로는 안 걸렸던 규모 문제. 서버는 정상 응답을 완전히
  전송했음을 raw HTTP로 직접 확인했고, 원인은 클라이언트 라이브러리의
  `DEFAULT_MAX_EVENT_SIZE_BYTES=1MB` 하드코딩(공식 SDK 소스로 설정 불가 확인 — 어떤
  클라이언트를 쓰든 동일하게 걸림). 즉시 prod를 `git revert`로 원복하고,
  `fix/mcp-tool-call-failure` 브랜치에서 목록 응답의 문장 단위 상세 필드(강점/갭/주요업무
  등, 전체 데이터의 70% 차지)를 제외해 해결(상세 조회는 `get_company`로 그대로 가능,
  1MB 제한과 무관하게 원래도 과도했던 응답 설계였음). 별도 Codex 리뷰 후 재배포. 상세 기록:
  `docs/planning/mcp_sse_size_limit.md`(로컬 전용)

## v1.6.0 — MCP 서버 추가 (Codex/Claude가 도구로 사용 가능) (2026-08-26)

Codex·Claude 같은 외부 AI 클라이언트가 채팅 안에서 직접 회사·프로필·RAG 기능을 도구로 쓸 수
있게 하는 MCP(Model Context Protocol) 서버를 추가했다. `/api/mcp`에 상시 마운트(RAG처럼
opt-in 토글 없음), 인증은 기존 JWT Bearer 재사용. 도구 11개(회사 조회/비교/타임라인 4,
상태변경/회사추가 3, 프로필 조회 1, RAG 3). 회사 추가는 `prepare_company_import`(원문+분석
프롬프트 준비, LLM 미호출) → 클라이언트가 직접 3단계 분석 → `create_company`(저장) 2단계
구조라 Job FitCheck 자체 API 비용이 들지 않는다. 사용자 가이드는 `MCP_GUIDE.md`.

`feat/mcp-server` 브랜치에서 4단계로 구현 후 Codex 리뷰 2라운드(중간 1건+낮음 4건, 이후
중간 1건+낮음 2건)와 자체 리뷰(2건)로 총 7건의 버그를 발견해 수정했다(전부 이 브랜치가
main에 처음 merge되기 전에 발견·수정 완료).

- **`update_company`가 유효하지 않은 status를 저장해 회사를 읽을 수 없게 만듦** — `status`
  파라미터를 `Literal` enum으로 제한하고 저장 직전 모델 재검증 추가
- **`create_company`가 `company_data.source_url`로 중복 검사를 우회당함**,
  **입력 필드·필수값을 강제하지 않음**(스키마 기반 화이트리스트로 해결),
  **최초 적합도 이력을 안 남김**(재평가 시 원래 점수 영구 유실 — 기존 스냅샷 함수 재사용으로
  해결), **분석완료 알림을 발송하지 않음**(자체 발견) — 전부 기존 REST 파이프라인
  (`add_from_url`, `_process_company`)이 이미 처리하던 것을 새 MCP 경로가 누락했던 사례
- **`update_company`가 RAG와 무관한 필드 변경에도 불필요한 전체 재색인을 트리거**,
  **화이트리스트가 값 범위(0~100점 등)를 검증 안 함**(모델 자체에 제약 추가 — 웹 경로도
  같이 보호됨), **MCP 입력이 기존 REST의 길이·양수 제한을 재사용 안 해 비용 발생 후 실패**
- **도구 함수 안에서 발생한 에러 메시지가 MCP 클라이언트에 전혀 전달되지 않음**(자체 발견,
  가장 중요) — SDK가 `ToolError`가 아닌 예외는 전부 "Error executing tool `<name>`"으로
  뭉개는 설계. `ToolError`로 전환해 해결

## v1.5.5 — 코드 구조 리팩토링 4건 + 재평가 근무지 갭 보정 누락 버그 수정 (2026-08-25)

`docs/planning/code_refactoring_plan.md`(Codex 제안, Claude 교차 검토)를 바탕으로 책임
경계·중복 정리. 기능 변경 없는 순수 구조 이동이 대부분이나, 설계 검증 과정에서 실제
버그 1건을 발견해 함께 수정했다. `refactor/code-refactoring` 브랜치에서 4개 단계를
순서대로 커밋 후 `main`에 merge(주간요약·상태로그 분리는 착수 전 재판단 — 실익 대비
비용이 커서 스킵, Codex도 동의).

- **재평가(refit) 시 Gemini의 근무지 조건부/미달 갭 자동 보정 누락** — 최초 평가
  (`_process_company`)의 Gemini 분기에는 `location_check`가 "조건부"·"미달"인데 `gaps`에
  근무지 관련 항목이 없으면 자동으로 추가하는 보정이 있었는데, 거의 동일한 재평가 함수
  (`refit_company`)에는 이 로직이 없었음. `git log -S`로 확인한 결과 브릿지를 처음 추가한
  커밋(`dd7128c`, 2026-07-09) 시점에 `refit_company()`가 이미 존재했는데 그쪽은 고치지
  않은 채 남아있던 누락 — 두 함수가 중복 구현돼 있어 한쪽만 고쳐지고 다른 쪽은 놓친
  전형적 사례. 적합도 평가 로직을 `services/company_analysis.py::evaluate_fit()`으로
  통합하면서 재평가에도 동일하게 적용되도록 수정.
- **RAG 재색인 실행 상태·잠금·트리거**(`backend/rag/reindex_service.py`)와 **회사 적합도
  평가**(`backend/services/company_analysis.py`)를 각각 라우터에서 분리 — `companies.py`/
  `profile.py`가 `routers.rag`를 직접 import하던 라우터 간 역방향 의존 제거.
- **`services/app_db.py`의 자체검증 코드**(약 360줄)를 `backend/scripts/check_app_db.py`로
  분리, 운영 코드만 남김. 이동 중 해당 self-check의 read-only DB 시나리오가 Docker
  컨테이너(root 실행)에서는 애초에 검증 불가능했음을 발견(root는 파일 권한 비트를 무시)
  — 디렉토리 경로를 DB 경로로 지정해 `sqlite3.connect()` 자체가 실패하도록 바꿔 root
  여부와 무관하게 동작하도록 수정.
- **`frontend/app.js`(2,675줄)를 화면 단위로 분리** — 타임라인(`timeline.js`), RAG
  설정·재색인·채팅(`rag.js`). ES Module 전환 없이 기존 전역 스크립트 구조 유지.
  Playwright로 데스크톱·모바일 두 viewport 각 14개 시나리오 검증.

## v1.5.4 — RAG 에이전트 근거 프로젝트 섞임 버그 수정 (2026-08-22)

RAG 에이전트가 "이 프로젝트(Job FitCheck) 경쟁력이 있냐" 같이 특정 프로젝트로 범위를 좁힌
질문에 답하면서, 후보자 전체 이력에서 근거를 찾는 도구(`assess_all_gaps_summary`)의 결과(예:
전 직장 PlayOn 프로젝트의 AWS 경험)를 출처 구분 없이 그대로 답변에 섞어 넣던 문제(실사용 로그로
원인 확정, 2026-08-21). `backend/rag/postgres/agent.py`의 `AGENT_SYSTEM` 프롬프트에 "근거
출처를 항상 명시하고 질문이 특정 프로젝트로 범위를 좁혔으면 그 밖 근거와 섞지 마라" 지침 추가
(Codex 권장, 청크 메타데이터 개편 대신 가벼운 방향 채택). prod 실제 로그의 원본 도구 결과를
재생해 old/new 프롬프트 대조 검증 — 스코프 질문 3종×2회 반복(일관성) + 범위 안 좁힌 질문
2종으로 회귀 확인, 총 10/10 통과. `fix/rag-evidence-scoping` 브랜치에서 `main`에 merge.

## v1.5.3 — QnA 버블 대화 시각 표시 + 여백 버그 수정 (2026-08-22)

여러 기기 이력이 한 화면에 섞여 나열될 때(마이그레이션 시점 순서라 실제 대화 순서와 다를 수 있음)
언제 나눈 대화인지 구분 안 되던 문제. 각 질문 버블 아래 "MM.DD(요일) HH:MM" 한 줄 표시(서버 저장
시각 기준). markdown 렌더링 `<p>` 태그의 기본 상하 마진이 답변 버블 padding 위에 겹쳐 버블이
불필요하게 부풀어 보이던 문제도 같이 수정. `fix/qa-timestamp-display` 브랜치에서 `main`에 merge.

## v1.5.2 — Codex 리뷰 5라운드 대응, v1.5.1 후속 버그 9건 수정 (2026-08-22)

v1.5.1을 Codex 코드 리뷰에 올려 5라운드에 걸쳐 순차로 발견·수정한 버그 9건(아래 목록 중
"신규 API가 DB 장애를 확인 안 함"·"RAG 마이그레이션 별도 커밋"·"RAG 태스크 취소 전파"
3건은 최초 CHANGELOG 작성 시 누락돼 2026-08-22 코드 주석 정리 작업 중 추가 기록). 한 브랜치
(`fix/codex-review-r1-v1.5.2`)에 순서대로 커밋해 매번 merge하지 않고 마지막에 한 번만
`main`에 merge.

- **v1.5.1 완료 플래그가 있는 기기의 QnA 이력 복구 안 됨** — v1.5.1은 슬러그 단위로 스킵했어서,
  기기 A가 먼저 옮긴 회사는 기기 B가 시도해도 서버가 건너뛰었는데 클라이언트는 성공 응답만
  보고 완료 플래그를 저장해버림 → 이후 기기별 멱등 처리로 고쳐도 그 플래그 때문에 재시도
  자체가 안 걸림. 기존 플래그와 별도로 `job-fitcheck-qa-migrated-v2` 1회성 복구 트리거 추가,
  서버(`migrate_qa_slug_history`)는 `(question, answer)` 내용 기준으로 이미 있는 턴은
  건너뛰어 이미 성공한 기기가 재시도해도 중복되지 않도록 함.
- **QnA POST 503 오류 메시지가 즉시 지워짐** — DB 장애로 질문 POST가 503이면 오류 문구를
  보여준 뒤 history를 재조회하는데, 그 GET도 같은 장애로 실패하면 컨테이너를 먼저 비운 채라
  화면이 완전히 빈 채로 남았음. non-OK 응답과 순수 연결 단절을 구분해 non-OK면 재조회를
  안 하고, `renderQAHistory()`도 GET 성공 후에만 기존 화면을 교체하도록 수정.
- **QnA 마이그레이션 내용 중복 체크가 boolean이라 정상 반복 턴이 유실됨** — 완전히 같은
  질문을 두 번 물어본 정상 이력을 처음 옮길 때도, "이미 있음" 여부만 boolean으로 봐서 방금
  넣은 첫 턴을 두 번째 턴의 중복으로 오판해 유실시킴 → 시작 시점 기존 occurrence 개수를
  `Counter`로 세고 그만큼만 한 번씩 소비하도록 변경.
- **HTTP/LAN 접속에서 device ID 생성이 실패해 QnA 복구가 아예 시작 안 됨** — `getDeviceId()`가
  `crypto.randomUUID()`만 썼는데 이 API는 secure context(HTTPS/localhost) 전용이라, 기본
  docker-compose(TLS 없음)로 LAN IP 접속 시 없어서 throw → `crypto.getRandomValues()` 기반
  fallback 추가(secure-context 제약 없음, device_id는 서버가 1~128자 문자열로만 검증해
  UUID 형식일 필요 없음).
- **QnA 마이그레이션 동시 실행 시 중복 삽입** — 서로 다른 두 기기가 정확히 동시에 같은
  회사를 복구하면 둘 다 같은(비어있는) occurrence 스냅샷을 읽어 중복 삽입될 수 있었음 →
  `migrate_qa_slug_history()` 맨 앞에서 `BEGIN IMMEDIATE`로 쓰기 트랜잭션을 먼저 확보해
  조회~삽입~완료표식 전체를 직렬화.
- **RAG 채팅방 동시 마이그레이션 시 500 오류** — 같은 RAG 채팅을 동시에 이관하면 존재 확인
  직후 두 호출이 모두 "없음"으로 보고 INSERT를 시도해 한쪽이 기본키 충돌(`IntegrityError`)로
  500이 남 → `INSERT ... ON CONFLICT(id) DO NOTHING` 원자적 처리로 변경, 충돌 시 조용히
  0(멱등 스킵) 반환.
- **QnA·RAG 신규 API가 DB 장애를 확인 안 함** — `is_healthy()` 가드가 기존 companies/profile
  라우터엔 있었는데 QnA·RAG의 새 엔드포인트들엔 빠져 있어서, DB 장애 시 빈 목록/500으로
  가려지고 503으로 명확히 안 드러남 → 두 라우터 전부에 동일한 `is_healthy()` 가드 추가.
- **RAG 마이그레이션이 방 생성과 메시지 삽입을 별도 커밋으로 처리** — 방만 만들어진 직후나
  메시지 일부만 들어간 뒤 서버가 죽으면, 재시도해도 "이미 있는 방"으로 판정돼 나머지가 영구
  누락됨 → 방 생성+메시지 전체 삽입을 한 트랜잭션으로 묶어 중간 실패 시 전부 롤백, 재시도
  시 처음부터 다시 시도 가능하도록 수정.
- **RAG 응답 생성 태스크가 요청 취소에 함께 취소될 수 있음** — `asyncio.Task.cancel()`은
  "지금 await 중인 Future/Task"에도 취소를 전파하는 문서화된 동작이라, 클라이언트 연결이
  끊기면(`await task`로 기다리던) 독립 태스크까지 같이 취소돼 pending으로 남을 수 있었음 →
  `asyncio.shield(task)`로 감싸 바깥 취소가 태스크 자체엔 전파 안 되도록 방어.
- **QnA SSE 연결이 끊기면 같은 질문으로 자동 재시도해 이력·비용이 중복됨** — localStorage
  시절엔 재시도가 안전했지만, 서버 저장 전환 후엔 POST 한 번마다 새 행+새 LLM 호출이 생겨서
  재시도가 그대로 중복 생성으로 이어짐 → 재시도 로직 제거, 실패 시 호출부가 서버 상태를
  다시 조회하도록 변경. `consumeSSE()`도 `[DONE]`을 못 보고 끝나면 부분 텍스트 대신 `null`을
  반환하도록 수정(부분 텍스트를 그대로 반환하면 `sendCompareQA()`가 잘린 응답을 성공으로
  착각해 히스토리에 남기던 문제도 같이 해결).

모든 항목을 self-check(threading 기반 동시성 재현 포함), Node/Python 문법 검사, 그리고
"수정 전 코드로 같은 테스트를 돌리면 실제로 실패하는지" 대조 검증까지 마친 뒤 커밋. 5라운드에
걸쳐 매 수정마다 Codex에 재검증을 요청해 새 회귀가 없는지 확인.

## v1.5.1 — v1.5.0 후속 버그 2건 수정 (2026-08-22)

v1.5.0(QnA·RAG 대화 기록 서버 저장 전환) 배포 직후 검토 중 발견한 버그 2건.

- **QnA 마이그레이션 재호출 시 중복 삽입** — `migrate-qa`는 서버가 마이그레이션을 성공적으로
  처리해도, 그 응답이 클라이언트에 못 돌아오면(네트워크 유실 등) 완료 플래그를 못 세우고 다음
  로드 때 같은 데이터로 재호출할 수 있는 구조였는데, 서버 쪽에 중복 방지가 전혀 없어서
  이 경우 QnA 이력이 중복 삽입될 수 있었음. RAG의 `migrate-chats`는 `chat_id` 존재 여부로
  이미 막고 있었는데 QnA에는 이 검사가 빠져있었음 — 슬러그에 이미 메시지가 있으면 그 슬러그는
  건너뛰도록 수정. curl로 같은 페이로드를 연속 두 번 보내 1차엔 정상 삽입, 2차엔
  `inserted:0`으로 건너뛰어짐을 확인.
- **회사 삭제 시 QnA 대화 기록 미정리** — `delete_company()`가 평가 이력(`fit_history`)은
  지우면서 QnA 대화 기록(`qa_messages`)은 안 지우고 있었음. slug는 회사명+직무명으로 결정적
  생성되므로, 같은 이름으로 재등록하면 예전(별개) 지원의 QnA 대화가 새 회사에 그대로
  다시 붙는 문제 — `fit_history`가 v1.4.2에서 이미 겪었던 것과 같은 패턴을 QnA 서버 저장
  전환 때 놓쳤음. `delete_qa_history_for_slug()` 추가, 회사 삭제 시 같이 호출하도록 수정.
  실제 QnA 대화가 있는 회사를 삭제해 DB에서 직접 0건 확인.

## v1.5.0 — QnA·RAG 대화 기록을 서버(SQLite)에 저장하도록 전환 (2026-08-22)

여러 기기(모바일·집 데스크탑·개인 맥북)를 오가며 쓰는데 회사별 QnA와 RAG 채팅 대화 기록이
전부 브라우저 localStorage에만 있어 기기 간 연속성이 없던 문제. `data/app.db`(프로필
히스토리와 같은 SQLite 파일)에 `qa_messages`, `rag_chats`+`rag_messages` 테이블을 추가해
서버를 단일 진실 공급원으로 전환.

- **pending 상태도 서버에 보존**: 질문 즉시 `status='pending'` 행을 INSERT하고, 응답이 오면
  UPDATE(`done`/`failed`)하는 방식. 다른 기기에서 보낸 질문이 아직 처리 중인 것도 화면에
  "대기 중"으로 표시됨.
- **LLM 호출을 HTTP 요청 생명주기와 분리**: `frontend/app.js`의 `navigate()`가 화면 전환 시
  SSE 연결을 끊는데(`_activeSSEReader.cancel()`), LLM 호출을 요청 코루틴 안에서 직접 돌리면
  페이지 이동 시 서버 쪽 처리도 같이 끊겨 "떠났다 돌아오면 답변이 채워져 있다"는 목적 자체가
  깨짐. `asyncio.create_task()` 기반 독립 태스크로 LLM 호출을 분리 — QnA는 SSE 스트리밍이라
  독립 태스크가 큐에 채워주는 걸 중계만 하는 구조로, RAG는 단일 블로킹 응답이라 그 태스크를
  그냥 `await`하기만 하면 되는 더 단순한 구조로 처리(둘 다 클라이언트 연결이 끊겨도 태스크
  자체는 asyncio 기본 동작상 계속 실행됨). curl 강제 연결종료 + 실제 Playwright 브라우저
  시나리오(질문 전송 후 화면 이동→대기→복귀) 양쪽으로 QnA·RAG 각각 검증 — 처음엔 대기시간을
  짧게 잡아 "취소된 줄" 여러 번 오판했으나, 충분히 기다리면 매번 정상 완료됨을 확인(에이전트가
  도구를 여러 번 호출하는 RAG는 특히 오래 걸림).
- **컨텍스트 조립 방식 변경**: 클라이언트가 매 요청 `history`를 보내던 방식 대신, 서버가
  DB에서 직접 최근 20턴(`status='done'`만)을 조회해 조립 — 서버가 진실 공급원이 되는 취지와
  일치.
- **좀비 pending 처리**: 서버가 죽어도(`restart: unless-stopped`) 시간 기반 추측(N분) 없이,
  서버 시작 시점(`init_db()`)에 남아있는 `pending`을 일괄 `failed`로 전환 — 재시작 직후
  pending으로 남아있다는 것 자체가 이전 프로세스가 죽었다는 확정적 증거.
- **RAG 채팅방 삭제 시 고아 메시지 방지**: SQLite는 기본적으로 FK 제약을 강제하지 않아서
  `get_connection()`에 `PRAGMA foreign_keys = ON`을 추가하고 `rag_messages.chat_id`에
  `ON DELETE CASCADE`를 걸어, 채팅방을 지우면 소속 메시지도 DB 레벨에서 자동 정리되도록 함.
- **1회성 마이그레이션**: `POST /api/companies/migrate-qa`, `POST /api/rag/migrate-chats`로
  기기별 localStorage의 옛 대화 기록을 서버로 이관. 각 기기에서 앱을 한 번 열면 자동·조용히
  실행, 실패 시 다음 로드 때 재시도. 짝이 안 맞거나 미완성으로 남은 항목은 건너뜀. prod
  실사용 데이터로 실제 이관까지 확인(`(주)플래티어` 회사 과거 QnA 대화 1건 정상 이관).

## v1.4.17 — 적합도 평가 이력을 항상 펼쳐서 표시 (2026-08-21)

"평가 이력 보기" 버튼을 눌러야만 열리던 이력 패널을, 데이터 로드 시점에 바로 렌더링해 항상 열려있도록 변경 — 어차피 페이지 하단에 있어 접어둘 필요가 없다는 사용자 요청. 버튼은 기존처럼 클릭 시 그 위치로 스크롤 이동하는 용도로만 남김(패널 상단 배지 근처 버튼과 실제 내용이 화면 아래에 있어 스크롤 없이는 안 보이는 문제, 2026-08-17 이미 대응한 것과 동일 이유로 스크롤 동작은 유지).

## v1.4.16 — 재분석 응답 지연 중 다른 화면 이동 시 가짜 에러 뜨던 문제 수정 (2026-08-21)

실사용 중 발견: 회사 "전체 재분석"을 실행하고(LLM 4단계 호출이라 시간이 걸림) 응답이 오기 전에 다른 화면으로 이동하면, `currentSlug`가 `null`로 초기화된 뒤 뒤늦게 도착한 응답이 `initDetail(null)`을 호출해 `GET /api/companies/null` 404 + "회사 정보 로딩 실패" 가짜 에러 토스트가 뜨고 강제로 대시보드로 튕기던 문제. 실제 재분석 자체는 정상 완료·저장됐는데도 UI가 혼란스럽게 반응함. 같은 패턴이 저장·재분석·재평가·원티드 동기화 4곳 모두에 있었음 — 각 함수 시작 시점에 `currentSlug`를 지역 변수로 고정해 API 호출에 쓰고, 응답 후 화면 갱신은 `currentSlug`가 그 시점과 같을 때만 수행하도록 수정(다르면 조용히 건너뜀, 서버 데이터는 이미 정상 저장된 상태). Playwright로 실제 레이스 재현 — 브라우저 이벤트 루프 안에서 지연시키는 방식으로 옛날 코드는 정확히 재현(404+null 호출), 수정 코드는 재현 안 됨 확인.

## v1.4.15 — Codex 리뷰(v1.4.14 범위) 발견 3건 수정 (2026-08-21)

v1.4.12~v1.4.14 범위로 요청한 Codex 코드 리뷰에서 중간 2건·낮음 1건 발견, 전부 재현 확인 후 수정.

**`backend/storage.py`**
- `extract_score_excluded_section()`가 `re.search()`로 `[점수 제외]` 첫 번째 항목만 찾고 있어서, 실수로 이 섹션을 두 번 쓰면 두 번째부터는 그대로 새서 점수 산정에 들어가던 문제 → `re.finditer()`로 전부 찾아 전부 제거·병합하도록 수정
- 위 수정 과정에서 추가로 발견: 정규식이 헤더 뒤 공백(`\s*`)을 먼저 욕심껏 삼켜서, 섹션 내용이 비어있을 때(헤더 바로 뒤에 다음 섹션이 오는 경우) 다음 헤더 앞 개행까지 먹어버려 그 다음 섹션 전체가 "제외 대상"으로 잘못 편입되는 버그 → 공백을 미리 안 먹고 캡처 그룹에 맡긴 뒤 `strip()`, 헤더/lookahead를 줄 시작(`^`, `MULTILINE`) 기준으로 고정

**`frontend/app.js`**
- v1.4.14에서 넣은 RAG pending 정리 기준(2분)이, nginx `/api/` 라우트의 실제 허용 시간(`proxy_read_timeout 300초`)보다 짧아서 실제로 300초 가까이 걸리는 정상 요청도 좀비로 오인해 지울 수 있던 문제 → 10분으로 상향(300초보다 넉넉한 여유)

**`frontend/index.html`**
- "추가 설명" 안내 문구가 "틀이 기본으로 채워집니다"라고 돼있었는데 실제로는 placeholder(빈 입력창일 때만 보이는 예시 힌트)일 뿐이라 부정확 → 문구를 실제 동작에 맞게 수정

dev에서 중복·빈·마지막-항목 마커 케이스로 재현·검증(self-check) 후 prod 반영, `docker/nginx.conf`의 실제 타임아웃 값 확인 후 RAG 기준 조정.

## v1.4.14 — RAG 질문 전송 직후 다른 화면 갔다오면 사라지던 문제 수정 (2026-08-21)

RAG 채팅에서 질문을 보내고 응답이 오기 전에 목록 등 다른 화면으로 이동했다가 돌아오면 방금 보낸 질문이 사라지는 문제(실사용 중 발견). `ragCleanupPendingMessages()`가 RAG 화면 진입마다 `pending`(응답 대기 중) 메시지를 무조건 좀비로 간주해 지우고 있었음 — 원래 의도는 "새로고침 등으로 요청이 끊겨 영원히 안 끝나는 항목" 정리였는데, 방금 보내서 아직 정상적으로 응답을 기다리는 중인 것과 구분을 안 함. 각 pending 항목에 생성 시각(`createdAt`)을 남기고, 2분 이상 지난 것만 좀비로 판단해 정리하도록 수정. Playwright로 "5초 전 pending은 생존/3분 전 pending은 정리" 두 케이스 모두 검증.

## v1.4.13 — Anthropic 크레딧 소진 시 명확한 에러 메시지 표시 (2026-08-21)

Anthropic 크레딧이 바닥나면 API가 `400 Bad Request`(본문에 "credit balance" 문구 포함)를 반환하는데, 기존 코드는 `RateLimitError`(429)만 따로 처리하고 나머지 `APIStatusError`는 전부 "LLM 서비스 오류 ({코드}) — 잠시 후 다시 시도해주세요"로 뭉뚱그려서, 크레딧 문제인데도 "기다리면 된다"는 틀린 안내가 나가고 실제 원인(빌링)은 화면 어디에도 안 보였음(실사용 중 발견). `backend/llm/anthropic.py`에 `_raise_status_error()` 헬퍼 추가 — 에러 응답 본문에서 "credit balance" 문구를 확인해 크레딧 소진이면 402로 "Anthropic 콘솔에서 결제/크레딧을 충전해주세요"라는 명확한 메시지로, 그 외는 기존 메시지 그대로 유지. 실제 크레딧이 소진된 상태에서 dev·prod 양쪽에 실제 API 호출로 검증(`HTTP 402` + 크레딧 메시지 확인).

## v1.4.12 — 프로필 [점수 제외] 섹션을 코드로 확정 제외 (v1.4.11 프롬프트 지시 방식 폐기) (2026-08-21)

v1.4.11의 프롬프트 지시("제외하라고 하면 따르라") 방식이 prod 실사용에서 재현 안 됨 — 같은 프롬프트로 dev에선 성공, prod에서 실제 재분석 시 2건 연속 실패(우대사항 여전히 ✅ 충족). `temperature=0.5`라 LLM이 지시를 따를지 말지가 매 호출마다 확률적으로 갈리는 구조였고, "한 번 테스트해서 됐다"가 재현을 보장 못 했음. LLM 판단에 기대는 방식을 폐기하고, 프로필 "추가 설명"에 `[점수 제외]` 섹션(다른 두 섹션 `[기본정보]`/`[기타 추가 내용]`과 나란히, 빈 상태일 땐 placeholder로 틀 제공)으로 표시하면, 프로필 생성 LLM에도 그 내용을 안 보여주고 생성된 본문 뒤에 코드로만 붙이는 방식(`<!-- score-excluded-start/end -->` 내부 마커)으로 변경 — 적합도 평가 프롬프트 조립 시 이 마커 구간을 코드로 통째로 제거해 LLM이 아예 못 보게 함(`backend/storage.py`의 `extract_score_excluded_section`/`wrap_score_excluded`/`strip_scoring_excluded`). QnA는 원본 그대로라 영향 없음. dev에서 가짜 PDF로 전체 파이프라인(업로드→마커 부착→적합도 평가 3회 반복→QnA) 실측 검증 후, prod 실데이터(같은 크몽 공고 2건, 실제 프로필 재생성)로 최종 재확인 — 두 건 모두 관련 언급 완전히 0건. 곁들여 다크모드에서 "추가 설명" 입력창 글씨가 하드코딩된 색상 때문에 안 보이던 문제, 입력창이 좁던 문제도 수정.

## v1.4.11 — 적합도 평가가 프로필의 점수 제외 메모를 무시하던 문제 수정 (2026-08-20)

프로필에 "이 경험은 점수 산정에 사용하지 말라"는 메모가 있어도(예: 이력서에 없는 계약직 경력 — QnA에서만 참고용으로 활용하도록 남겨둔 내용), 적합도 평가가 이를 우대사항 충족 근거·strengths로 그대로 써버리는 문제 발견(실사용 중 발견 — 같은 회사를 원티드/리멤버 두 플랫폼에 등록해 비교하다가 우연히 포착). 심한 경우 지원 서류에 해당 경력을 기재하라고 권장까지 함 — 사용자 지시와 정반대. 시스템 프롬프트 [중요] 문단에 "프로필에 특정 경험을 평가에서 제외하라는 메모가 있으면 그 지시를 따르세요" 한 문장 추가(Claude/OpenAI/Gemini 세 provider 변형 모두). dev에서 prod 실데이터(같은 공고, 실제 프로필)로 재평가해 검증 — 우대사항 판정이 ✅→🔲로 다운그레이드되고 "점수 미반영" 주석이 명시적으로 붙음, 이력서 기재 권장 문구는 소거, QnA에서는 해당 경험을 여전히 정상 활용(별개 경로라 영향 없음).

## v1.4.10 — QnA 컨텍스트에 적합도 평가 이력(시점별 점수 변화) 추가 (2026-08-20)

v1.4.9와 같은 제보에서 이어진 후속 조사: QnA는 회사 정보의 "지금" 스냅샷만 컨텍스트로 받아서, 재분석으로 점수가 38→68점(+30)으로 올랐어도 "이전엔 몇 점이었는지"를 답할 근거가 아예 없었음. 대화 히스토리 텍스트에도 이전 점수가 실제로 언급된 적 없음을 확인(실사용 대화 로그로 직접 검증). 이미 회사 상세 화면에 쓰는 `fit_history`를 재사용해 시점별 점수 변화 요약을 QnA 컨텍스트에 추가 — 단일 회사 QnA·다중 회사 비교 QnA 둘 다 적용. 평가가 1회뿐이면 비교할 게 없어 생략, 이력 DB 조회 실패는 QnA 핵심 기능을 막지 않도록 조용히 무시.

## v1.4.9 — QnA 응답 실패 시 히스토리 롤백 안 되던 문제 수정 (2026-08-19)

실사용 중 발견: QnA 질문에 대한 LLM 응답이 실패(네트워크 오류·타임아웃 등)하면, 질문은 이미 `qaHistory`(localStorage)에 저장된 뒤라 답 없는 질문이 그대로 남고, 다음 질문부터 대화 문맥이 끊긴 채로 이어지는 문제가 있었음. 응답 실패 시 방금 넣은 질문을 롤백하도록 `sendQA()`/`sendCompareQA()` 수정.

## v1.4.8 — Codex 리뷰(v1.4.7) 발견 3건 수정 (2026-08-19)

v1.4.4~v1.4.7 범위로 요청한 Codex 코드 리뷰에서 중간 2건·낮음 1건 발견, 전부 인정하고 수정.

**`backend/llm/gemini.py`**
- `finish_reason`(잘림) 판정이 `usage_metadata` 존재 여부 안에 갇혀 있어서, `usage_metadata=None`인 응답(SDK상 정상적으로 발생 가능)에서는 `MAX_TOKENS`로 잘렸어도 재시도를 안 하고 잘린 채로 반환하던 문제 — 판정을 usage 조건 밖으로 분리(`append_usage()`만 usage 있을 때 기록). 기본 provider가 Gemini라 실사용 경로에 직접 영향

**`backend/routers/profile.py`**
- `write_candidate_note()` 실패(예: 디스크 오류)가 예외 처리 없이 그대로 올라가서, 이미 성공한 프로필 저장 응답이 500으로 뒤집히고 뒤이은 스냅샷·RAG 재색인 훅까지 건너뛰던 문제 — `OSError`만 좁게 잡아 경고 로그만 남기고 핵심 흐름은 계속 진행하도록 수정(`_snapshot_profile()`과 동일 원칙을 놓쳤던 것)

**`RAG_GUIDE.md`**
- v1.4.3 이전부터 `RAG_INCLUDE_PROFILE=true`를 쓰던 기존 사용자는 업그레이드만으로 frontmatter 제외 규칙이 적용 안 된다는 안내 추가(재색인 1회 필요, 데이터 손상은 없음)

**검증**
- mock으로 Gemini `usage_metadata=None` 케이스에서도 재시도되는 것 확인
- Codex와 동일한 방식(`candidate_note.md`를 디렉터리로 만듦)으로 재현, `IsADirectoryError`(`OSError` 하위클래스)가 새 예외 처리에 정확히 잡히는 것 확인

## v1.4.7 — 전체 재분석 후 화면 새로고침 버그 수정 (2026-08-18)

실사용 중 "전체 재분석"이 성공했는데도 "재분석 실패"로 잘못 표시되고, 화면(평가 이력·이전 버전)도 갱신 안 되던 문제 발견(사용자 제보).

**`frontend/app.js`**
- `refillCompany()`가 성공 후 화면을 새로고침하려고 `loadDetail(currentSlug)`를 호출했는데, 이 함수는 프로젝트 히스토리 전체에 정의된 적이 단 한 번도 없었음(`git log -S`로 확인) — v0.16(`e45019c`)에서 이 줄을 쓸 때부터 있었던 오타로 추정. `ReferenceError`가 refill API 실패를 잡던 `catch`에 같이 걸려서, 실제로는 성공했는데 실패로 잘못 표시됨
- `initDetail(currentSlug)`로 교체(바로 옆 `refitCompany()`가 이미 쓰던 정상 함수와 동일 패턴), `await` 없이 호출해 화면 새로고침 자체가 실패해도 "재분석 실패"로 오분류되지 않게 함

**검증**
- 실제 회사로 전체 재분석 실행해 콘솔 에러 없음, 평가 이력 건수 정상 증가(4건) 확인. 사용자도 별도 회사로 직접 확인 완료.

## v1.4.6 — 업로드 진행 표시 UI 수정 + LLM 응답 잘림 자동 재시도 (2026-08-18)

실사용 중 프로필 본문 생성이 `max_tokens`(8192)에 걸려 중간에 잘린 채 저장된 사례 발견(사용자 제보). 로그엔 경고가 남았지만 화면엔 안 보여서 눈치채기 전엔 알 방법이 없었음.

**`backend/llm/anthropic.py`, `openai.py`, `gemini.py`**
- 응답이 잘렸음을 감지하면(stop_reason/finish_reason) `max_tokens`를 2배로 늘려 한 번 더 시도(32768 상한). `max_tokens`는 실제 상한일 뿐 생성된 토큰만큼만 과금되므로 기본값을 넉넉히 잡아두는 것 자체는 추가 비용이 없음 — 재시도가 실제로 발동하는 드문 경우에만 비용이 두 배로 듦
- mock 응답으로 재시도 시퀀스와 재시도도 잘렸을 때 2회에서 멈추는 것까지 검증

**`backend/routers/profile.py`, `frontend/`**
- 프로필 업로드 기본 `max_tokens` 8192 → 16384로 상향(재시도 상한 32768과 자연스럽게 맞물림)

**`frontend/style.css`**
- 업로드 진행 표시 박스가 `flex-direction: column`이라 "업로드 중..." 텍스트와 로딩 스피너가 세로로 쌓이던 문제 → `row`로 변경

## v1.4.5 — 프로필 추가 설명을 서버에 저장해 다음 업로드에도 남게 함 (2026-08-18)

프로필 업로드 폼의 "추가 설명"이 브라우저 localStorage에만 저장돼 다른 기기·브라우저나 캐시 삭제 시 사라지던 문제(사용자 제보) — `eval_criteria`와 같은 패턴으로 서버 파일에 저장하도록 변경.

**`backend/storage.py`**
- `read_candidate_note()`/`write_candidate_note()` 신규 — `data/candidate_note.md`에 원자적으로 저장

**`backend/routers/profile.py`**
- 업로드 시 입력한 추가 설명을 자동 저장(LLM 프롬프트용으로 이스케이프하기 전 원본을 저장 — 저장용과 프롬프트 삽입용을 분리)
- `GET /api/profile/note` 신규 — 업로드 폼에 기본값으로 채워줄 마지막 입력값 조회

**`frontend/`**
- localStorage 기반 복원 로직 제거, 서버에서 불러와 textarea를 채우도록 변경

**`backend/export.py`**
- 전체 백업 ZIP에 `candidate_note.md` 포함

**검증**
- 저장→조회→빈 값 초기화까지 실측, Playwright로 설정 화면 textarea에 서버 값이 실제로 채워지는 것 확인, prod 반영 후 재확인

## v1.4.4 — RAG 실사용 준비 중 발견된 5건 수정 (2026-08-18)

prod에서 RAG를 처음 켜고 실사용 화면 캡처를 준비하던 중 발견된 문제들.

**`.env.example`**
- `RAG_POSTGRES_DB`/`USER`/`PASSWORD`/`PORT`가 이미 `config.py` 기본값과 동일한데 빈 칸처럼 나열돼 있어 안 채워도 되는 걸 채우게 유도하던 문제 — 주석 처리, `RAG_POSTGRES_HOST`(비어있음 자체가 RAG on/off 스위치)만 필수로 남김

**`RAG_GUIDE.md`**
- 이미 실행 중이던 앱에 RAG를 나중에 켜면 `api` 컨테이너 재생성으로 `nginx`가 stale해지는 기존 이슈가 재현되는데, 이 안내가 누락돼 있던 것 추가(`docker compose restart nginx`)

**`backend/rag/postgres/chunks.py`**
- 프로필 청킹 시 frontmatter(`education`/`experience_roles`/`skills`/`source_files`/`summary`/`updated_at` 등 구조화 메타데이터)를 그대로 청크로 잘라 "근거 발췌문"에 노출하던 문제 — `python-frontmatter`로 body만 분리해 청킹 대상으로 삼도록 수정

**`backend/rag/gap.py`**
- `PROFILE_TOP_K` 5→3 — 프로필이 짧으면 사실상 전체가 다 나올 만큼 과다 노출되던 문제 완화(Python 기준 5개/4951자 → 3개/2855자)

**`frontend/`**
- RAG 화면 "자연어로 질문하기" 채팅 패널이 고정 480px 박스에 갇혀 창 크기를 못 쓰던 문제 — nav 실제 높이(모바일에서 줄바꿈되면 가변)를 JS로 측정해 CSS 변수로 넘기고, 뷰포트 하단까지 채우되 메시지 목록만 내부 스크롤되도록 수정

**검증**
- 실 프로필로 재색인 후 frontmatter 미노출·발췌문 분량 감소를 코드로 직접 확인(dev+prod 동일 결과)
- Playwright로 데스크톱(1400x900)·모바일(390x844, nav 줄바꿈) 양쪽에서 페이지 자체는 안 스크롤되고 메시지 15개 채운 상태에서 내부 스크롤만 동작하는 것 확인

## v1.4.3 — 프로필 이전 버전 상세 페이지 높이 제약 제거 (2026-08-17)

**`frontend/index.html`**
- "프로필 이전 버전" 상세 페이지가 설정 화면의 "내 프로필" 미리보기 카드용
  `.profile-preview-area`(`max-height:300px; overflow-y:auto`) 클래스를
  잘못 재사용해 내용이 300px 안에 잘려 보이던 문제 — 독립된 상세 페이지는
  같은 성격의 "평가 이력 상세"처럼 `markdown-body`만 쓰도록 수정, 페이지
  전체가 자연스럽게 스크롤됨

## v1.4.2 — 프로필 히스토리 후속 버그 2건 수정 (2026-08-17)

v1.4.0(프로필 히스토리) merge 후 실사용 중 발견된 버그 2건 수정.

**`backend/services/app_db.py`**
- 프로필 스냅샷 소급 백필 누락: 회사 평가 이력(`fit_history`)만 기존 값을
  첫 이력으로 소급 적용했고 프로필 스냅샷(`profile_versions`)은 대응 로직이
  없어서, 기존에 업로드해둔 이력서가 있어도 "이전 버전 0개"로 시작했음 —
  `_backfill_profile_version()` 추가
- Codex 코드리뷰로 추가 발견: "테이블이 비었는지"만으로 판단하면 사용자가
  마지막 스냅샷을 명시적으로 삭제해도 다음 재시작에 되살아남 — SQLite 내장
  `sqlite_sequence`(AUTOINCREMENT 최고값, 행을 다 지워도 기록은 남음)로
  "한 번도 없었음"과 "사용자가 다 지웠음"을 구분하도록 수정

**`frontend/app.js`**
- 평가 이력 토글 버튼(상단)을 눌러도 패널(본문 하단)이 조용히 열려서
  스크롤하지 않으면 안 보이던 문제 — `scrollIntoView()`로 열 때 자동으로
  보이도록 수정

**검증**
- prod 실데이터로 기존 프로필 자동 백필(0→1건) 확인, 삭제 후 재시작해도
  안 되살아나는 것 확인, Playwright로 스크롤 동작 확인
- Codex 코드리뷰 1라운드(중간 등급 1건 발견·수정)

## v1.4.1 — 잡플래닛 평점 조회 매칭 로직 개선 (2026-08-17)

카카오처럼 리뷰가 많은 회사도 잡플래닛 평점이 `not_found`로 잘못 처리되던
버그 수정. RAG merge 후 회귀 테스트 중 발견(2026-08-15), merge와는 무관한
기존 버그.

**`backend/services/jobplanet.py`**
- 원인: `_search_naver()`가 Naver 검색 결과 JSON `"title"` 필드(최대 300자)를
  정규식으로 파싱했는데, Naver가 이 텍스트를 매번 다른 지점에서 잘라버려
  평점 부분이 사라지는 경우가 많았음
- 별도로 안정적으로 렌더링되는 평점 블록(`class="fds-listitem"`, "평점
  X.X/5 N 참여")을 BeautifulSoup으로 파싱하도록 교체 — 상위 "...기업정보"
  링크에서 회사명을 페어링해 기존 유사도 매칭 로직은 그대로 재사용
- Codex 코드리뷰로 추가 발견: 자기 카드에 링크가 없는 평점 블록이 옆 카드의
  링크를 잘못 가져와 틀린 회사명과 페어링되는 문제 — 조상에 평점 블록이
  2개 이상 있으면 카드 경계를 넘은 것으로 보고 포기하도록 수정
- 파싱 로직을 순수 함수로 분리해 네트워크 없이 fixture로 회귀 검증 가능하게 함

**검증**
- 실제 Naver 요청으로 카카오(이전엔 오탐)·에너닷(소규모)·괄호 붙은 회사명
  (딥파인(DEEP.FINE))·미등록 가상 회사 검증, 실제 회사 등록 API 엔드투엔드 확인
- Codex 코드리뷰 1라운드(중간 등급 1건 발견·수정)

## v1.4.0 — 프로필 스냅샷 & 회사별 적합도 평가 히스토리 (2026-08-17)

이력서를 새로 올리거나 수정할 때마다 그 시점의 프로필을 스냅샷으로 보관하고, 회사별
적합도 평가(최초 등록·재분석·refit)를 덮어쓰지 않고 이력으로 누적한다. 각 평가 이력이
어느 프로필 스냅샷을 기준으로 했는지 연결돼 있어, "사이드 프로젝트를 추가한 뒤 점수가
몇 점 올랐는지" 같은 걸 추적할 수 있다.

**`backend/services/app_db.py`** (신규)
- `data/app.db`(SQLite, 단일 파일) — `profile_versions`(스냅샷+사용자 메모), `fit_history`(회사별 평가 이력) 두 테이블
- RAG의 Postgres는 opt-in이라 핵심 기능이 거기 의존하면 안 된다는 이유로 별도 채택 — 별도 서버 없는 로컬 파일 하나라 "DB 없음" 원칙과 어긋나지 않음
- 기존 회사(이력 없음, `fit_score`만 있음)는 `init_db()`가 앱 시작마다 자동으로 소급 백필(회사별 idempotent, 손상된 회사 파일 하나가 있어도 나머지는 정상 처리)
- DB 장애(권한/손상 등) 시 `is_healthy()`로 상태를 남겨 핵심 기능(회사 CRUD)은 계속 동작하되, 이력 조회 API는 "0건"이 아니라 503으로 명확히 응답

**`backend/routers/profile.py` / `routers/companies.py`**
- 프로필 업로드/수동편집 시 자동 스냅샷(업로드 시 메모 입력 가능, 목록에서 클릭해 나중에 메모 추가/수정도 가능)
- 회사 최초 등록/refill/refit 시 자동으로 평가 이력 추가 — 평가에 실제로 사용한 프로필과 다른 스냅샷이 잘못 연결되지 않도록, 평가 시작 시점에 내용까지 대조해서 스냅샷 id를 고정
- 회사 삭제 시 그 회사의 평가 이력도 함께 삭제(삭제 전 자동 백업엔 남음) — 같은 이름으로 재등록해도 옛 이력이 다시 붙지 않도록

**`backend/export.py`**
- 전체 백업 ZIP·삭제 전 자동 백업에 `app.db` 필수 포함

**`frontend/`**
- 설정 화면에 "이전 버전" 목록(메모 인라인 편집) + 버전 상세 뷰어
- 공고 상세 페이지에 "평가 이력 보기" 토글 + 표(점수 변화량 표시, 이전 버전/이력 상세로 이동) — DB 장애 시 "이력 없음"과 구분되는 오류 표시

**검증**
- Codex 코드리뷰 5라운드(총 9건 발견 전부 해결) + 실제 Docker 컨테이너에서 정상/장애(DB 손상·read-only) 양쪽 시나리오 실측 검증

## v1.3.0 — RAG(Agentic RAG) 채팅 기능 추가, 선택 기능 (2026-08-15)

등록된 채용공고 전체를 근거로 자연어로 질문하는 대화형 채팅 기능. `rag/main` 브랜치에서
별도로 개발·안정화한 뒤 완성된 코드만 `feat/rag-integration-plan`에 재작성해 `main`에
합류시켰다. 기본은 꺼져 있고, `RAG_POSTGRES_HOST` 설정 시에만 켜지는 opt-in 구조 — 기존
"DB 없음"(회사 정보는 마크다운 파일) 원칙은 그대로 유지되고, RAG는 그 위에 얹히는 선택
계층이다.

**`backend/rag/`** (신규 패키지)
- PostgreSQL + pgvector 기반 청킹·임베딩·검색·Agent(tool-use) 파이프라인
- 임베딩 provider: Google(기본, 메인 앱 키 재사용) 또는 개인 GPU 서버(SSH, opt-in) 중 활성 provider 하나만 사용
- Agent가 Claude/OpenAI/Gemini 3개 provider 전부 지원(메인 앱의 현재 provider 설정을 그대로 따라감)
- 회사 등록/편집/삭제, 프로필 수정/업로드 시 자동 재색인 훅 연결(동시 트리거는 락+pending 큐로 직렬화)
- 이력서(프로필) 내용은 `RAG_INCLUDE_PROFILE`(기본 false)을 켜야만 임베딩 API로 전송됨

**`docker-compose.yml` / `docker/Dockerfile`**
- `rag-postgres`(pgvector) 서비스를 `profiles: ["rag"]`로 추가 — `docker compose --profile rag up`으로만 뜸
- `openssh-client` 설치 단계 추가(로컬 임베딩 provider의 SSH 터널용)

**`frontend/`**
- 네비게이션에 RAG 진입 버튼 신규(`GET /api/rag/status`로 조건부 노출), `/rag` 뷰(기술 갭 확인 폼 + 멀티세션 채팅 패널) 추가

**`backend/requirements.txt`**
- `google-genai` 1.2.0→2.15.0, `httpx` 0.27.2→0.28.1, `openai` 1.54.0→1.109.1, `pydantic` 2.9.2→2.13.4 (RAG 쪽 요구사항으로 상향, 기존 기능도 이 버전으로 재검증됨)
- `cryptography<49` 핀 추가 — 49부터 macOS Intel(x86_64) wheel 배포가 중단돼 Rust 빌드 환경 없이는 설치가 안 되는 문제 방지

**문서**
- `RAG_GUIDE.md` 신설(사용자 가이드), `backend/rag/README.md`(코드 구조), `.env.example`/`docker-compose.yml`에 로컬 임베딩 provider 설정법(SSH 키 볼륨 마운트 등) 추가

**검증**
- Codex 코드리뷰 5차(총 23건 발견, 22건 해결) + merge 후 전체 앱 회귀 체크리스트(`docs/regression_testing_checklist.md`, 54개 항목) + RAG 전용 체크리스트(`docs/rag_testing_checklist.md`, 25개 항목)로 실사용 시나리오 실측 검증
- merge와 무관한 기존 버그 1건(Jobplanet 평점 매칭 로직) 발견·기록, 후속 개선 예정

## v1.2.4 — provider/모델/알림설정이 재시작 후에도 유지되도록 수정 (2026-07-21)

**`backend/config.py`**
- provider·모델 오버라이드·알림 설정·주간요약 스케줄이 서버 재시작 시 `.env` 기본값으로 리셋되던 문제 수정 — `data/runtime_settings.json`에 원자적으로 저장(`.tmp` → `os.replace()`)하고 앱 시작 시 불러오도록 변경. 기존 "PoC라 리셋되는 게 의도된 동작"이라는 설명은 실제로는 이 상태만 영속화를 안 해놨던 것뿐이라, 다른 데이터(회사·프로필 등)와 동일한 원자적 파일 쓰기 패턴을 그대로 적용
- `data/`는 이미 git 미추적 대상이라 이 파일도 자동으로 추적 제외됨

dev/prod 양쪽에서 provider를 변경한 뒤 컨테이너를 재시작(재빌드 아님)해 값이 유지되는지, 회사 데이터가 안전한지 실제로 확인.

## v1.2.3 — backend 서비스 모듈 패키징 (2026-07-21)

기능 변경 없음 — `usage_tracker.py`/`pdf_parser.py`/`scraper.py`/`jobplanet.py`를 `backend/services/`로 이동.
서로 코드 공유는 없지만 "라우터에서 호출되는 단일 서비스 모듈"이라는 공통 역할로 분류. `config.py`/`models.py`/`storage.py` 등 앱 전역에서 쓰이는 핵심 모듈은 최상위에 그대로 유지.

**호출부 import 수정**
- `llm/anthropic.py`, `llm/openai.py`, `llm/gemini.py`, `routers/settings.py`: `import usage_tracker` → `from services import usage_tracker`
- `routers/companies.py`: `import scraper` → `from services import scraper`, `from jobplanet import ...` → `from services.jobplanet import ...`
- `routers/profile.py`: `import pdf_parser` → `from services import pdf_parser`

dev/prod 양쪽 Docker 재빌드 후 앱 임포트로 라우트 36개 동일 여부 재확인, `/api/usage`·`/api/companies`(scraper/jobplanet 임포트 체인 경유) 실제 요청으로 검증.

## v1.2.2 — backend 모듈 구조 리팩터링 (2026-07-21)

기능 변경 없음(API 경로·동작 전부 동일) — `main.py` 1개 파일(1400여 줄)에 몰려있던 코드를 역할별로 분리.

**`backend/notify/`** (신규 패키지, 기존 `notify.py`/`notify_format.py`/`discord.py`/`slack.py`/`telegram.py`를 이동)
- `llm/` 패키지와 동일한 패턴으로 알림 채널 코드를 하나로 묶음

**`backend/auth.py`** (신규)
- JWT 발급/검증, 인증 미들웨어, `POST /api/login`

**`backend/export.py`** (신규)
- 전체 데이터 ZIP 백업/export 공용 유틸(`routers/settings.py`의 `/api/export/zip`, `routers/companies.py`의 삭제 전 자동 백업에서 공유)

**`backend/routers/`** (신규 패키지)
- `settings.py` — 헬스체크, provider/모델 설정, 평가 기준, 사용량
- `profile.py` — 후보자 프로필(PDF 업로드 → LLM 추출)
- `companies.py` — 회사 CRUD, 회사 추가 파이프라인(`_process_company`), 주간 요약, 원티드 동기화
- `qa.py` — Q&A SSE 스트리밍

**`backend/prompts.py`**
- `_evaluate_fit_system()`을 `main.py`에서 이동해 `evaluate_fit_system()`으로 공개 함수화 (프롬프트 선택 로직이 프롬프트 정의와 같은 파일에 있는 게 더 자연스러움)

**`backend/main.py`**
- 1436줄 → 53줄. `FastAPI` 앱 생성, 미들웨어·라우터 등록, 정적 파일 마운트만 남김

라우트 32개 전부 경로·순서(특히 `/api/companies/compare`·`/api/companies/timeline`이 `/api/companies/{slug}`보다 먼저 등록되는 순서) 동일하게 유지 검증. dev/prod 양쪽 Docker 재빌드 후 로그인·설정·회사 목록/상세/타임라인/비교·인증 미들웨어·이미지 업로드 거부까지 실제 컨테이너에 요청을 보내 확인.

## v1.2.1 — public 전환 전 보안 점검 3건 수정 (2026-07-21)

저장소를 private → public으로 전환하기 전 실시한 코드 리뷰에서 발견된 경미한 보안 이슈 수정.

**`backend/main.py`**
- 이미지 업로드 시 압축폭탄(decompression bomb) 방지 — `_resize_image()`에서 픽셀 수(가로×세로) 상한(1,600만)을 넘는 이미지를 열기 전에 거부. 기존에는 업로드 파일 바이트 크기만 제한하고 압축 해제 후 메모리 사용량은 무방비였음
- 로그인 비밀번호 비교를 `hmac.compare_digest()`로 변경 — 기존 문자열 `!=` 비교는 상수시간이 아니라 이론적으로 타이밍 공격에 노출됨
- `GET /api/models` 실패 시 예외 메시지를 클라이언트에 노출하지 않고 서버 로그로만 남김 — Gemini는 API 키를 URL 쿼리 파라미터(`?key=...`)로 전달해, 요청 실패 시 `httpx` 예외 문자열에 키가 그대로 포함되어 클라이언트 응답으로 노출되던 문제

## v1.2.0 — Docker 없이 `uv`로 실행하는 대안 경로 추가 (2026-07-20)

**`backend/main.py`**
- `frontend/` 폴더가 존재할 때만 FastAPI가 직접 정적 파일을 서빙하도록 조건부 마운트 추가 — Docker 이미지에는 `frontend/`가 없어 기존 동작(nginx가 서빙) 그대로 유지되고, 로컬/uv 실행 시에만 활성화됨
- 인증 미들웨어 적용 범위를 `/api/*`로 제한 — 정적 파일까지 인증이 걸려 로컬 실행 시 화면 자체가 401로 막히던 문제 수정 (Docker는 nginx가 애초에 정적 파일을 백엔드로 안 넘겨 영향 없었음)

**`run/`** (스크립트 재구성)
- `start-uv.command`/`start-uv.bat` 신규 추가 — Docker 없이 `uv run --python 3.12 --with-requirements backend/requirements.txt backend/main.py`로 실행. `uv` 미설치 시 설치 여부를 묻고(Y/n, 기본 Y) 자동 설치 후 이어서 실행
- `setup.command`/`.bat` 제거 — 각 `start-*` 스크립트가 `.env` 없으면 자체적으로 초기 설정(API 키·비밀번호 입력)까지 처리해 더블클릭 한 번으로 축소
- `start.command`/`.bat` → `start-docker.command`/`.bat`, `stop.command`/`.bat` → `stop-docker.command`/`.bat`로 이름 통일 (uv 경로와 대칭되도록)

**`GETTING_STARTED.md`**
- `uv` 실행을 기본 경로로, Docker는 "격리된 환경이 필요할 때"용 대안으로 전면 재구성 (7단계 → 5단계로 축약)
- 실제 스크린샷 9장 반영 (다운로드, API 키, 실행 화면, 로그인, 대시보드 결과 + Windows 전용 보안 경고 3종)
- Windows에서 뜨는 "게시자 확인 안 됨" 경고·방화벽 허용 창에 대한 안내 추가 (실제 Windows 테스트로 발견)
- 볼드(`**`)와 한글 조사가 바로 붙을 때 CommonMark 강조 규칙상 렌더링이 깨지던 버그 4곳 수정 (`marked`로 실제 렌더링 검증)

실제 Windows 환경에서 처음부터 끝까지 실행 테스트 완료 (uv 설치 → 초기 설정 → 서버 실행 → 로그인 → 회사 분석까지 확인).

## v1.1.10 — Windows에서 `.env` API 키가 인식 안 되던 버그 수정 (2026-07-20)

**`backend/config.py`**
- `.env` 파일에 BOM(Byte Order Mark)이 붙어 저장돼도 `GOOGLE_API_KEY` 등 첫 번째 키를 정상 인식하도록 `env_file_encoding`을 `utf-8`→`utf-8-sig`로 변경 — PowerShell `Set-Content -Encoding UTF8`이 BOM을 붙이는데, 이를 `utf-8`로 읽으면 첫 키 이름 앞에 보이지 않는 문자가 붙어 매칭이 깨지고 API 키가 빈 값으로 처리되던 문제

**`run/setup.bat`**
- `setlocal enabledelayedexpansion` 누락으로 같은 블록 안에서 입력받은 키 값을 곧바로 치환할 때 옛 값(빈 값)을 참조하던 지연 확장 버그 수정, `.env` 재작성 시 주석의 한글이 깨지던 인코딩 문제도 함께 수정

실제 Windows 환경에서 재현·검증 완료 (uv 실행 방식 개발 중 발견).

## v1.1.9 — 분석 진행 중 표시 배너 + provider/reasoning_effort 경쟁조건 후속 수정 (2026-07-20)

**`backend/main.py`, `frontend/index.html`, `frontend/app.js`, `frontend/style.css`**
- 회사 분석 진행 중 표시 배너 추가 — `_track_in_progress` 데코레이터로 진행 건수를 서버에 기록하고 `GET /api/analysis-in-progress`로 조회, 프론트가 7초 주기로 폴링해 네비게이션 바에 "N건 분석 중..." 배너 표시. 페이지를 이동해도 유지되어 실수로 같은 분석을 중복 제출하는 것을 방지

Codex 리뷰(`docs/review-w-codex/review_w_codex_2026-07-20_v1.1.8.md`)에서 발견된 후속 이슈 3건 수정:

**`backend/main.py`**
- 이미지 분석(OCR)과 뒤이은 회사 분석 단계가 서로 다른 provider를 쓸 수 있던 경쟁조건 수정 — `add_from_image()`에서 스냅샷을 한 번 떠서 OCR 호출과 `_process_company()` 양쪽에 전달
- 프로필 생성 1·2단계 사이 OpenAI reasoning_effort가 바뀔 수 있던 경쟁조건 수정 — 프로필 업로드도 스냅샷을 떠서 두 호출에 동일하게 전달
- 진행 배너 카운터가 URL 스크래핑·이미지 OCR 구간을 못 세던 문제 수정 — 카운터를 `_process_company()`가 아니라 `add_from_text`/`add_from_url`/`add_from_image`/`refill` 네 API 진입점 자체로 옮겨, 요청 전체 구간을 포함하도록 확장

## v1.1.8 — LLM provider 전역 상태 경쟁조건 수정 (2026-07-16)

**`backend/llm/router.py`**
- `LLMSnapshot`(provider/모델/reasoning_effort 고정 스냅샷) + `capture_snapshot()`/`light_from_snapshot()`/`high_from_snapshot()` 추가 — 회사 분석 파이프라인 1회 실행 도중 설정이 바뀌어도 그 실행 안에서는 시작 시점의 provider로 일관되게 처리

**`backend/llm/base.py`, `backend/llm/openai.py`, `backend/llm/anthropic.py`, `backend/llm/gemini.py`**
- `extract_structured`/`complete`에 `reasoning_effort` 파라미터 추가(OpenAI만 실제 사용, 나머지는 시그니처 일치용 no-op)

**`backend/main.py`**
- `_process_company()`, `refit_company()` 시작 시점에 `capture_snapshot()` 호출, 이후 모든 provider/모델 재조회를 스냅샷 참조로 교체 — 분석 도중 설정 화면에서 provider를 바꿔도 회사 1건의 결과(구조화 추출/본문 생성/적합도 평가)가 서로 다른 provider로 섞이지 않음

## v1.1.7 — 모바일 적합도 체크 테이블 레이아웃 개선 (2026-07-16)

**`frontend/style.css`**
- `fit-check-table`의 데스크톱 고정폭(220px/90px)이 모바일(≤768px)에서 근거 칸을 과도하게 압박하던 문제 수정 — 항목/충족여부/근거를 3:2:4 비율로 재조정

**`frontend/app.js`**
- 충족 현황 테이블의 "충족 여부" 칸에서 이모지(✅/❌) 뒤에 줄바꿈을 넣고 라벨("충족"/"미충족")은 `white-space: nowrap`으로 글자 단위 줄바꿈 없이 표시

## v1.1.6 — Gemini 기본 provider 전환 + 원클릭 설치 스크립트 + 저장소 정리 (2026-07-15)

**`backend/config.py`**
- 기본 provider를 Claude에서 Gemini로 변경 — 무료 티어로 별도 결제 없이 바로 체험 가능. 더 정확한 분석을 원하면 Claude API 키를 추가하고 설정에서 전환하도록 안내

**`.env.example`, `CLAUDE.md`, `README.md`, `GETTING_STARTED.md`**
- Gemini(`GOOGLE_API_KEY`)를 필수/기본 키로, Claude(`ANTHROPIC_API_KEY`)를 "선택(추천)"으로 재정렬. Gemini 무료 티어 관련 안내 문구도 "보조 비교용"에서 "기본, 품질 원하면 Claude 추천"으로 수정

**`run/`** (신규 폴더)
- `setup.command`/`setup.bat` — 더블클릭으로 Gemini/Claude API 키·로그인 비밀번호를 입력받아 `.env`를 자동 생성(터미널 명령어 불필요)
- `start.command`/`start.bat` — `docker compose up --build` 래퍼
- `stop.command`/`stop.bat` — `docker compose down` 래퍼

**`docker/`** (신규 폴더)
- 저장소 루트의 `Dockerfile`, `nginx.conf`를 이동, `docker-compose.yml`의 `build`/`volumes` 경로 갱신

**`GETTING_STARTED.md`**
- Docker Desktop 설치 중 계정 로그인/스킵 옵션 안내 추가
- API 키 발급 순서를 Gemini(기본, 무료) 우선 → Claude(선택, 추천) 순으로 재구성
- `run/` 폴더 스크립트 기반 흐름을 기본 경로로, 터미널 직접 사용법은 별도 선택 섹션으로 분리
- 스크린샷 자리 표시 9곳 + `assets/guide/` 캡처 목록 추가

## v1.1.5 — 완전 초보자용 시작 가이드 추가 (2026-07-15)

**`GETTING_STARTED.md`** (신규)
- Docker/터미널을 처음 접하는 사람 기준의 셀프호스팅 단계별 가이드(Docker Desktop 설치 → 프로젝트 다운로드 → 터미널 사용법 → API 키 발급 → 실행 → 첫 사용, 문제 해결 표 포함). 지인 공개 배포를 앞두고 작성

**`README.md`**
- 상단에 초보자 가이드 링크 추가, 기존 README는 사용 경험이 있는 사람 대상 빠른 참조로 위치 정리

## v1.1.4 — MIT 라이선스 추가 (2026-07-15)

**`LICENSE`** (신규)
- 향후 오픈소스 공개를 앞두고 MIT 라이선스 채택. README에 라이선스 섹션 추가

## v1.1.3 — Q&A 채팅 마크다운 렌더링 수정 (2026-07-15)

**`frontend/app.js`**
- `marked.setOptions({ breaks: true })` 추가 — 단일 줄바꿈이 그냥 공백으로 합쳐지던 문제 수정
- Q&A 채팅 버블(`appendBubble`)에 `markdown-body` 클래스 누락 수정 — 다른 마크다운 렌더링 위치와 달리 이 클래스가 없어서 헤더·리스트·문단 여백이 전부 0으로 표시되던 문제
- `**"강조"**뒤텍스트`처럼 닫는 `**` 바로 앞이 따옴표이고 뒤에 공백 없이 글자가 이어지면 CommonMark 강조 판정 규칙상 볼드로 인식되지 않던 문제 — marked 파싱 전에 `**` 쌍을 직접 `<strong>`으로 치환하도록 수정 (한국어 LLM 응답에서 자주 발생하는 패턴)

**`frontend/style.css`**
- `.qa-bubble.user`에 `white-space: pre-wrap` 추가 — 여러 줄로 입력한 질문의 줄바꿈이 사라지던 문제 수정

## v1.1.2 — Claude-Codex 인계 워크플로우 + 리뷰 문서 정리 (2026-07-15)

**`AGENTS.md`** (신규)
- Claude가 주 구현자, Codex는 계획·리뷰 및 Claude 사용량 제한/긴급 시 인계 담당이라는 워크플로우 문서화
- 작업 시작 시 `CLAUDE.md`/`docs/TODO.md`/git 상태/최근 리뷰 문서를 스스로 확인하도록 명시, 리뷰 요청 시 diff·커밋 로그·CHANGELOG 정도만 넘기면 충분하다는 원칙 추가

**`docs/review-w-codex/`**
- 저장소 루트에 흩어져 있던 Codex 리뷰 문서 5개를 한 디렉토리로 정리. 단, 이 문서들은 기존부터 의도적으로 git 미추적 대상이라 `.gitignore`에 등록(실수로 한 번 커밋됐던 이력은 이후 히스토리에서 완전히 제거함)

**`.agents/skills/codex-review-report/`**
- Codex가 리뷰 보고서를 버전별 Markdown으로 저장하는 자체 스킬 정의를 git 추적 대상으로 추가, 저장 경로를 `docs/review-w-codex/` 기준으로 갱신

## v1.1.1 — Codex 코드 리뷰 발견 8건 수정 (2026-07-15)

> `review_w_codex_2026-07-14_v1.0.5.md` 반영, `fix/analysis-timeout-300s` 브랜치

**`backend/main.py`**
- 신규 공고 분석(URL/텍스트/이미지) 타임아웃을 120초 → 300초로 상향 — 기본 OpenAI(gpt-5, effort=medium) 조합이 실제로 150~180초 걸려 504가 발생하던 문제. nginx 일반 API 제한(300초)과 통일
- `/api/companies/compare`가 쉼표 구분 문자열 대신 반복 query parameter(`slugs=a&slugs=b`)를 받도록 변경 — slug에 쉼표가 있으면 두 회사로 잘못 분리되던 문제 해결
- 삭제 전 백업(`_save_backup_zip`) 실패 시 삭제 API가 500을 반환하도록 변경(fail-closed) — 기존엔 백업 실패해도 경고 로그만 남기고 삭제가 계속 진행됨

**`backend/storage.py`**
- `delete_company()`의 백업 실패 예외 흡수(swallow) 제거 — 위 fail-closed 동작의 근거

**`backend/telegram.py`**
- `client.post()` 응답에 `raise_for_status()` 추가 — 잘못된 chat ID, 인증 실패, rate limit 등으로 텔레그램이 4xx/5xx를 반환해도 감지되지 않던 문제 수정

**`frontend/app.js`**
- slug를 사용하는 모든 API 호출 경로(핀 토글·상태변경 전 조회·상세 조회·다중 삭제)에 `encodeURIComponent()` 누락분 적용 — 직무명에 `#`,`,`,`&` 등 URL 예약문자가 있으면 상세/핀/삭제/비교가 실패하던 문제
- Q&A 전송 시 저장된 히스토리 전체가 아닌 최근 40개만 보내도록 수정 — 21회 완료 후 프론트가 40개 제한을 넘겨 계속 422가 발생하던 문제
- 비교 화면 체크박스가 5개를 초과하면 방금 선택한 항목을 자동 해제하고 안내 — 기존엔 6개 이상 선택해도 비교 화면 진입 후에야 422 발생
- 타임라인 제외 라벨(`EXCLUDED_LOG_LABELS`)에 "재분석 완료" 추가 — refill 이벤트가 지원 이벤트로 잘못 노출되던 문제
- UTC 기준 `toISOString().slice(0,10)` 대신 로컬 타임존 기준 `localDateString()` 헬퍼로 교체(상태 로그 날짜, 캘린더 오늘 표시, 백업/CSV 파일명)

**`docker-compose.yml`**
- API 컨테이너에 `TZ=Asia/Seoul` 환경변수 추가 — 한국 시간 자정~오전 9시 사이 `date.today()`가 UTC 기준으로 하루 전 날짜를 반환하던 문제 해결

## v1.1.0 — 메신저 알림 기능 개선 (Phase 7) (2026-07-15)

**채널 확장**
- 슬랙·디스코드 Incoming Webhook 알림 채널 추가(`backend/slack.py`, `backend/discord.py` 신설). 텔레그램과 동일하게 설정돼 있으면 전송, 없으면 스킵하는 독립 토글 구조이며 `backend/notify.py`가 `asyncio.gather`로 3채널 병렬 전송

**알림 내용 커스터마이즈**
- 설정 화면에 강점 요약(기본 ON)·갭 요약(기본 ON)·잡플래닛 평점(기본 OFF)·임직원 수(기본 OFF) 체크박스 추가, 4개 모두 끄면 기본 메시지만 전송
- `strengths`/`gaps` 등급 표기를 (강/중/약)·(상/중/하)로 다르게 쓰던 것을 (상/중/하)로 통일하고, `prompts.py`에 강점 등급 판정 기준 신규 추가

**채널별 포맷팅**
- 알림 재료(회사명/직무/점수/라벨/강점/갭/잡플래닛/임직원수)를 dict로 조립하고 `backend/notify_format.py`의 `build_message()` 공통 빌더가 텔레그램(HTML `<b>`)·슬랙(`*mrkdwn*`)·디스코드(`**markdown**`)별 굵게 문법만 주입해 재사용
- 분석 완료 메시지 레이아웃을 압축(헤더 한 줄 합침, 강점/갭 쉼표 나열)

**주간 지원 현황 요약 알림**
- `_weekly_summary_loop()` 백그라운드 태스크(새 스케줄러 의존성 없이 `asyncio.sleep` 기반)가 설정된 요일·시각(기본 월요일 09:00)에 신규 등록 건수·상태별 현황·방치된 항목(7일 이상 진행 없음)을 요약해 발송
- 설정 화면에 온/오프 토글 + 요일·시각 선택 UI 추가, "분석 완료 알림" 섹션과는 트리거 방식이 달라 별도 섹션으로 분리

**기타**
- 설정 페이지 체크박스가 세로로 쌓여 빈 공간이 커지던 CSS 버그 수정(`label` 전역 `flex-direction:column` 상속 문제)
- `.env.example`/README에 `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`/`SLACK_WEBHOOK_URL`/`DISCORD_WEBHOOK_URL` 및 "알림 설정" 섹션 신규 문서화

## v1.0.5 — README 사용 비용 표기 정정 (2026-07-14)

**`README.md`**
- "실제 사용 비용" 절 제목·문구를 "사용 비용 추정치"로 정정하고, 표의 금액이 각 Provider 콘솔의 실제 청구 내역이 아니라 `usage_tracker.py`의 공개 단가표 × 토큰 수로 계산한 추정치임을 명시하는 안내 문구 추가. 무료 티어 Gemini 키로 호출해도 usage_log에는 유료 단가 기준 비용이 그대로 계산·기록된다는 것을 확인한 뒤, "실측"이라는 표현이 과장이었음을 인지해 정정

## v1.0.4 — Gemini 429 오류 메시지 정확화 + 실제 사용 비용 실측 갱신 (2026-07-13)

**`backend/llm/gemini.py`**
- `_raise()`가 429/RESOURCE_EXHAUSTED 발생 시 실제 원인과 무관하게 항상 "무료 티어 요청 한도 초과"로 고정 출력하던 버그 수정 — 유료(prepay) 계정에서도 무료 티어 문구가 나가 혼선 발생. google-genai `APIError`가 `e.message`에 담고 있는 원본 메시지를 확인해, "prepay" 포함 시 선불 크레딧 소진 안내로, 그 외 429는 원본 메시지를 함께 노출하도록 수정

**`README.md`**
- "실제 사용 비용" 표 실측 갱신 — 공고 1건 분석(Claude/OpenAI/Gemini 기본 설정 실측치) + 적합도 재평가(refit) 표(OpenAI gpt-5 $0.0550, Gemini 3.5-flash $0.0595) 반영

**`docs/TODO.md`**
- 위 429 메시지 버그 수정 항목, OpenAI gpt-5 504 타임아웃 관찰 항목 추가

## v1.0.3 — Gemini 3.5 Flash / 3.1 Flash-Lite 단가 추가 (2026-07-13)

**`backend/usage_tracker.py`**
- `PRICING` dict에 `gemini-3.5-flash`(입력 $1.50 / 출력 $9.00), `gemini-3.1-flash-lite`(입력 $0.25 / 출력 $1.50) 단가 추가 — 유료 티어 Standard 기준, per 1M tokens. 두 모델이 이미 기본 모델로 설정돼 있었으나 단가 미등록으로 비용 계산이 누락되던 상태였음

## v1.0.2 — Gemini 기본 모델 갱신 + reasoning_effort 설정 반영 버그 수정 (2026-07-13)

**`backend/config.py`**
- Gemini 기본 모델을 Phase 2 실험 결론(Exp4, `docs/phase2_gemini_experiment.md`)에 맞춰 갱신 — Light `gemini-2.5-flash-lite`→`gemini-3.1-flash-lite`, High `gemini-2.5-flash`→`gemini-3.5-flash`. 이전 v0.16.x~v1.0.x는 실험 전 베이스라인이 그대로 남아있었음(프롬프트만 v7.4로 반영되고 모델 기본값은 누락)

**`backend/llm/openai.py`**
- `_reasoning_effort_kwarg()`가 런타임 오버라이드 없을 때 `config.py`의 `openai_reasoning_effort` 기본값을 보지 않고 하드코딩된 `"medium"`으로 fallback하던 버그 수정 — 죽어있던 `get_reasoning_effort()` 헬퍼(`config.py`)를 사용하도록 교체

**`README.md`, `CLAUDE.md`**
- Gemini 기본 모델 표기를 위 변경에 맞춰 갱신

## v1.0.1 — Gemini 429(요청 한도 초과) 처리 정확화 (2026-07-13)

**`backend/llm/gemini.py`**
- `_raise()`/`_is_retryable()`이 참조하던 `getattr(e, "status_code", None)` 수정 — google-genai `APIError`엔 `status_code` 속성이 없어(`code`가 맞음) 항상 `None`이 되는 죽은 코드였고, 지금까지는 문자열 매칭(`"RESOURCE_EXHAUSTED" in msg` 등)으로만 우연히 동작 중이었음
- 429도 재시도 대상에 포함(`_retry_plan()` 신설) — 분당 한도 초과는 20초 대기 후 1회만 재시도(일일 한도 초과라면 재시도해도 무의미하므로 오래 붙들지 않음), 503류는 기존대로 5초/10초 간격 최대 2회
- 재시도 로그를 "429(요청 한도 초과)"/"일시 오류"로 구분 표기, 최종 실패 메시지도 "Gemini 무료 티어 요청 한도(분당/일일)를 초과했습니다..."로 구체화

**`frontend/app.js`**
- `streamQA()`가 429/503 응답에서 백엔드가 보낸 `err.detail`을 읽지 않고 버린 뒤 "연결 실패 (HTTP 429)"로만 표시하던 버그 수정 — 이제 실제 안내 메시지가 채팅 버블에 그대로 표시됨

**`README.md`**
- 접속 안내 포트 오타 수정 (`http://localhost` → `http://localhost:8000`)
- 다크모드 기능 항목 추가
- Gemini RPM 자동 재시도 설명을 실제 동작(20초 대기 후 1회)에 맞게 수정

## v1.0.0 — Codex 리뷰 발견 3건 수정 (2026-07-13)

**`backend/scraper.py`**
- SSRF 방어 우회 가능성(DNS 리바인딩) 수정: `_assert_public_url()`이 DNS를 검증한 뒤 `client.stream()`이 별도로 다시 DNS를 조회하던 구조라, 검증과 연결 사이에 DNS 응답이 바뀌면 검증은 통과하고 실제로는 차단 대상 IP로 연결될 수 있었음
- `_resolve_public_address()`(검증에 사용한 IP 반환) + `_pin_to_ip()`(URL 호스트를 해당 IP로 교체)로 재구성해 검증·연결에 동일한 주소를 사용하도록 수정. Host 헤더와 TLS SNI(`extensions={"sni_hostname": ...}`)는 원래 호스트명으로 유지해 가상호스팅·인증서 검증 정상 동작

**`backend/llm/gemini.py`**
- `stream()`이 청크를 이미 출력한 뒤 재시도 가능한 오류가 발생하면 요청을 처음부터 다시 시작해 응답이 중복 출력되던 버그 수정
- `yielded_any` 플래그로 첫 청크 출력 이전 실패에만 재시도하도록 변경 (이후 실패는 즉시 에러 반환)

**`frontend/app.js`**
- 재분석/내보내기 드롭다운의 바깥 클릭 감지 리스너가 `{ once: true }`로 등록되어, 패널이 열린 상태에서 패널 내부를 클릭(항목 미선택)하면 리스너가 그대로 사라져 이후 바깥을 클릭해도 패널이 닫히지 않던 버그 수정
- `once` 옵션 제거, 바깥 클릭이 실제로 감지됐을 때만 리스너 제거하도록 변경

## v0.16.9 — refill/refit 지원 상태 로그 세분화 (2026-07-13)

**`backend/main.py`**
- `_append_status_log()` 신설: "지원 상태 로그" 섹션 끝에 오늘 날짜로 새 항목을 추가(섹션 번호 무관, 없으면 새로 생성)
- `refit_company()`(적합도만 재평가)가 지금까지 로그를 전혀 남기지 않던 문제 수정 — "적합도 재평가 완료" 항목 추가
- `_process_company()`의 "재분석 완료" / "분석 완료" 문구 판정을 `preserved_log_entries` truthy 여부가 아니라 `existing_slug` 존재 여부(refill 호출인지)로 변경 — 기존 로그가 없거나 파싱 실패 상태에서 refill해도 문구가 정확히 기록됨
- 결과적으로 신규 분석/전체 재분석(refill)/적합도만 재평가(refit) 세 가지가 로그에 각각 다른 문구로 구분 기록됨

**`frontend/app.js`**
- `EXCLUDED_LOG_LABELS`에 `'적합도 재평가 완료'` 추가 — 신규 분석/등록과 마찬가지로 순수 배경 분석 메타데이터로 취급해 타임라인에는 노출하지 않음 (상세페이지 로그 섹션에는 계속 기록됨)

## v0.16.8 — API 입력 크기/개수 제한 부족 수정 (2026-07-13)

**`backend/models.py`**
- `FromTextRequest.text` 100,000자, `QAMessage.text` 20,000자, `QARequest`/`MultiQARequest.question` 2,000자, `history` 40개, `MultiQARequest.slugs` 5개(프론트 비교 뷰의 기존 5개 제한과 동일)로 상한 추가

**`backend/main.py`**
- `_MAX_UPLOAD_FILES`(10개), `_MAX_PDF_BYTES`(30MB), `_MAX_IMAGE_BYTES`(15MB) 상수 추가
- `upload_profile()`(PDF)·`add_from_image()`(이미지)에 개수 초과 시 400, 크기 초과 시 413 검사 추가
- 상한선은 정상 사용의 정확한 한도를 추정한 값이 아니라, 실제 관측치(기존 공고 원문 최대 7.3KB 등) 대비 수배~수십 배 여유를 둔 안전판 — 정상 사용은 걸리지 않고 실수·이상 입력만 차단

**`backend/scraper.py`**
- `_safe_get()`을 스트리밍(`client.stream()` + `aiter_bytes()`) 방식으로 재작성해 응답을 받는 도중 `_MAX_RESPONSE_BYTES`(10MB) 초과 시 즉시 중단 (Content-Length가 없거나 거짓인 응답도 실제 수신 바이트 기준으로 차단)
- 재구성한 `httpx.Response`에 원본 `content-encoding`/`content-length` 헤더를 그대로 넘기면, 이미 압축 해제된 바이트를 다시 압축 해제하려다 실패하는(`DecodingError`) 회귀 버그를 발견해 함께 수정 (재구성 시 두 헤더 제거)
- curl로 Q&A/다중Q&A/from-text 각 제한 초과 시 422 확인, PDF·이미지 11개 업로드 시 400, 16MB 이미지 업로드 시 413 확인, 정상 범위 업로드·실제 원티드 URL 스크래핑 회귀 없음 확인

## v0.16.7 — Q&A 대화 히스토리 미유지 버그 수정 (2026-07-13)

**`backend/models.py`**
- `QAMessage`(role/text) 모델 추가, `QARequest`/`MultiQARequest`에 `history: list[QAMessage] = []` 필드 추가

**`backend/main.py`**
- 단일회사 Q&A(`/api/companies/{slug}/qa`)와 비교 Q&A(`/api/companies/qa`) 모두 매 요청을 독립 단일 메시지로만 LLM에 전달해, "그럼 연봉은?" 같은 후속 질문이 이전 대화 맥락 없이 처리되던 문제 수정
- `_build_qa_messages()` 신설: 히스토리를 user/assistant 교대 메시지로 구성하고 컨텍스트(후보자 프로필+회사 정보)는 첫 메시지에만 포함, 연속 동일 role은 하나로 병합해 역할 교대를 항상 보장

**`frontend/app.js`**
- `sendQA()`가 기존 `qaHistory[currentSlug]`를 요청에 함께 전송하도록 수정
- `sendCompareQA()`는 기존에 대화 히스토리를 아예 저장하지 않던 문제도 함께 발견 — 뷰 진입 시 초기화되는 메모리 내 `compareQaHistory` 배열 추가로 같은 방식 적용
- curl로 임의 암호코드를 1턴에 알려주고 2턴에 되묻는 시나리오로 히스토리 미포함 시(맥락 없음)/포함 시(정확히 기억) 차이를 직접 검증 완료

## v0.16.6 — slug/URL 저장형 XSS 방어 (2026-07-12)

**`frontend/app.js`**
- 회사명·slug에 단일 인용부호(`'`)가 포함되면 `onclick="navigate('detail','${slug}')"` 같은 이중 인용부호 HTML 속성 안의 단일 인용부호 JS 문자열을 깨고 임의 스크립트를 주입할 수 있던 저장형 XSS 수정
- `renderPinnedSection()`, `renderMainTable()`, 상세화면 status-select에서 inline `onclick`/`onchange`에 값을 직접 문자열로 삽입하던 방식을 `data-slug`/`data-action` 속성 + `#app` 위임 이벤트 리스너(`click`/`change`)로 전환 — 값이 단일 컨텍스트(HTML 속성)에만 들어가므로 기존 `escHtml()`만으로 안전
- 부수 발견: `renderTimelineList()`, `renderCalendar()`의 `onclick="navigate('detail', ${JSON.stringify(slug)})"`가 `JSON.stringify()`의 이중 인용부호 결과와 외부 HTML 속성(역시 이중 인용부호)이 충돌해 슬러그 내용과 무관하게 항상 파싱이 깨지던 기존 버그도 같은 방식(`data-slug`)으로 함께 수정 — 캘린더/타임라인 클릭 시 상세화면 이동이 정상 동작하게 됨
- `cal-chip`의 불필요한 `event.stopPropagation()` 제거 (부모 요소에 별도 클릭 핸들러 없음을 확인)
- jsdom으로 `evil'"</script><img src=x onerror=alert(1)>` 페이로드를 slug/회사명에 넣어 파싱 이탈 여부·각 클릭/변경 핸들러 호출 여부를 시뮬레이션 검증 완료

## v0.16.5 — URL 스크래핑 SSRF 방어 (2026-07-12)

**`scraper.py`**
- `_safe_get()` 신설: 요청 전 및 redirect마다 스킴(http/https만 허용)·호스트·DNS 목적지 검사, loopback/private/link-local/reserved/multicast 주소로의 요청 차단
- `fetch_url_text()`, `fetch_wanted_facts()`, `_fetch_wanted_company()`의 모든 외부 요청을 `_safe_get()`으로 교체
- `is_wanted_host()` 신설: `main.py`의 원티드 URL 검사를 부분 문자열 검사(`"wanted.co.kr" not in url`)에서 정확한 hostname 매칭으로 교체 (`evil.com/?x=wanted.co.kr` 등 우회 차단)
- dev 환경에서 내부 IP·file 스킴·클라우드 메타데이터 주소·도메인 위장 URL 차단 및 정상 원티드 동기화 동작 모두 검증

## v0.16.4 — 다중 삭제 시 백업 ZIP 파일명 충돌 수정 (2026-07-12)

**`_save_backup_zip`** (`backend/main.py`)
- 백업 파일명이 초 단위 타임스탬프만 사용해, 같은 초에 여러 회사를 삭제하면 뒤에 생성된 백업이 앞선 백업을 덮어써 삭제 직전 데이터가 사라지던 문제 수정
- 타임스탬프에 마이크로초를 추가해 파일명 충돌 방지
- dev 환경에서 동시 삭제 재현 테스트로 검증 완료 (충돌 없이 두 스냅샷 모두 보존)

## v0.16.3 — refill 전체 재분석 시 사용자 데이터 초기화 버그 수정 (2026-07-12)

**`_process_company`/`refill_company`** (`backend/main.py`)
- 전체 재분석(refill) 시 `status`/`pinned`/`tags`/`application_source`/`created_at`이 LLM 재추출 결과로 덮여 초기화되던 문제 수정 — 기존 frontmatter 값을 그대로 유지
- 본문 재조립 시 `## N. 지원 상태 로그` 섹션의 기존 날짜별 이력이 통째로 사라지던 문제 수정 — 기존 로그를 파싱해 새 항목 위에 이어붙임
- `prompts.py` 상단 docstring의 마크다운 섹션 번호 설명 오류 정정 (실제 코드와 불일치)
- dev 환경에서 refill 실행 후 보존 대상 필드·로그 이력 전부 검증 완료

## v0.16.2 — Gemini 프롬프트 v7.4 + 공용 스키마 앵커 제거 (2026-07-10)

**Gemini 전용 적합도 평가 프롬프트 v6 → v7.4** (`backend/prompts.py`)
- step 0 신설: 요건 테이블 전수 작성 강제 — "공고에 항목이 N개면 테이블 행도 N개"
- 🔲(불명확) 항목도 갭에 포함 — 채용 관점에서 불명확은 리스크
- step 5 신설: 주요 업무·팀 소개 섹션까지 갭 발굴 대상 확장 (✅ 판정 항목의 세부 범위 미경험도 별도 갭)
- step 6 재설계: 셀프체크를 3범주(①테이블 ❌·🔲 ②주요 업무 갭 ③비기술 갭) 순차 대조로 변경
- 심각도 "분류" 기준과 갭 "포함" 기준 분리 명시
- 체크리스트 점수: v7.4 = 31/39 (v7.5는 30/39로 롤백)

**공용 스키마 사실성 앵커 제거** (`backend/prompts.py`, 전 provider 공용)
- `revenue_status` 예시 `'2023년 매출 200억'` 제거 — 원문에 없는 연도를 출력에 주입하는 앵커 (Gemini 단독 테스트 3회 모두 재현 → 제거 후 0회)
- "원문 표현 그대로 기재, 원문에 없는 연도·출처 추가 금지" 지시 추가
- `strengths` 예시의 실제 회사명·기술명 익명화 (`[기술 A]`/`OO회사` 형식)

**적합도 리포트 이중 헤더 버그 수정** (`backend/main.py` 4곳)
- 모델이 출력한 `## 4. 적합도 리포트` 헤더 제거 시 `re.sub` 후 `.strip()` 순서라, 출력이 개행으로 시작하면 `^` 앵커가 빗나가 헤더 중복 출력 → strip을 먼저 적용

**검증 결과**
- 1단계(추출)·2단계(본문) Gemini light 단독 검증: 3사×3회 완전성·형식 합격
- Gemini refill 엔드투엔드 3사 합격: 연도 앵커 재발 0건, 무근거 매출 표현 0건, v7.4 템플릿 준수 (88/78/52점)
- 공용 프롬프트 변경 교차 검증: OpenAI 무결(원문 100% 보존), Claude는 haiku 고유 연도 날조 1건 관찰(프롬프트 무관, 기록만)

---

## v0.16.1 — Gemini 전용 프롬프트 + 적합도 평가 최적화 (2026-07-09)

**Gemini 전용 적합도 평가 프롬프트 (v5)**
- `EVALUATE_FIT_SYSTEM_GEMINI` 신규 추가 (`backend/prompts.py`)
  - 유사 기술·상위 카테고리로 대체 판정 금지 (step 1)
  - 비기술 요건(경력 연수·근무지·도메인) 별도 체크 스텝 (step 4)
  - 갭 완전성 지시: 심각도 무관 전수 보고
- `_evaluate_fit_system()` gemini 분기 추가 (`backend/main.py`)

**Gemini extract_structured 안정화**
- `temperature=0.3` 설정 (`backend/llm/gemini.py`): 갭 탐지 stochasticity 감소
- `location_check → gaps` 자동 브릿지 (`backend/main.py`, Gemini 전용)
  - location_check가 "조건부/미달"인데 gaps에 근무지 항목 없으면 자동 보정
  - Claude/OpenAI에는 미적용

**Gemini complete() 개선**
- Section 5 (종합 의견) 작성 지시 명시: `## 4. 적합도 리포트` ~ `## 5. 종합 의견` 전체 생성
- 모델 변경 로깅 dedup 처리

**프롬프트 튜닝 실험 결과 (NHN Cloud 기준)**
- v1(4/5, Judge B) → v2(2/5 퇴보) → v5+bridge(5/5 달성, 60점)
- 핵심 개선: G4 근무지 탐지율 16% → 100%, G2 Hadoop/ELK 안정화

---

## v0.15.0 — OpenAI 전용 프롬프트 분리 및 reasoning_effort 확장 (2026-07-07)

**OpenAI 전용 적합도 평가 프롬프트 신설**
- `EVALUATE_FIT_SYSTEM_OPENAI` 추가 (`backend/prompts.py`): OpenAI용 갭 판정 전용 시스템 프롬프트
  - `[근거 명시 원칙]`: ✅ 판정 시 이력서의 회사명·프로젝트명+기술명 출처 필수 명시 → 근거 없는 ✅ 남발 방지
  - ❌/🔲 판정 원칙 및 금지 규칙 OpenAI 특화 강화
- `EVALUATE_FIT_SYSTEM` 원복: 공유 프롬프트에서 [갭 판정 기준] 제거 — Claude는 원래부터 갭 판정 정확도가 높아 불필요
- `_evaluate_fit_system()` 헬퍼 추가 (`backend/main.py`): Provider(Claude/OpenAI)에 따라 자동으로 맞는 시스템 프롬프트 선택

**reasoning_effort 지원 범위 확장**
- `_reasoning_effort_kwarg()` 조건 단순화 (`backend/llm/openai.py`): `model.startswith("gpt-5")`로 변경
  - 기존: `gpt-5` 본체 + `gpt-5.x` 점 계열만 지원 (하이픈 계열 제외)
  - 변경: `gpt-5-mini`, `gpt-5-nano` 포함 — `high` effort에서 실제 추론 활성화 확인 (D-3 실험)
  - `low`/`medium` effort에서는 reasoning_tokens=0이나 파라미터 수용, `high`에서 추론 활성화

**실험 결과 요약 (Phase D LLM Judge)**
- Best 구성: Claude는 원본 프롬프트 유지, OpenAI는 `EVALUATE_FIT_SYSTEM_OPENAI` v6 채택
- 갭 판정 정확성은 프롬프트 기여가 크고, 근거 구체성·전략 실용성은 모델 능력 기여가 큼

---

## v0.14.0 — OpenAI 모델 기본값 업데이트 및 reasoning_effort 지원 (2026-07-06)

- **OpenAI 기본 모델 변경**: High=`gpt-5`, Light=`gpt-5-mini` (Phase 1 실험 결과 반영, 비용 -35%)
- **reasoning_effort 지원**: `gpt-5`/`gpt-5.x` 계열에 자동 적용, 기본값 `medium`
- **settings API 확장**: `openai_reasoning_effort` 필드 GET/PUT 지원
- **max_completion_tokens 자동 상향**: reasoning 모델에서 출력 공간 부족 방지 (extract: 16384, complete: 8192)
- **LLM 단가 업데이트**: gpt-5.x 전 계열 비용 추적 (`usage_tracker.py`)

---

## v0.13.1 — 적합도 평가 정확도 개선 (2026-07-06)

**적합도 평가 프롬프트 개선**
- **strengths 스키마 강화**: 각 항목을 특정 프로젝트·회사에서의 단일 경험으로 서술하도록 명시 — 서로 다른 회사/프로젝트 경험을 "멀티모달" 같은 통합 역량으로 묶는 오류 방지
- **다중 프로젝트 합산 금지 지시 추가**: EVALUATE_FIT_SYSTEM에 "통합 처리·단일 파이프라인 등으로 묶어 표현 금지, 각 프로젝트 개별 나열" 명시
- **잡플래닛 평점 평가 기준 추가**: 점수 산정 우선순위 5번에 잡플래닛 평점 항목 추가 (3.0 미만 감점, 2.5 미만 대폭 감점)
- **핵심 근거 작성 지침 강화**: 필수요건 미충족 항목 우선 포함 지시, 프로젝트 합산 금지 명시
- **어필 포인트 형식 변경**: 강점·경험 키워드 → 특정 프로젝트명·회사명 기반으로 서술하도록 변경
- **하이라이트 범위 확장**: "종합 의견 서술 중" → "종합 의견·핵심 근거·지원 전략 전반"으로 확대

**refit 자기참조 편향 수정**
- `refit_company`에서 `company_json`으로 기존 `strengths`·`gaps`·`fit_score`·`fit_label` 제외 — 이전 평가 결과가 다음 평가 입력으로 재활용되어 편향 발생하던 버그 수정

---

## v0.13.0 — 잡플래닛 안정성·마크다운 테이블 레이아웃·프롬프트 개선 (2026-07-06)

**잡플래닛 수집 안정성**
- **영문 괄호 제거**: `딥파인(DEEP.FINE)` 같은 `display_name`에서 괄호 내 영문을 제거 후 검색·매칭 (`jobplanet.py` `_normalize()` + `fetch_jobplanet_score()`)
- **refill 시 기존 점수 재사용**: `_process_company(existing_slug=...)` 호출 시 기존 `jobplanet_score`가 있으면 네이버 재검색 생략 (`main.py`)

**마크다운 테이블 레이아웃**
- **섹션 1·2 항목 열 고정**: JS로 렌더링 후 `h2` 텍스트 `1.`·`2.` 감지 → 다음 `<table>`에 `info-table` 클래스 부여 → `table-layout: fixed; 첫 열 130px`
- **충족 현황 테이블 열 고정**: `h3` 텍스트에 "충족 현황" 포함 시 → `fit-check-table` 클래스 → 항목 220px / 충족 여부 90px(가운데 정렬) / 근거 나머지

**프롬프트 개선**
- **`revenue_status` 스키마**: "확인됨"/"미확인" 단순 상태값 대신 실제 수치·설명 추출 (예: "2023년 매출 200억", "흑자 전환"). 구체적 정보 없으면 null
- **`stability` 안정성 판단 기준**: 최신(당해·전년도) 매출 수치가 명확할 때만 반영, 오래된 데이터는 제외
- **본문 템플릿**: `매출현황` 행 — 구체적 수치 없으면 생략 지시 추가
- **채용 절차 포맷**: `**채용 절차**\n서류전형 → ...` (줄바꿈 미적용) → `**채용 절차**: 서류전형 → ...` (한 줄 인라인) 으로 수정

---

## v0.12.0 — 다크모드·프롬프트 재설계·프로필 편집기 (2026-07-06)

**UI / UX**
- **CSS 변수 리팩토링**: 하드코딩된 색상 전체를 CSS custom properties로 교체 (다크모드 기반 작업)
- **다크모드**: `[data-theme="dark"]` 변수 오버라이드, 토글 버튼(🌙/☀️), `localStorage` 저장. highlight.js 테마도 연동
- **마크다운 split 에디터**: 편집 탭에서 좌측 textarea + 우측 실시간 미리보기. highlight.js 코드 하이라이트 적용
- **모바일 반응형**: 768px 브레이크포인트 기반 레이아웃 전환. 내보내기 드롭다운 모바일 오버플로우 수정
- **프로필 수동 편집 UI**: "직접 편집" 버튼으로 split 에디터 토글, `PUT /api/profile` 저장 (frontmatter 유지)
- **상태칩 크기 통일**: `.status-select` 패딩·폰트 사이즈를 `.status-chip`과 동일하게 조정

**프롬프트 재설계**
- **GENERATE_BODY 포맷 고정**: 3섹션 출력 형식 명시
  - 섹션 1 기본정보: 표(회사명·근무지·경력요건·고용형태·분야·연봉)
  - 섹션 2 회사 규모/안정성: 표(임직원·투자단계·누적투자금·매출·잡플래닛·안정성) + `> 📝` 판단근거
  - 섹션 3 공고내용: 기술스택 인라인코드 상단 배치, 주요업무/필수요건/우대요건/복리후생/채용절차
- **EVALUATE_FIT 재설계**: 점수 산정 우선순위 7항목 명시, 점수→라벨 매핑 테이블, fit_report_body 6섹션 포맷 확정
  - 자격요건 충족 현황 표 / 우대사항 충족 현황 표 / 직무 적합도 분석 표 / 종합 평가 / 평가 근거 / 지원 전략
- **benefits·hiring_process 필드 추가**: `CompanyFrontmatter`에 복리후생·채용절차 배열 필드 추가. 추출 스키마·마크다운 생성 반영
- **EXTRACT_PROFILE 개선**: `skills` 단일 배열 → `tech_skills`·`domains`·`soft_skills` 3분리. `domains`는 회사명이 아닌 프로젝트 내용 기반으로 판단하도록 명시. `summary` 필수 포함 항목(경력연수·주요직무·핵심기술·도메인) 가이드 구체화. 여러 파일 종합 판단 안내 추가
- **전체 시스템 프롬프트 할루시네이션 방지**: 채용공고·기업 정보·지원자 프로필에 명시된 내용만 사용하도록 모든 SYSTEM 프롬프트에 명시. 소스별로 맥락에 맞게 표현 분리

---

## v0.11.0 — 타임라인·캘린더 뷰·SSE 재연결 (2026-07-04)

**지원 현황 타임라인 + 캘린더**
- **`GET /api/companies/timeline`**: 상태 로그 파싱 → 전 회사 이력 반환. `_parse_status_log(body)` 헬퍼 추가 (FastAPI 경로 순서 주의: `/{slug}` 이전에 등록)
- **타임라인 뷰**: 월별 그룹, 상태 도트, 회사명·직무명·적합도·지원 상태 표시
- **캘린더 뷰**: 7컬럼 그리드, 날짜 셀에 2줄 칩(회사명 + 직무명), `+N` 더보기 표시
- **상태별 요약 카드**: 타임라인 상단에 지원 중·서류통과·면접·최종·탈락·보류 카운트
- **탭 전환**: 타임라인 / 캘린더 탭 전환, "종료 보기" 토글로 탈락·지원마감 포함/제외
- **필터링 기준**: `ACTIVE_STATUSES`(지원·서류통과·인터뷰·최종·보류) + `CLOSED_STATUSES`(탈락·지원마감)만 표시 — 분석 완료·미지원 제외. "분석 완료"·"등록" 로그 라벨도 제외
- **동일 날짜 중복 제거**: 같은 회사·날짜 중 가장 최신 상태 하나만 표시 (`seen` Set 기반)

**내비게이션**
- **URL 라우팅**: `/timeline` 경로 추가 — `viewToUrl()` / `parseUrl()` 업데이트
- **뒤로가기 버튼**: 타임라인 뷰에 `← 목록` 버튼, 대시보드 `<h2>` 옆에 `타임라인 →` 버튼 추가 (back-btn 스타일 통일)
- **네비게이션 바**: 타임라인 항목 제거 (대시보드 헤더 버튼으로 대체)

**SSE 재연결**
- **`streamQA(fetchFn, bubble)`**: fetch + consumeSSE를 최대 2회 재시도 (지수 백오프). 네트워크 오류 시 "재연결 중..." 메시지 표시. AbortError(사용자 이탈)는 별도 처리 불필요

---

## v0.10.0 — ZIP 백업·내보내기 드롭다운·프로필 아코디언 (2026-07-03)

**데이터 백업**
- **ZIP 내보내기**: `GET /api/export/zip` — 필수 4종(회사 분석·원문·프로필·평가 기준) 고정, PDF·비용 로그 선택 포함. 체크박스 UI
- **삭제 시 자동 백업**: 회사 삭제 직전 `data/backup/backup_YYYYMMDD_HHMMSS.zip` 저장, 최근 5개 롤링 유지

**UI 통합**
- **내보내기 드롭다운**: 설정 페이지 `내보내기 ▾` 버튼 하나로 ZIP·전체 CSV·프로필 MD 내보내기 통합. 기존 프로필 내보내기 버튼·📦 섹션 제거
- **프로필 업데이트 아코디언**: 프로필 미등록 시 펼침, 등록 후 접힘. 타이틀 클릭으로 토글

---

## v0.9.0 — 프로필 생성 개선·내보내기·연봉 평가 기준 (2026-07-03)

**프로필 생성 구조 개선**
- **2단계 분리**: tool use(구조화 필드 추출)와 complete(마크다운 본문 생성)을 분리. tool use의 장문 산문 생성 한계(`profile_body` 빈 문자열 반환)를 근본 해결
- **3소스 통합**: PDF 원문 + 구조화 추출 JSON + 추가 메모를 모두 본문 생성 프롬프트에 전달
- **5섹션 구성**: 기본 정보 / 경력 요약 / 주요 프로젝트 / 핵심 역량 / 추가 메모 요약
- **max_tokens 파라미터화**: `complete()` 메서드에 `max_tokens` 인자 추가 (기본 4096). 프로필 본문 생성은 8192 사용
- **잘림 감지 로그**: `stop_reason == max_tokens` 시 WARNING 출력

**프로필 UI 개선**
- **업로드 영역 카드 분리**: `📤 프로필 업데이트` 카드로 미리보기 영역과 시각적 구분
- **max_tokens 입력 필드**: 업로드 버튼 옆에 숫자 입력 (기본 8192, 1024 단위)
- **내보내기 버튼**: 섹션 h3 우측 고정. 프로필 없을 때 비활성, 등록 후 활성화. `GET /api/profile/export` 마크다운 다운로드
- **가이드 텍스트**: 자동 추출 항목(희망 근무지·연봉·경력 연수 등) 목록과 추가 설명란 안내

**적합도 평가 기준 개선**
- **연봉 평가 비대칭화**: 공고 연봉이 희망 최소 연봉 이상이면 가산, 미명시·미달은 감점 없음. 현실적으로 대부분의 공고가 연봉 미명시임을 반영

---

## v0.8.0 — 비교 테이블 개선·핀 필터 (2026-07-03)

**비교 테이블**
- **기술스택 칩 표시**: 콤마 텍스트 → 파란 pill 형태로 시각적 구분
- **강점/갭 스크롤**: max-height 160px + overflow-y scroll — 내용이 많아도 레이아웃 유지
- **잡플래닛 리뷰 수 병기**: 평점 옆에 `4.0 (810건)` 형태로 신뢰도 참고 가능
- **경력 요구 행 추가**: `experience_required` 필드 비교 가능
- **최고값 하이라이트**: 적합도·잡플래닛 평점 최고값 셀 녹색 배경 (`highlight-best`)
- **균등 열 너비**: `table-layout: fixed` 적용 — 내용 길이에 관계없이 열 폭 균등
- **비교 뷰 너비 확장**: `max-width: none`, `min-width: 800px` — 회사 수에 따라 자연스럽게 확장

**UI 개선**
- **핀 필터**: 대시보드 테이블 헤더 📌 클릭으로 즐겨찾기만 필터링 (`filterPinnedOnly` 토글)
- **버튼 레이아웃**: 비교 보기·선택 삭제 버튼을 필터 행에서 하단 행(`toolbar-sub`)으로 이동 — 필터 줄 레이아웃 안정화
- **프롬프트 개선**: 강점/갭 출력 형식 명시 — `(강) 항목명 - 근거 한 줄` 형태로 강도 표시가 항상 앞에 오도록

---

## v0.7.0 — 에러 처리 강화·CSV 내보내기 (2026-07-02)

**에러 처리**
- **스크래핑 오류 세분화**: `httpx.TimeoutException` / `HTTPStatusError` / 기타 네트워크 오류를 각각 구분해 사용자 친화적 메시지 반환
- **LLM API 오류 fallback**: `LLMAPIError` 공통 예외 클래스 추가 — 인증 실패(401)·rate limit(429)·서버 오류(503) 별도 처리. Anthropic·OpenAI 모든 메서드 적용
- **PDF 추출 실패 처리**: `PDFExtractError` — 암호화·손상 PDF 열기 실패 시 422 + 안내 메시지 (기존: 500 오류)

**기능 추가**
- **CSV 내보내기**: `GET /api/companies/export/csv` 엔드포인트. 대시보드 `↓ CSV` 버튼으로 전체 회사 데이터 다운로드. UTF-8 BOM 포함 (Excel 한글 호환). 리스트 필드(`tech_stack`, `strengths`, `gaps` 등)는 ` | ` 구분

**UI**
- **대시보드 툴바 레이아웃**: 제목 좌측 고정, 필터/정렬은 우측 상단 행, `탈락 보기`·`↓ CSV`는 우측 하단 행으로 분리

---

## v0.6.0 — 보안 강화·안정성 개선·slug 구조 변경 (2026-07-02)

**보안**
- **JWT 인증**: 로그인 응답을 JWT 토큰으로 변경 (PyJWT). 30일 만료, 서버 재시작 후에도 유효
- **Path traversal 방어**: slug 기반 경로를 `_safe_company_path()`로 검증 — `../` 탈출 차단
- **PDF 파일명 sanitization**: `Path(filename).name`으로 디렉토리 컴포넌트 제거
- **DOMPurify XSS 방어**: LLM 출력 HTML 삽입 시 `DOMPurify.sanitize()` 적용
- **편집 폼 필드 제한**: `fit_score`·`fit_label` PUT API에서 수정 불가 처리

**기능 개선**
- **slug 구조 변경**: `{회사명}__{직무명}` 형식으로 통일 — 같은 회사 다른 포지션 충돌 방지. 기존 파일 일괄 마이그레이션
- **파이프라인 타임아웃**: `from-url`·`from-text`·`from-image` 120초 초과 시 504 응답
- **진행 표시 UI**: 회사 추가 중 프로그레스 바 + 단계별 메시지 + 경과 시간 표시
- **Q&A 스트리밍 토큰 집계**: 스트림 완료 후 usage 기록 (Anthropic `get_final_message()` / OpenAI `include_usage`)
- **사용 이력 스크롤**: 최대 높이 고정, 데이터가 적으면 자동 축소, 헤더 sticky
- **누적 비용 표시**: usage 합계가 표시 항목과 불일치하던 문제 수정 — "누적 N건" 안내 추가

**안정성**
- **`list_companies()` 캐시**: 디렉토리 mtime 기반 캐시 — 변경 없으면 파일 재읽기 생략
- **SSE dangling reader 수정**: `navigate()`·`popstate` 시 활성 SSE reader `cancel()` 처리
- **AudioContext 싱글톤**: toast 호출마다 새 인스턴스 생성 → 전역 재사용
- **slug URL 인코딩**: API 호출 경로에 `encodeURIComponent(currentSlug)` 일괄 적용

**UI 추가**
- **Q&A 탭 회사 헤더**: Q&A 탭 진입 시 상단에 회사명·포지션명 표시
- **적합도 호버 패널**: Q&A 탭 우측 `📊 적합도 보기` 버튼 호버 시 패널 표시 — 적합도 점수·요구 스킬·강점·약점. JS 기반 hover 유지로 패널 내 스크롤 가능
- **상태 변경 자동 핀/언핀**: "지원" 상태로 변경 시 자동 핀, "미지원·탈락·보류·지원마감"으로 변경 시 자동 언핀

---

## v0.5.0 — 즐겨찾기·이미지입력·비용추적·UI개선 (2026-07-01)

**기능 추가**
- **이미지 업로드 공고 추가**: 스크린샷 여러 장 업로드 → OCR → 분석. 서버에서 1568px 자동 다운샘플링 (Pillow)
- **즐겨찾기(핀)**: 대시보드 상단 카드 섹션. `pinned` frontmatter 필드, `/pin` 토글 엔드포인트
- **탈락 공고 숨기기**: 탈락·지원마감 기본 숨김, "탈락 보기" 토글, `localStorage` 상태 유지
- **LLM 비용 추적**: `usage_tracker.py` — JSONL 로그 + 모델별 단가. 설정 화면에서 사용 이력 조회
- **브라우저 히스토리**: History API(`pushState`/`replaceState`)로 뒤로가기·앞으로가기·URL 직접 접근 지원
- **스크래핑 안내**: 새 회사 추가 탭 위에 원티드·리멤버(URL) vs 사람인·잡코리아(텍스트/이미지) 구분 안내

**UI 개선**
- 새 회사 추가: "텍스트 붙여넣기" + "직접 입력" 탭 통합 → "텍스트 입력" (회사명·직무명 필수 입력, 텍스트 없으면 수동 저장)
- 편집 폼: 저장 버튼 상단 배치, 섹션 분리(기본정보/공고URL/회사정보/태그/내용)
- 브랜드명(`display_name`) UI 제거 → 회사명 하나로 통일 (백엔드 필드는 유지)
- 적합도 점수·라벨 편집 제거 → LLM 전용, 지원 상태만 수동 편집 가능

---

## v0.4.0 — 필터링·보안·커스텀 평가 기준 (2026-06-28)

**기능 추가**
- **커스텀 평가 기준**: 설정 페이지에서 자유 텍스트로 평가 기준 입력 → 적합도 평가 LLM 프롬프트에 자동 주입 (`data/eval_criteria.md` 저장)
- **리멤버 커리어 스크래핑**: `career.rememberapp.co.kr` URL 자동 파싱 (`__NEXT_DATA__` JSON)
- **대시보드 복합 필터**: 지원 상태·적합도 점수·검색어·정렬 동시 적용 (`applyFilters()`)
- **지원마감 상태 추가**: `status` 8번째 옵션
- **상세 페이지 상태 드롭다운**: 목록뿐 아니라 상세 페이지에서도 인라인 상태 변경 가능
- **공고 원문 링크 강조**: 배지 스타일로 가시성 개선
- **URL 중복 감지**: 동일 URL 재등록 시 409 + 기존 항목으로 자동 리다이렉트

**버그 수정 / 안정화**
- Q&A 한국어 IME 중복 입력 버그 (`e.isComposing` 체크)
- SSE 오류 전파 (`_make_sse()` try-except → `error` 이벤트)
- `refill` 재분석 시 새 파일 생성 버그 (`existing_slug` 파라미터)
- Claude thinking 블록 파싱 오류 (`hasattr(block, "text")` 체크)
- LLM 클라이언트 싱글톤 캐시 (매 요청마다 재생성 방지)
- XSS 방어: `escHtml()` · `safeHref()` 헬퍼 전면 적용
- 일괄 삭제 `Promise.allSettled` (부분 실패 피드백)

---

## v0.3.0 — UX 개선 + Docker MSA (2026-06-19)

- **원문 저장**: 회사 추가 시 `{slug}.raw.txt`로 원문 공고 텍스트 보관 → refill 재분석 품질 개선
- **일괄 삭제**: 대시보드 목록에서 체크박스 선택 후 일괄 삭제 지원
- **인라인 상태 변경**: 목록에서 지원 상태를 드롭다운으로 즉시 변경
- **Docker MSA**: 단일 컨테이너 → nginx(프론트 서빙) + api(백엔드) 분리
- **FastAPI lifespan 마이그레이션**: deprecated `on_event` 제거
- **Dockerfile**: 불필요한 `libpango` 의존성 제거

---

## v0.2.0 — 안정화 및 기능 보완 (2026-06-18)

- **Wanted 스크래퍼 수정**: `pageProps.job` → `pageProps.initialData` 구조 변경 대응 (직무명 오추출 버그 수정)
- **잡플래닛 수집 개선**: DuckDuckGo → Naver `site:jobplanet.co.kr` 쿼리로 전환 (소규모 회사도 검색 가능, DuckDuckGo rate limit 우회)
- **회사명 오탐 방지**: prefix 기반 유사도 매칭 (`_match_score`) 도입
- **새 필드 추가**: `jobplanet_review_count`, `salary_min`, `salary_max`, `salary_note`, `application_source`
- **LLM 스키마**: `jobplanet_score` 추출 제거 (별도 스크래핑으로 분리), 연봉 필드 추가
- **저장소**: `exclude_none=True` (null 필드 미저장), 원자적 파일 쓰기(`os.replace`)
- **로깅**: `main.py` 단계별 로그 (`[1/4] ~ [4/4]`), `storage.py` 파싱 실패 경고
- **섹션 번호 충돌 수정**: LLM은 1~3 생성, `main.py`가 4(적합도)/5(로그) 추가
- **외부 접근**: `host=127.0.0.1` → `host=0.0.0.0`으로 변경

---

## v0.1.0 — 초기 구현

- FastAPI 백엔드 + Vanilla JS SPA (빌드 없음)
- LLM 추상화 레이어 (Claude / OpenAI, Lightweight / High 티어)
- PDF 이력서·포트폴리오 업로드 → High 티어 LLM으로 프로필 추출
- URL / 텍스트 붙여넣기 / 수동 입력으로 회사 추가
- Wanted `__NEXT_DATA__` JSON 파싱 (JS 렌더링 없이 스크래핑)
- 잡플래닛 평점 자동 수집 (검색 엔진 스니펫 파싱)
- 후보자 프로필 기반 적합도 평가 (0~100점, 강점/갭)
- Q&A 스트리밍 (단일/다중 회사)
- 비교 뷰 (사이드바이사이드 테이블)
- Docker Compose 배포 환경
