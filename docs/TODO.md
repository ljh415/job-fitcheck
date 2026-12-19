# TODO — Job FitCheck 개발 계획

> 상태: ✅ 완료 · 🔧 진행중 · ⬜ 예정 · 💡 아이디어

---

## Phase 0 — 초기 세팅 (완료)

- ✅ 프로젝트 구조 설계 및 디렉토리 생성
- ✅ FastAPI 백엔드 + 모든 API 엔드포인트
- ✅ LLM 추상화 레이어 (Claude / OpenAI 전환 지원)
- ✅ 작업별 모델 티어 전략 (Lightweight / High)
- ✅ 마크다운 파일 기반 저장소 (python-frontmatter)
- ✅ URL 스크래핑 (Wanted `__NEXT_DATA__` 파싱 포함)
- ✅ PDF 텍스트 추출 (pdfplumber)
- ✅ 후보자 프로필 PDF 업로드 → LLM 자동 추출
- ✅ 적합도 평가 (이력서 vs 공고 비교, 0~100점)
- ✅ Q&A 채팅 (단일 / 다중 회사, SSE 스트리밍)
- ✅ Vanilla JS SPA 프론트엔드 (5개 뷰)
- ✅ Docker / Docker Compose 설정
- ✅ 잡플래닛 평점 자동 수집 (Naver/DuckDuckGo 스크래핑)
- ✅ 텔레그램 알림 (분석 완료 시 푸시)
- ✅ 토스트 알림 + 완료음 (Web Audio API)
- ✅ Q&A 대화 기록 localStorage 영구 저장
- ✅ 프롬프트 캐싱 (Q&A 컨텍스트 — Anthropic Haiku/Sonnet)
- ✅ nginx 프록시 타임아웃 설정 (300s — LLM 처리 시간 대응)
- ✅ README, TODO 작성
- ✅ Wanted 기업 정보 자동 수집 (임직원 수·매출·평균연봉·상장구분 — company 페이지 dehydrateState 파싱)
- ✅ 원티드 동기화 버튼 (편집 폼 source_url → `/sync-wanted` 엔드포인트) — 2026-11-08 `feat/eval-followup`에서 제거, 재분석(`refill`)이 사이트에서 공고·회사 정보를 다시 받도록 편입
- ✅ 상세 페이지 기업 현황 행 (investment_stage, revenue_status, jobplanet_score, 공고 원문 링크)
- ✅ 대시보드 목록 공고 원문 링크 (source_url 있는 회사)
- ✅ JS 렌더링 감지 버그 수정 (전체 HTML 길이 → 추출 본문 길이 기준)

---

## Phase 1 — POC 검증 (완료)

- ✅ API 키 설정 후 첫 end-to-end 테스트
  - ✅ 이력서 PDF 업로드 → 프로필 생성 확인
  - ✅ 텍스트 붙여넣기 → 회사 추출 + 적합도 평가 확인
  - ✅ Wanted URL 입력 → 스크래핑 + 분석 확인
  - ✅ Q&A 스트리밍 응답 확인
- ✅ Claude / OpenAI 전환 테스트 (동일 공고 결과 비교) — 프롬프트 튜닝 완료 후 진행
- ✅ 프롬프트 품질 검토 및 튜닝
  - ✅ 추출 누락 필드 보완 — `benefits`·`hiring_process` 필드 추가
  - ✅ 적합도 평가 기준 세분화 — 사용자 커스텀 기준 자유 입력 지원 (`/api/eval-criteria`)
  - ✅ GENERATE_BODY 출력 포맷 고정 — 3섹션 형식 명시 (기본정보 표·안정성 표+판단근거·공고내용 인라인코드)
  - ✅ EVALUATE_FIT 재설계 — 점수 우선순위 7항목(잡플래닛 평점 추가), 라벨 기준 테이블, fit_report_body 6섹션 포맷
  - ✅ EVALUATE_FIT strengths 스키마 강화 — 특정 프로젝트·회사 단일 경험으로 서술, 다중 프로젝트 합산 금지
  - ✅ EVALUATE_FIT 할루시네이션 방지 강화 — 경험 합산 금지("통합 처리·단일 파이프라인" 표현 금지), 각 프로젝트 개별 나열
  - ✅ EVALUATE_FIT 핵심 근거 지침 — 필수요건 미충족 항목을 커스텀 기준보다 우선하여 반드시 포함
  - ✅ EXTRACT_PROFILE 프롬프트 튜닝 — skills 3분리(tech_skills·domains·soft_skills), summary 가이드 구체화, 다중 파일 안내
  - ✅ GENERATE_PROFILE_BODY 프롬프트 튜닝 — 할루시네이션 방지 강화
  - ✅ Q&A 프롬프트 튜닝 — 현행 유지 (충분함)
  - ✅ 전체 시스템 프롬프트 할루시네이션 방지 통일
  - ✅ revenue_status 스키마 개선 — 실제 수치·설명 추출, 단순 확인만 가능하면 null
  - ✅ stability 판단 기준 — 최신(당해·전년도) 매출 데이터만 반영
- ✅ 에러 케이스 처리
  - ✅ 스크래핑 실패 시 안내 메시지 — httpx 예외 세분화 (TimeoutException / HTTPStatusError / 기타)
  - ✅ LLM API 오류 시 fallback 응답 — `LLMAPIError` 공통 예외 (인증·rate limit·서버 오류 → 사용자 친화적 메시지)
  - ✅ PDF 텍스트 추출 실패 케이스 — `PDFExtractError` (암호화·손상 PDF → 422 + 안내 메시지)

---

## Phase 2 — 기능 보완

### 스크래핑 확장
- ✅ 리멤버 커리어 지원 — `__NEXT_DATA__` JSON 파싱 (JS 렌더링 불필요)
- ✅ 이미지 업로드 지원 — 스크린샷 여러 장 → OCR → 분석 (사람인·잡코리아 등 JS 렌더링 사이트 대응)
- 💡 잡코리아·사람인 Playwright 지원 — 보류 (이미지 업로드로 대체 가능)

### 데이터 관리
- ✅ 대시보드 상태 + 적합도 점수 필터링 (검색·상태·점수·정렬 통합 `applyFilters()`)
- ✅ 지원 상태 변경 시 `지원 상태 로그` 섹션에 날짜 자동 기록
- ✅ 지원마감 상태 추가 (`status` Literal + UI 드롭다운)
- ✅ URL 중복 감지 → 409 응답 + 기존 항목으로 자동 리다이렉트
- ✅ 회사 데이터 CSV 내보내기 — 대시보드 `CSV` 버튼, `/api/companies/export/csv` 엔드포인트 (UTF-8 BOM, Excel 호환)
- ✅ 전체 데이터 백업 (zip 다운로드) — `GET /api/export/zip` (include_pdf·include_log 선택), 삭제 시 `data/backup/backup_YYYYMMDD_HHMMSS.zip` 자동 백업 (최근 5개 롤링)
- ✅ 내보내기 드롭다운 UI — 설정 페이지 `내보내기 ▾` 버튼으로 ZIP·전체 CSV·프로필 MD 통합

### 프로필 관리
- ✅ PDF 드래그&드롭 업로드 — 드롭존 UI, 복수 파일 지원
- ✅ 추가 설명 입력란 — 이력서에 없는 희망 조건·비공식 이력 입력 (localStorage 영속)
- ✅ 프로필 본문 생성 개선 — tool use(구조화)와 complete(산문)을 2단계로 분리, 3소스(PDF+추출JSON+메모) 통합
- ✅ 프로필 내보내기 — `GET /api/profile/export`, 내보내기 드롭다운에 통합 (프로필 없을 때 비활성)
- ✅ max_tokens 입력 UI — 업로드 영역에 숫자 필드(기본 8192), 잘림 감지 WARNING 로그
- ✅ 업로드 영역 카드 분리 + 아코디언 — `📤 프로필 업데이트` 카드, 프로필 없을 때 펼침·있을 때 접힘
- ✅ 자동 추출 항목 가이드 텍스트 — 희망 근무지·연봉 등 미기재 시 추가 설명란 안내
- ✅ 프로필 수동 편집 UI 개선 — 마크다운 split 에디터 (직접 편집 버튼 + 실시간 미리보기)

### 적합도 평가
- ✅ 커스텀 평가 기준 입력 — 설정 페이지에서 자유 텍스트 입력, LLM 프롬프트에 자동 주입 (`data/eval_criteria.md`)
- ✅ 연봉 평가 기준 비대칭화 — 공고 연봉이 희망 이상이면 가산, 미명시·미달은 감점 없음

---

## Phase 3 — UX / UI 개선

- ✅ 회사 추가 시 진행 단계 실시간 표시 — 프로그레스 바 + 단계별 메시지 + 경과 시간 표시 (120초 타임아웃 연동)
- ✅ 드래그&드롭 PDF 업로드 — 프로필 업로드 드롭존 UI
- ✅ CSS 변수 리팩토링 — 하드코딩된 색상 전체를 CSS custom properties로 교체 (다크모드 선행 작업)
- ✅ 다크모드 — CSS 변수 기반 테마 전환 + 토글 버튼 + localStorage 저장
- ✅ 모바일 반응형 UI
- ✅ 마크다운 편집기 개선 (코드 하이라이트, 미리보기 split)
- ✅ 즐겨찾기(핀) 카드뷰 — 대시보드 상단 핀된 회사 카드 섹션
- ✅ 상태 변경 자동 핀/언핀 — "지원" 시 자동 핀, "미지원·탈락·보류·지원마감" 시 자동 언핀
- ✅ Q&A 탭 회사 헤더 + 적합도 호버 패널 — 점수·요구 스킬·강점·약점, JS hover로 스크롤 가능
- ✅ 탈락 공고 숨기기 — 탈락·지원마감 기본 숨김, 토글로 하단 표시
- ✅ 브라우저 히스토리 — 뒤로가기·앞으로가기·URL 직접 접근 (History API)
- ✅ LLM 비용 추적 — 설정 화면 사용 이력, 작업별 토큰·비용 표시
- ✅ 핀 필터 — 대시보드 테이블 헤더 핀 아이콘 클릭으로 즐겨찾기만 표시
- ✅ 대시보드 버튼 레이아웃 — 비교 보기·선택 삭제를 toolbar-sub(하단 행)로 이동
- ✅ 비교 테이블 개선 — 최고값 녹색 하이라이트, 기술스택 칩, 강점/갭 스크롤, 잡플래닛 리뷰 수 병기, 경력 요구 행 추가, 균등 열 너비, 비교 뷰 max-width 해제

---

## Phase 4 — 고급 기능

- ✅ 지원 현황 타임라인 + 캘린더 뷰 (탭 전환, 상태 로그 파싱, 월별 그룹/달력 그리드)
- ⬜ 캘린더 일정 연동 — 마감일·면접 날짜 필드 추가 + "구글 캘린더에 추가" URL 버튼 (OAuth 불필요, URL 파라미터 방식)
- ⬜ 회사별 메모 / 연락처 관리 (담당 HR, 레퍼럴 등)
- ⬜ provider/모델별 평균 비용 요약 — `usage_log.jsonl`의 `operation`(공고 추출/본문 생성/적합도 평가 등)·`model`을 집계해 "공고 한 건 분석 평균 비용", "프로필 생성 평균 비용"을 provider·모델별로 계산해 설정 화면 사용 이력에 표시. 개별 공고에 로그를 연결하는 필드는 없으므로 등록 건수 기준 나눗셈으로 근사
- ✅ 국민연금 사업장 데이터 표시 — 상세 화면에서 가입자·월별 입퇴사를 출처·기준월과 함께 표시 (v1.12.0)
- ✅ 회사 주소 컬럼·공고 표시, 이름으로 연결된 etc 공고의 정식명 조회 (v1.12.5)
- ⬜ 회사 행에 안정성(`stability`) 저장해 연결된 공고에 채우기 — 다음 핫픽스, 계획은 `docs/company-pension-data/PLAN.md`(git 미추적)

---

## Phase 5 — Gemini 프롬프트 범용화 (진행중)

> 상세: `docs/phase2_gemini_experiment.md`

- ✅ Phase 2 실험 인프라 — `scripts/run_gemini_exp.py` (모델 조합 4종, LLM Judge 옵션)
- ✅ v5 오버피팅 진단 — NHN 단일 케이스에 과적합 확인 (모델 무관, 케이스 문제)
- ✅ 모델 등급 매핑 — Gemini 3.5 Flash ≈ Sonnet급, 3.1 Flash-Lite ≈ Haiku급 (기준 조합 확정)
- ✅ v6 실험 (n=3 × 3케이스) — 심각도 하드 규칙은 유효(다키 Δ17→13), 필수/우대 강조가 비요건 갭 누락 유발(NHN 3/5→2/5 악화)
- ✅ v7 튜닝·회귀 검증 — v7.4 채택 (체크리스트 31/39, v7.5는 30/39로 롤백), v0.16.2 커밋
- ✅ 단계별 파이프라인 검증 — 1단계(추출)·2단계(본문) 단독 테스트, 공용 스키마 사실성 앵커 2건 발견·제거 (`test_extract_gemini.py`, `test_body_gemini.py`)
- ✅ refill 엔드투엔드 + 교차 provider 검증 — Gemini 3사 합격(88/78/52), OpenAI 무결, Claude 프롬프트 회귀 없음
- ✅ main 승격 + prod 재빌드 (2026-07-10, merge 50c40ee) — Phase 5 완료

---

## Phase 6 — v1.0.0 사전 코드/프롬프트 리뷰 (완료, 2026-07-13 v1.0.0 태깅)

> Codex 코드/프롬프트 리뷰(`review_w_codex.md`) 반영, `fix/extra-section-placeholder` 브랜치

- ✅ 프로필 추출 시 추가 메모 placeholder 미치환 버그 수정 (4805088)
- ✅ 자격요건/우대사항 표기 기준(✅❌🔲) provider 간 불일치 해소 (20b85fd)
- ✅ 프로필 summary 필드 할루시네이션 방지 지시 강화 (1194510)
- ✅ 외부 입력 신뢰 경계 — `TRUST_BOUNDARY_NOTICE` 8개 시스템 프롬프트에 추가 (ec168e1)
- ✅ 사용자 지정 평가 기준 권한 경계 — `CUSTOM_CRITERIA_BOUNDARY_NOTICE` 추가 (0182769)
- ✅ 태그 탈출 이스케이프(`escape_tag_chars`) + 원티드/리멤버 리치텍스트 HTML 정제(`_clean_rich_text`) (58595d9)
- ✅ prompts.py 상단 docstring 섹션 번호 설명 오류 수정
- ✅ injection 방어 회귀 테스트 (실제 LLM 호출로 확인)
- ✅ `review_w_codex.md` ① refill 전체 재분석 시 사용자 관리 필드(상태/핀/태그/지원경로/생성일) + 지원 상태 로그 이력 초기화 버그 수정
- ✅ `review_w_codex.md` ② 다중 삭제 시 백업 ZIP 파일명 충돌(초 단위 → 마이크로초) 수정
- ✅ `review_w_codex.md` ③ URL 스크래핑 SSRF 방어 (스킴/호스트/DNS 검사 + redirect 재검사)
- ✅ `review_w_codex.md` ④ slug/URL 저장형 XSS 방어 (inline onclick → data-속성 + 이벤트 위임 전환, 캘린더/타임라인 JSON.stringify 파싱 버그도 함께 수정)
- ✅ `review_w_codex.md` ⑤ Q&A 대화 히스토리가 LLM 호출에 전달 안 되던 버그 수정 (단일/비교 Q&A 모두, 임의 암호코드로 멀티턴 기억 여부 검증)
- ✅ `review_w_codex.md` ⑥ API 입력 크기/개수 제한 부족 (텍스트/Q&A/PDF/이미지/URL 응답 크기 상한 추가, `_safe_get()` 재구성 시 헤더 이중 디코딩 회귀 버그도 함께 수정)
- ✅ refill/refit 지원 상태 로그 세분화 — `_append_status_log()` 신설(섹션 없으면 새로 생성), `refit_company()`(적합도만 재평가)가 로그를 남기지 않던 문제 수정, 로그 문구 판정을 `preserved_log_entries` 존재 여부가 아닌 `existing_slug`(refill 호출 여부) 기준으로 변경
- ✅ v1.0.0 승격 전 전수 코드 리뷰 (Claude 직접 리뷰, `fix/extra-section-placeholder` 브랜치 전체 diff 대상) — 문제 없음, main에 fast-forward 병합
- ✅ Codex CLI 리뷰(main 24개 커밋 전체 diff 대상) 발견 3건 수정 — SSRF 방어 DNS 리바인딩 우회 가능성(`scraper.py`), Gemini 스트림 재시도 시 응답 중복 출력(`llm/gemini.py`), 드롭다운 바깥 클릭 리스너가 내부 클릭 시 사라지는 버그(`app.js`, 재분석/내보내기 드롭다운 2곳)

---

## Phase 7 — 메신저 알림 기능 개선 (계획 확정, 미착수)

> 브레인스토밍 결론. 순서: 1(채널) → 2·3(내용/포맷) → 4(신규 트리거)

1. ✅ 채널 확장 — 슬랙·디스코드 Incoming Webhook 추가. `backend/telegram.py`의 "설정돼 있으면 전송, 없으면 스킵" 패턴을 그대로 따라 각 채널을 독립 토글로 구성(동시에 여러 채널 활성화 가능). 이메일·카카오톡은 제외(이메일은 공고 건수 대비 채널 무게감이 과함, 카카오톡은 개인용으론 진입장벽 높음). 1차는 채널별 문법 구분 없이 플레인 텍스트로 통일해서 빠르게 붙임(`backend/slack.py`, `backend/discord.py` 신설, `backend/notify.py`에서 `asyncio.gather`로 병렬 전송)
2. ✅ 분석 완료 알림 내용 보강 — 회사명·직무·점수·라벨(고정 노출)에 아래 항목을 설정에서 체크박스로 켜고 끌 수 있게 추가. 4개 모두 끄면 기존 심플 메시지로 폴백
   - 강점 요약(기본 ON) / 갭 요약(기본 ON) — `strengths`/`gaps`에서 상위 1~2개를 "👍 강점"/"👎 갭" 섹션으로 묶고 각 항목은 근거 설명을 뺀 제목만 "• " 불릿으로 표시(줄글로 이어붙이면 가독성이 떨어져 섹션+불릿 구조로 변경)
   - 잡플래닛 평점(기본 OFF), 임직원 수(기본 OFF, LLM 판단이 아닌 원문 추출값이라 안정성 평가보다 신뢰도 높음)
   - 제외 확정: 연봉 조건(원본 데이터 자체가 드묾), 안정성 평가(LLM 판단이라 신뢰도 이슈), 위치 조건(공고에서 바로 보이는 정보라 중복)
   - 부수 변경: `strengths`/`gaps` 등급 표기를 (강)·(중)·(약) / (상)·(중)·(하)로 서로 다르게 쓰던 것을 (상)·(중)·(하)로 통일하고, `prompts.py`에 강점 등급 판정 기준([강점 등급 기준] 섹션)을 갭과 동일한 논리(필수요건=상, 우대사항=중/하)로 신규 추가
   - 검증: 실제 로그인 흐름으로 `GET`/`PUT /api/settings` 라운드트립 확인 + 텍스트 붙여넣기로 실제 회사 분석 실행해 강화된 알림이 슬랙/디스코드/텔레그램에 정상 도착하는 것까지 확인
3. ✅ 채널별 포맷팅 커스터마이즈 — 알림 "재료"(회사명/직무/점수/라벨/강점/갭/잡플래닛/임직원수)를 `main.py`에서 dict로 조립하고, `backend/notify_format.py`의 `build_message(materials, bold)` 공통 빌더 하나를 텔레그램(`<b>` + `parse_mode=HTML`)·슬랙(`*굵게*`)·디스코드(`**굵게**`)가 각자 다른 `bold` 함수만 주입해서 재사용. `notify.py`는 여전히 순수 fan-out(`asyncio.gather`)만 담당
   - 검증: 실제 컨테이너 안에서 `notify.send_notification(materials)`를 직접 호출해 3채널 실제 전송, 텔레그램 굵게/슬랙 굵게/디스코드 굵게 정상 렌더링 확인
4. ✅ 주간 지원 현황 요약 알림 (신규 트리거, 즉시 발송이 아닌 주기 알림) — `main.py`에 `_weekly_summary_loop()` 백그라운드 태스크 추가(`lifespan`에서 시작, 설정된 요일·시각에 실행). `_build_weekly_summary_materials()`가 이번 주(월~오늘) 신규 등록 건수·현재 상태별 개수·방치된 항목(활성 상태 회사 중 상태 로그 마지막 갱신일로부터 7일 이상 경과)을 집계해 `kind: "weekly_summary"` 재료로 조립, `notify_format.py`의 `build_message()`가 `kind`로 분기해 렌더링(텔레그램/슬랙/디스코드 서식 재사용). 설정 화면에 온/오프 체크박스(`notify_weekly_summary`, 기본 OFF) + 요일·시각 선택 UI(`weekly_summary_weekday`/`weekly_summary_time`, 기본 월요일 09:00) 추가, 별도 "📅 주간 지원 현황 요약 알림" 섹션으로 분리(분석완료 알림 내용 섹션과 트리거 방식이 달라 사용자 지적으로 분리). 새 스케줄러 라이브러리 추가 없이 `asyncio.sleep` 기반 루프로 구현. 분석완료 알림 메시지도 함께 압축(헤더 한 줄 합침, 강점/갭 쉼표 나열)하고, 체크박스가 세로로 쌓여 빈 공간이 커지던 CSS 버그(`label` 전역 `flex-direction:column`이 `.export-check-item`에 상속)도 수정
   - 검증: `GET`/`PUT /api/settings` 라운드트립(요일/시각 포함, 잘못된 값 400 검증) + 컨테이너 안에서 `_build_weekly_summary_materials()` + `notify.send_notification()` 직접 호출해 실제 데이터 기준 3채널 정상 도착 확인 + Playwright로 설정 화면 렌더링 스크린샷 확인
   - 미포함: "다가오는 일정"(마감일·면접일 알림)은 위 "캘린더 일정 연동" 항목(마감일·면접 날짜 필드+UI 선행 필요)이 끝난 뒤 이어서 추가

---

## Phase 8 — 오픈소스 공개 준비 (진행중, 2026-07-15)

private 저장소를 지인 대상 셀프호스팅 공개로 전환하기 위한 작업. 커밋은 로컬 main에 있고(`v1.1.4`~`v1.1.6`) 아직 origin에 push 안 함.

- ✅ 히스토리 점검 — `.env`/API 키/개인정보가 git 히스토리에 커밋된 적 있는지 전수 검색, 깨끗함 확인(`docs/review-w-codex/`가 실수로 커밋됐던 건은 `git-filter-repo`로 히스토리에서 완전 제거, Phase 7 문서 참고)
- ✅ `LICENSE`(MIT) 추가, README에 라이선스 섹션 추가
- 🔧 `GETTING_STARTED.md` — 완전 비전공자 대상 설치 가이드. **아직 사용자가 계속 리뷰·수정 중** — 다음 세션에서 이어서 다듬을 것. 현재까지 반영된 것:
  - Docker Desktop 설치(계정 로그인/스킵 안내 포함) → 프로젝트 다운로드 → API 키 발급(Gemini 기본/무료 우선, Claude 선택/추천) → `run/` 폴더 스크립트로 초기설정·실행 → 로그인 → 첫 사용 순서
  - 터미널 직접 사용법은 별도 "선택" 섹션으로 분리
  - `assets/guide/`에 스크린샷 9장 자리 표시 + 캡처 목록(파일명 지정) — **사용자가 직접 캡처해서 넣기로 함, 아직 미완료**
- ✅ `run/setup.command`·`run/setup.bat` — 더블클릭으로 Gemini/Claude API 키·로그인 비밀번호를 입력받아 `.env` 자동 생성(터미널 명령어 불필요). `run/start.*`/`run/stop.*`도 함께 추가
- ✅ 기본 provider를 Claude→Gemini로 변경(`backend/config.py`) — 무료 티어로 바로 체험 가능, Claude는 "추천" 옵션으로 재배치(`.env.example`/`CLAUDE.md`/`README.md`/`GETTING_STARTED.md` 전부 반영)
- ✅ 저장소 루트 정리 — `Dockerfile`/`nginx.conf` → `docker/`, 설치·실행 스크립트 → `run/` (docker-compose.yml 경로 갱신 후 실제 재빌드로 검증 완료)
- ✅ `GETTING_STARTED.md` 스크린샷 9장 반영 완료 (2026-07-20) — 실제 캡처본으로 교체, Windows 보안/방화벽 안내 추가, 마크다운 렌더링 버그 수정. `v1.1.4`~`v1.2.0` 태그도 전부 origin push 완료
- ✅ GitHub 저장소 private→public 전환 완료(2026-08-19, API로 `"private": false` 확인)
- ✅ 지인들에게 링크 공유 완료

## 알려진 이슈 / 기술 부채

- ✅ `refill` 엔드포인트: 원문 텍스트(`{slug}.raw.txt`) 별도 보존으로 해결
- ✅ `refill` 슬러그 버그: 재분석 시 새 파일 생성되던 문제 → `existing_slug` 파라미터로 수정
- ✅ 슬러그 충돌: slug 구조를 `{회사명}__{직무명}` 형식으로 변경해 근본 해결. 기존 파일 일괄 마이그레이션 완료
- ✅ Wanted 외 사이트는 텍스트 붙여넣기 또는 이미지 업로드로 가능 — 탭 위 안내 박스 추가
- ✅ Q&A 한국어 IME 중복 입력 버그 — `e.isComposing` 체크 추가로 해결
- ✅ SSE 오류 전파 — `_make_sse()` try-except로 error 이벤트 전송
- ✅ LLM 클라이언트 매 요청마다 재생성 → 모듈 레벨 싱글톤 캐시 (`_provider_cache`)
- ✅ Claude thinking 블록 파싱 오류 → `block.text` hasattr 체크로 수정
- ⬜ 대용량 PDF (100페이지+) 처리 시 토큰 초과 가능성 → 청크 분할 처리 검토
- ✅ SSE 스트리밍 도중 화면 이탈 시 dangling reader 수정 (navigate/popstate에서 cancel 처리)
- ✅ SSE 스트리밍 도중 연결 끊김 시 자동 재시도 (최대 2회, 지수 백오프)
- ✅ Gemini 429(요청 한도) 처리 정확화 — `getattr(e, "status_code", None)` → `getattr(e, "code", None)`로 수정(google-genai `APIError`는 `status_code`가 아니라 `code` 속성 사용, 기존엔 항상 None이라 문자열 매칭으로만 우연히 동작하던 죽은 코드였음). 429도 재시도 대상에 포함하되 20초 대기 후 1회만 재시도(RPD 초과 시 재시도해도 무의미하므로 짧게 시도), 503류는 기존대로 최대 2회. 재시도 로그에 "429(요청 한도 초과)"로 명확히 표기. 최종 실패 메시지도 "Gemini 무료 티어 요청 한도(분당/일일)를 초과했습니다..."로 구체화. 프론트엔드(`app.js` `streamQA`)가 429/503 응답의 `err.detail`을 버리고 `HTTP 429`로만 표시하던 버그도 함께 수정 — 이제 백엔드가 보낸 실제 안내 메시지가 채팅 버블에 그대로 표시됨
- ✅ provider 런타임 설정: 서버 재시작 시 .env의 DEFAULT_PROVIDER로 리셋되던 문제 → `data/runtime_settings.json`에 저장해 재시작 후에도 유지되도록 수정 (2026-07-21)
- ✅ refill UI: 상세 페이지 `🎯 재분석 ▾` 드롭다운으로 구현 — 적합도만 재평가 / 전체 재분석 선택 가능
- ✅ prod 실데이터 오염: NHN·딥파인·다키 3사 리포트가 실험 중 Gemini(v5) 생성본으로 덮어써짐 → Claude(sonnet-4-6) refit 원복 완료 (2026-07-10, 다키 38점 = 실험 전 기준점 일치)
- ✅ 적합도 리포트 이중 헤더: 모델 출력이 개행으로 시작하면 `re.sub` `^` 앵커 미스매치 → strip 순서 수정 (v0.16.2, main.py 4곳)
- ⬜ Claude haiku 추출 시 매출 필드에 원문에 없는 연도 날조 1건 관찰 (n=1, 지시문 방어선 있음) → 재발 시 "원문 발췌 문자열만 허용" 제약 검토 (공용 스키마라 타 모델 간섭 주의)
- ✅ OpenAI High=`gpt-5`(reasoning_effort=medium)로 `/api/companies/from-url` 실행 시 적합도 평가 단계가 120초를 넘겨 5/5 전부 504 Gateway Timeout (2026-07-13, dev 실측) — `_process_company` 호출부 3곳(URL/텍스트/이미지)의 `asyncio.wait_for` 타임아웃을 120초→300초로 상향해 nginx 일반 API 제한(300초)과 통일(v1.1.1). Codex 전체 코드 리뷰(`review_w_codex_2026-07-14_v1.0.5.md`)에서 발견된 나머지 7건(slug URL 인코딩, Q&A 히스토리 40개 제한, 비교 5개 제한, 백업 fail-closed, 재분석 타임라인 노출, 텔레그램 오류감지, 타임존)도 함께 수정
- ✅ Gemini 429 오류 메시지가 실제 원인과 무관하게 항상 "무료 티어 요청 한도 초과"로 고정 출력되던 버그 수정 (2026-07-13). refit 비용 측정 중 유료(prepay) 계정에서 429가 발생했는데도 무료 티어 문구가 나가 사용자 혼선 발생 — docker 로그에서 확인한 구글 원본 오류는 `Your prepayment credits are depleted`(선불 크레딧 소진)였음. `gemini.py` `_raise()`에서 `e.message`(google-genai `APIError`가 원본 메시지를 그대로 담고 있음)를 읽어 "prepay" 포함 시 크레딧 소진 안내로, 그 외 429는 원본 메시지를 함께 노출하도록 수정
- ✅ 코드 내 주석 "고고학적 서사"(누가·언제·어떤 리뷰 라운드에서 발견했는지의 조사 경위) 일괄 정리 — 30개 파일 106건, WHY(비자명한 불변조건·제약)는 남기고 발견 경위·날짜·"Codex 리뷰로 발견" 같은 인용만 제거. 정리 과정에서 CHANGELOG에 누락돼 있던 v1.5.2 항목 4건도 함께 보강. `refactor/comment-cleanup` 브랜치(17개 커밋)에서 `main`에 merge 완료(2026-08-23)

---

## Phase 9 — LLM provider 경쟁조건 수정 + 진행중 표시 + Docker 없는 uv 실행 지원 (완료, v1.1.8~v1.2.0, 2026-07-20)

- ✅ LLM provider 전역 상태 경쟁조건 수정 (v1.1.8) — 회사 분석 도중 설정 화면에서 provider를 바꾸면 같은 분석 1건 안에서 provider가 섞이던 문제. `LLMSnapshot`(`backend/llm/router.py`) + `capture_snapshot()`/`light_from_snapshot()`/`high_from_snapshot()`로 파이프라인 시작 시점에 provider·모델·reasoning_effort를 고정. 실제로 분석 도중 provider를 전환해 섞이지 않는지 재현 테스트로 검증
- ✅ 분석 진행 중 표시 배너 (v1.1.9) — `_track_in_progress` 데코레이터로 서버에 진행 건수 기록, `GET /api/analysis-in-progress`를 7초 주기로 폴링해 네비게이션 바에 "N건 분석 중..." 표시. 페이지를 이동해도 유지돼 실수로 같은 분석을 중복 제출하는 것을 방지
- ✅ Codex 리뷰 후속 수정 3건 (v1.1.9) — 이미지 분석 OCR↔이후 단계 간 provider 경쟁조건, 프로필 생성 1·2단계 간 reasoning_effort 경쟁조건, 진행 배너 카운터가 URL 스크래핑·이미지 OCR 같은 앞단 구간을 못 세던 범위 문제(카운터를 `_process_company()`가 아니라 `add_from_text`/`from-url`/`from-image`/`refill` 4개 API 진입점 자체로 이동)
- ✅ `.env` API 키 인식 실패 버그 수정 (v1.1.10) — Windows 실사용 중 발견. `.env`에 BOM이 붙어 저장되면 첫 번째 키(`GOOGLE_API_KEY`)를 인식 못 하던 문제(`env_file_encoding` `utf-8`→`utf-8-sig`), `run/setup.bat`에 `setlocal enabledelayedexpansion`이 없어 입력한 키 값이 반영 안 되던 지연 확장 버그, `.env` 재작성 시 주석 한글이 깨지던 문제까지 함께 수정
- ✅ Docker 없이 `uv`로 실행하는 대안 경로 추가 (v1.2.0) — `run/start-uv.command`/`.bat` 신규(uv 미설치 시 자동 설치 여부 질문, Y/n 기본 Y). `setup.command`/`.bat` 제거하고 각 `start-*` 스크립트가 `.env` 없으면 자체적으로 초기 설정까지 처리(더블클릭 1번으로 축소). `start`/`stop`을 `start-docker`/`stop-docker`로 이름 통일. `backend/main.py`에 `frontend/` 폴더가 있을 때만 정적 파일을 직접 서빙하는 조건부 마운트 추가(Docker는 그대로 nginx가 서빙) + 인증 미들웨어 범위를 `/api/*`로 제한(정적 파일까지 인증 걸려 화면이 401로 막히던 문제 수정). Windows `.bat` 파일이 CP949가 아닌 UTF-8로 저장돼 한글이 깨져 명령어로 오인식되던 실전 이슈 발견·수정. `GETTING_STARTED.md`를 uv 기본 경로로 전면 재구성(7단계→5단계), 실제 스크린샷 9장 반영, Windows 보안 경고·방화벽 허용 안내 추가, 볼드+한글 조사 결합 시 마크다운 렌더링이 깨지던 CommonMark 버그 4곳 수정(`marked`로 실제 렌더링 검증)
- 실제 Windows 환경(가상머신)에서 처음부터 끝까지(다운로드 → uv 설치 → 초기 설정 → 실행 → 로그인 → 회사 분석) 실행해 검증 완료

## Phase 10 — public 전환 전 보안 점검 + backend 구조 리팩터링 + RAG 서브프로젝트 착수 (완료/진행중, v1.2.1~v1.2.4, 2026-07-21)

- ✅ public 전환 전 민감정보 전수조사 + 코드 리뷰 (v1.2.1) — git 히스토리·워킹트리 전체에서 API 키/토큰 패턴 검색(0건), `data/` 미추적 재확인. 코드 리뷰에서 발견된 경미한 이슈 3건 수정: 이미지 업로드 압축폭탄 방지(`_MAX_IMAGE_PIXELS` 1600만 상한), 로그인 비밀번호 비교를 `hmac.compare_digest()`로 상수시간화, `/api/models` 실패 시 Gemini API 키가 URL 쿼리파라미터로 노출되던 예외 메시지를 서버 로그로만 남기도록 수정
- ✅ `docs/phase1_comparison_report.md`/`phase2_gemini_experiment.md`/`phase_d_plan.md`(실제 지원 검토 회사명·부정 평가 포함) 3개 파일을 `git filter-repo`로 전체 히스토리(140개 커밋, 태그 18개, main·dev 브랜치)에서 완전 제거 후 force-push, `.gitignore`에 `docs/phase*.md` 추가. 재작성 전 히스토리는 로컬 백업 bundle로 보관
- ✅ backend 모듈 구조 리팩터링 (v1.2.2~v1.2.3, 기능 변경 없음) — `main.py`(1436줄)를 `auth.py`(로그인/JWT/인증 미들웨어), `export.py`(백업/export 유틸), `routers/{settings,profile,companies,qa}.py`로 분리해 53줄로 축소. `notify.py`/`notify_format.py`/`discord.py`/`slack.py`/`telegram.py` → `notify/` 패키지, `usage_tracker.py`/`pdf_parser.py`/`scraper.py`/`jobplanet.py` → `services/` 패키지로 재배치. 라우트 32개 경로·순서 동일 여부를 실제 앱 로드로 대조, 원본과 새 코드를 함수 단위 AST 비교로 검증(45개 함수 중 의도한 이름 변경 7건 외 차이 없음), dev/prod 재빌드 후 전 엔드포인트 실제 요청으로 확인
- ✅ provider/모델/알림설정/주간요약 스케줄 재시작 후 리셋되던 문제 수정 (v1.2.4) — `data/runtime_settings.json`에 원자적 저장(`.tmp`→`os.replace()`), 재시작 시 자동 복원. dev/prod에서 실제 컨테이너 재시작으로 유지 여부 검증
- 🔧 **RAG 서브프로젝트** — main에는 merge하지 않는 영구 브랜치 `rag/main`에서 별도 진행 중. 상세 진행상황·다음 할 일은 그 브랜치의 `backend/rag/README.md`와 `docs/rag-project-plans/00_meta/STATUS.md`에서 관리 — 이 TODO.md에는 더 이상 세부 내용을 적지 않는다.

---

## Phase 11 — RAG 서브프로젝트 main 반영 + MCP 서버 구현 (RAG main 반영 완료, MCP 구현·배포 완료, 2026-08-26)

> 상세: `docs/planning/mcp_plan_notes.md`(MCP 부분, 로컬 전용), `docs/rag-integration/STATUS.md`(RAG main 반영 부분 — 6개 항목 구현 + 코드리뷰 5차까지 전부 완료 후 `main`에 실제 merge됨, `f882c00`). RAG 자체 개발은 `rag/main` 브랜치에서 별도 진행 중(대화형 근거 기반 RAG → RAG 모듈 안정화, 상세는 `rag/main` 브랜치의 `docs/rag-project-plans/00_meta/STATUS.md`).

- ✅ RAG `feat/rag-integration-plan`을 `main`에 merge 완료(2026-08-15, `f882c00`) — 파일 이식·opt-in 구조·provider 선택·데이터 동기화·Agent provider 지원·UI 전부 포함. merge 후 전체 앱 회귀 체크리스트(`docs/regression_testing_checklist.md`) + RAG 전용 체크리스트(`docs/rag_testing_checklist.md`)로 실사용 시나리오 검증까지 완료(총 79개 항목 중 77개 통과, 2개는 사용자 판단으로 생략/서버 미가동). 세부는 `docs/rag-integration/STATUS.md` 참고.
- ✅ MCP 설계 확정(2026-08-25) — 회사 분석 재사용 흐름(본문 생성 3단계 포함), 전송 방식(HTTP/SSE, 로컬·원격 클라이언트 둘 다 커버), 인증(기존 JWT Bearer 재사용), 쓰기 승인 정책(추가·필드수정은 즉시 실행, 삭제·재분석은 확인 필요), 도구 11개 입력·반환 스키마(1차)까지 정리. 상세: `docs/planning/mcp_plan_notes.md`(로컬 전용)
- ✅ MCP 구현·배포 완료(2026-08-26, v1.6.0) — 도구 11개(`search_rag_evidence`만 신규 함수, 나머지는 기존 REST/내부 함수 재사용) 전부 구현. Codex 리뷰 2라운드(중간 1+낮음 4, 이후 중간 1+낮음 2)와 자체 리뷰(2건)로 총 7건 버그 수정(잘못된 status 저장으로 회사 읽기 불가, source_url 중복검사 우회, 입력 필드 미강제, 최초 적합도 이력 누락, 알림 미발송, 불필요한 RAG 재색인, 값 범위 미검증, REST 입력 제한 미재사용, 도구 에러 메시지가 클라이언트에 전달 안 됨) — 전부 `feat/mcp-server`가 main에 처음 merge되기 전에 발견·수정. 사용자 가이드는 `MCP_GUIDE.md`(MCP 등록 회사와 웹 등록 회사의 적합도 점수 일관성 문제도 알려진 제약으로 기록). 상세 기록: `docs/mcp-server/PLAN.md`·`HISTORY.md`(dev worktree, 로컬 전용)
- ✅ MCP prod 배포 직후 장애 수정(2026-08-26, v1.6.1, `feat/mcp-server`와 별도 버전) — main merge 후 prod 배포했다가, 실제 운영 데이터(116개 회사)에서 MCP 클라이언트 라이브러리의 1MB SSE 이벤트 제한을 초과해 `list_companies`가 실패하는 걸 발견 — 즉시 prod `git revert`로 원복, `fix/mcp-tool-call-failure` 브랜치에서 원인 규명(서버는 정상, 클라이언트 라이브러리 하드 리밋 확인)·수정(목록 응답에서 문장 단위 상세 필드 제외) 후 별도 Codex 리뷰 거쳐 재배포. 상세 기록: `docs/planning/mcp_sse_size_limit.md`(로컬 전용)
- ✅ MCP `create_company` 프로필 버전 이력 버그 2건 수정(2026-08-27, v1.6.2) — CLI 실사용 QA 중 발견, `fix/mcp-profile-version-tracking` 브랜치에서 수정·Codex 리뷰·main merge 완료. 상세 기록: `docs/mcp-server/HISTORY.md`(dev worktree, 로컬 전용)
- ✅ MCP 대화맥락 격리 지시 + 적합도 평가 프롬프트(`EVALUATE_FIT_SYSTEM`, REST/MCP 공유) 일관성 개선(2026-08-28, v1.6.3) — MCP-vs-웹 점수 불일치 후속 조사, 진짜 원인은 대화 오염이 아니라 프롬프트 자체의 판단 불안정으로 확인. `feat/mcp-context-isolation`+`feat/fit-eval-prompt-consistency` main merge 완료. 상세 기록: `docs/mcp-server/HISTORY.md`, `docs/fit-eval-consistency/PLAN.md`·`HISTORY.md`(dev worktree, 로컬 전용)
- ✅ `EVALUATE_FIT_SYSTEM` 소프트스킬 결격사유형 오분류 수정 + 복합 자격요건 판정 규칙 추가(2026-08-31, v1.6.4) — 2단계 MCP 검증에서 소프트 스킬이 결격사유형 조항으로 자동 충족 처리되는 버그 발견·수정(버전 G), 이어서 입력 고정 실험에서 복합요건(AND/OR/불명확 연결어) 판정이 표·gaps·종합의견 간 내부 모순을 일으키는 버그 추가 발견·수정(버전 H). `fix/soft-skill-eligibility-misclassification` main merge 완료. 소프트스킬 수정은 REST 반복 검증에서 완전히는 안 잡히는 잔여 결함(약 1/3) 확인 — 프롬프트 문구 추가 대신 구조적 개선(판정 단계 분리 + 코드 기반 완결성 검증) 논의 진행 중. 상세 기록: `docs/fit-eval-consistency/PLAN.md`·`HISTORY.md`(dev worktree, 로컬 전용)
- ✅ 프로필 스냅샷 & 적합도 평가 히스토리 — 프로필 변경 시점마다 스냅샷 보관(업로드/수동편집 시 메모 남길 수 있음, 목록에서 메모 수정도 가능) + 회사별 refit 결과를 덮어쓰지 않고 이력으로 누적, 각 이력이 어느 프로필 스냅샷 기준인지 연결(예: 사이드 프로젝트 추가 후 점수가 몇 점 올랐는지 추적). SQLite(`data/app.db`)로 저장(RAG의 Postgres는 opt-in이라 의존 안 함, `usage_log` 같은 다른 후보도 같은 파일로 옮길 계획은 별도 브랜치). 세부 설계·개발 히스토리는 `docs/profile-history/PLAN.md`·`HISTORY.md`(dev worktree, 로컬 전용) 참고. `feat/profile-history` 브랜치에서 9단계 구현 + Codex 코드리뷰 5라운드(9건 발견·해결) 거쳐 `main`에 merge 완료(2026-08-17, `004611b`, v1.4.0). merge 직후 기존 92개 회사 자동 소급 백필 실측 확인.
- ✅ Jobplanet 평점 조회 매칭 로직 개선 — merge 후 회귀 테스트 중 발견(2026-08-15, merge와는 무관한 기존 버그). 카카오처럼 리뷰가 많은 회사도 `not_found` 처리되던 원인은 Naver 검색 결과의 JSON `"title"` 필드(정규식 파싱)가 매번 다른 지점에서 잘려 평점 숫자가 사라지는 것이었음 — 별도로 안정적으로 렌더링되는 평점 블록(`class="fds-listitem"`, "평점 X.X/5 N 참여")을 BeautifulSoup으로 파싱하도록 `_search_naver()` 교체. Codex 리뷰로 "링크 없는 평점 블록이 옆 카드 링크를 가로채 틀린 회사와 페어링되는" 버그도 추가 발견·수정(카드 경계 판단 로직 추가). `fix/jobplanet-matching` 브랜치에서 실측 검증(카카오·에너닷·딥파인 등) + fixture 회귀 테스트 후 `main`에 merge 완료(2026-08-17, `b639ecc`). 상세는 dev worktree의 `docs/jobplanet-matching/PLAN.md`·`HISTORY.md`(로컬 전용) 참고.
- ✅ 프로필 히스토리 후속 버그 2건 — v1.4.0 merge 후 실사용 중 발견(2026-08-17, 사용자가 실제 배포 화면 스크린샷으로 제보). (1) 프로필 스냅샷 소급 백필 누락 — 회사 평가 이력(`fit_history`)만 기존 값을 소급 적용했고 프로필 스냅샷(`profile_versions`)은 대응 로직이 없어 기존 이력서가 있어도 "이전 버전 0개"로 시작함 → `_backfill_profile_version()` 추가. Codex 리뷰로 "테이블이 비었는지"만 보면 사용자가 마지막 스냅샷을 명시적으로 삭제해도 재시작 시 되살아나는 결함 추가 발견 → SQLite 내장 `sqlite_sequence`(AUTOINCREMENT 최고값, 행 삭제 후에도 기록 남음)로 "한 번도 없었음"과 "다 지웠음"을 구분하도록 수정. (2) 평가 이력 토글을 눌러도 패널이 화면 하단에서 조용히 열려 안 보이던 문제 → `scrollIntoView()` 추가. `fix/profile-history-followup` 브랜치에서 실측 검증 후 `main`에 merge 완료(2026-08-17, `1b2bca4`, v1.4.2). merge 직후 prod 실데이터로 기존 프로필 자동 백필(0→1건) 확인. (3) 같은 날 추가 제보 — "프로필 이전 버전" 상세 페이지가 설정 화면 미리보기 카드용 `.profile-preview-area`(`max-height:300px`) 클래스를 잘못 재사용해 내용이 잘려 보임 → 클래스 제거. 같은 브랜치에 이어서 커밋 후 재-merge(`7b64cf5`, v1.4.3).
- ✅ RAG 실사용 준비 중 발견된 5건 — prod에서 RAG를 처음 켜고 실사용 화면을 캡처하려던 중 사용자가 직접 발견(2026-08-18). (1) `.env.example`의 `RAG_POSTGRES_DB`/`USER`/`PASSWORD`/`PORT`가 이미 코드 기본값과 동일한데 빈 칸처럼 나열돼 불필요한 입력을 유도 → 주석 처리, `RAG_POSTGRES_HOST`만 필수로 남김. (2) `RAG_GUIDE.md`에 "이미 실행 중이던 앱에 RAG를 나중에 켜면 nginx 재시작 필요" 안내 누락 → 추가. (3) 프로필 청킹 시 frontmatter(`education`/`skills` 등)가 그대로 청크로 잘려 "근거 발췌문"에 노출되던 문제 → `python-frontmatter`로 body만 분리해 청킹. (4) `PROFILE_TOP_K` 5→3 — 프로필이 짧으면 사실상 전체가 다 나올 만큼 과다 노출(Python 기준 5개/4951자 → 3개/2855자). (5) RAG 채팅 패널이 고정 480px 박스라 창 크기를 못 씀 → nav 실제 높이(모바일 줄바꿈 대응)를 JS로 측정해 뷰포트 하단까지 채우고 메시지만 내부 스크롤되도록 수정. `fix/rag-setup-improvements` 브랜치에서 dev 실측 검증(재색인 후 frontmatter 미노출·분량 감소 확인, Playwright로 데스크톱/모바일 레이아웃 확인) 후 `main`에 merge 완료(2026-08-18, `153d0ed`, v1.4.4). merge 직후 prod에서도 재색인 실행, 동일 결과 확인.
- ✅ 프로필 추가 설명 서버 저장 — 업로드 폼의 "추가 설명"이 브라우저 localStorage에만 저장돼 다른 기기·브라우저나 캐시 삭제 시 사라지던 문제(사용자 제보, 2026-08-18). `eval_criteria`와 같은 패턴(`data/candidate_note.md`, 원자적 쓰기)으로 서버 저장하도록 변경 — 업로드 시 자동 저장(LLM 프롬프트용 이스케이프 전 원본), `GET /api/profile/note`로 조회, 프론트는 localStorage 대신 서버에서 불러와 textarea 채움, 백업 ZIP에도 포함. `feat/persist-profile-extra-note` 브랜치에서 저장·조회·초기화 실측 + Playwright로 설정 화면 실제 반영 확인 후 `main`에 merge 완료(2026-08-18, `fbf71ee`, v1.4.5).
- ✅ 업로드 진행 표시 UI 수정 + LLM 응답 잘림 자동 재시도 — 실사용 중 프로필 본문 생성이 `max_tokens`(8192)에 걸려 중간에 잘린 채 저장된 사례 발견(사용자 제보, 2026-08-18). 로그엔 경고가 남았지만 화면엔 안 보여서 눈치채기 전엔 알 방법이 없었음. Claude/OpenAI/Gemini 3개 provider 전부 응답이 잘렸음을 감지하면 `max_tokens`를 2배로 늘려 한 번만 재시도(32768 상한) — `max_tokens`는 실제 상한일 뿐 생성된 토큰만큼만 과금돼서 기본값을 넉넉히 잡는 것 자체는 추가 비용이 없음, 재시도가 실제로 발동하는 드문 경우에만 비용이 두 배로 듦. 프로필 업로드 기본 `max_tokens`도 8192→16384로 상향(재시도 상한 32768과 자연스럽게 맞물림). 겸사겸사 업로드 진행 표시 박스가 `flex-direction: column`이라 텍스트·로딩 스피너가 세로로 쌓이던 UI 버그도 같이 수정. mock 응답으로 재시도 시퀀스 검증 후 `main`에 merge 완료(2026-08-18, `3e0d33d`, v1.4.6).
- ✅ 전체 재분석 후 화면 새로고침 버그 수정 — 실사용 중 "전체 재분석"이 성공했는데도 "재분석 실패"로 잘못 표시되고 화면도 안 갱신되던 문제 발견(사용자 제보, 2026-08-18). `refillCompany()`가 성공 후 `loadDetail(currentSlug)`를 호출했는데 이 함수는 프로젝트 히스토리 전체에 정의된 적이 없었음(`git log -S`로 확인, v0.16 `e45019c`부터 있었던 오타로 추정) — `ReferenceError`가 refill 실패를 잡던 `catch`에 같이 걸려 오분류됨. `initDetail(currentSlug)`(바로 옆 `refitCompany()`가 쓰던 정상 함수)로 교체, `await` 없이 호출해 화면 새로고침 실패가 "재분석 실패"로 오분류 안 되게 함. 실제 회사로 전체 재분석 실행해 콘솔 에러 없음·평가 이력 정상 증가 확인, 사용자도 별도 회사로 직접 확인 완료. `main`에 merge 완료(2026-08-18, `363ade5`, v1.4.7).
- ✅ Codex 리뷰(v1.4.4~v1.4.7 범위) 발견 3건 수정 — 중간 2건·낮음 1건 전부 인정. (1) `llm/gemini.py`: `finish_reason` 잘림 판정이 `usage_metadata` 존재 여부 안에 갇혀 있어서 `usage_metadata=None` 응답(SDK상 정상 발생 가능)에서 `MAX_TOKENS` 잘림을 놓치던 문제 → 판정을 usage 조건 밖으로 분리. (2) `routers/profile.py`: `write_candidate_note()` 실패가 예외 처리 없이 올라가서 이미 성공한 프로필 저장이 500으로 뒤집히고 스냅샷·RAG 재색인 훅까지 건너뛰던 문제 → `OSError`만 좁게 잡아 경고 로그만 남기고 핵심 흐름 계속 진행(`_snapshot_profile()`과 동일 원칙을 놓쳤던 것). (3) `RAG_GUIDE.md`: v1.4.3 이전부터 `RAG_INCLUDE_PROFILE=true`를 쓰던 기존 사용자는 업그레이드만으로 frontmatter 제외가 적용 안 된다는 안내 누락 → 추가. mock으로 Gemini usage 없는 케이스 재시도 확인, Codex와 동일 방식(디렉터리로 만들어 `OSError` 유발)으로 재현 후 예외 처리 확인. `main`에 merge 완료(2026-08-19, `60cf3c6`, v1.4.8).
- ✅ QnA 응답 실패 시 히스토리 롤백 안 되던 문제 — 실사용 중 발견(사용자 제보, 2026-08-19). QnA 질문이 너무 길어 응답이 실패한 경우, 질문은 이미 `qaHistory`(localStorage)에 저장된 뒤라 답 없는 질문이 그대로 남고 다음 질문부터 대화 문맥이 끊긴 채로 이어지던 문제 — 원래는 "프로필 재분석 후 QnA가 예전 대화를 기억 못 한다"는 제보로 시작했으나, 실제로는 히스토리 전달 자체는 정상(devtools로 localStorage 직접 확인)이었고 과거 응답 실패 턴이 조용히 유실되며 user-user가 연속으로 남는 게 원인이었음. `sendQA()`/`sendCompareQA()` 모두 응답 실패 시 방금 push한 질문을 롤백하도록 수정. Playwright로 강제 실패 유발 후 히스토리 길이 불변 확인(수정 전 코드로 동일 테스트 재현 시 실제로 orphan 항목 남는 것도 확인). `fix/qa-history-rollback` 브랜치에서 `main`에 merge 완료(2026-08-19, v1.4.9). 후속 조사로 원래 제보("재분석 후 QnA가 이전 대화를 기억 못함")의 진짜 원인은 이게 아니라 QnA 컨텍스트가 "지금" 스냅샷만 담고 시점별 점수 변화(`fit_history`)를 전혀 안 담는다는 것이었음을 확인 — 대화 히스토리 텍스트에 이전 점수(38점)가 실제로 언급된 적 없음을 직접 확인해 "정보 자체가 없었다"를 검증. `fit_history` 요약을 QnA 컨텍스트에 추가(단일·다중 비교 QnA 모두), prod 실데이터(현대캐피탈, 38→68점 +30)로 확인. 같은 브랜치에 이어서 커밋 후 `main`에 merge 완료(2026-08-20, v1.4.10). 이 조사 도중 프로필의 "이 경험은 점수 산정에 사용하지 말라"는 메모가 적합도 평가에서 무시되는 별개 버그도 발견(같은 공고를 원티드/리멤버 두 플랫폼에 등록해 비교하다가 포착) — 우대사항 충족 근거로 그대로 쓰이고 지원 서류에 기재까지 권장하던 문제. 시스템 프롬프트 [중요] 문단에 한 문장 추가해 수정, dev에서 prod 실데이터(같은 공고+실제 프로필)로 재평가 검증(✅→🔲 다운그레이드, 점수 미반영 주석 확인, QnA는 영향 없이 정상 활용). `fix/fit-eval-exclusion-note` 브랜치에서 `main`에 merge 완료(2026-08-20, v1.4.11). v1.4.11의 프롬프트 지시 방식이 prod 실사용에서 재현 안 됨(같은 프롬프트로 dev 성공·prod 2건 연속 실패, `temperature=0.5`라 지시 준수가 매 호출 확률적) — LLM 판단에 기대는 방식을 폐기하고, 프로필 "추가 설명"의 `[점수 제외]` 섹션을 프로필 생성 LLM에도 안 보여주고 코드로만 본문 뒤에 붙인 뒤(내부 마커), 적합도 평가 프롬프트 조립 시 그 구간을 코드로 통째로 제거하는 방식으로 재설계(`backend/storage.py`). dev에서 가짜 PDF로 전체 파이프라인 실측 검증(업로드→마커 부착→적합도 평가 3회 반복 0건 유출→QnA 정상 활용 확인) 후 prod 실데이터(같은 크몽 공고 2건, 프로필 재생성)로 최종 재확인 — 완전히 0건. 곁들여 다크모드 텍스트 하드코딩 색상, 입력창 크기, placeholder 안내도 함께 수정. `fix/score-excluded-marker` 브랜치에서 `main`에 merge 완료(2026-08-21, v1.4.12).
- ✅ Anthropic 크레딧 소진 시 에러 메시지 불명확 — 실사용 중 발견(2026-08-21). 크레딧 소진 시 Anthropic이 `400`(본문에 "credit balance" 문구)을 반환하는데, `RateLimitError`(429)만 따로 처리하고 나머지 `APIStatusError`는 전부 "잠시 후 다시 시도해주세요"로 뭉뚱그려서 실제 원인(빌링)이 화면에 안 보이던 문제. 에러 본문에서 "credit balance" 문구를 확인해 크레딧 소진이면 402로 명확한 안내를 보여주도록 `backend/llm/anthropic.py`에 헬퍼 추가. 실제로 크레딧이 소진된 상태에서 dev·prod 양쪽 실제 API 호출로 검증. `fix/credit-exhausted-message` 브랜치에서 `main`에 merge 완료(2026-08-21, v1.4.13).
- ✅ RAG 질문 전송 직후 다른 화면 갔다오면 사라지던 문제 — 실사용 중 발견(2026-08-21). `ragCleanupPendingMessages()`가 RAG 화면 진입마다 응답 대기 중(`pending`) 메시지를 무조건 좀비로 간주해 지우던 문제 — "새로고침으로 요청이 끊긴 진짜 좀비"와 "방금 보내서 정상 대기 중인 것"을 구분 안 함. 생성 시각(`createdAt`)을 남겨 2분 이상 지난 것만 정리하도록 수정. Playwright로 5초 전(생존)·3분 전(정리) 두 케이스 검증. `fix/rag-pending-cleanup` 브랜치에서 `main`에 merge 완료(2026-08-21, v1.4.14).
- ✅ Codex 리뷰(v1.4.12~v1.4.14 범위) 발견 3건 수정 — 중간 2건·낮음 1건 전부 재현 확인 후 인정. (1) `storage.py`: `[점수 제외]` 마커를 `re.search()`로 첫 번째만 찾아서 중복 작성 시 두 번째부터 새던 문제 → `finditer()`로 전부 처리. 이 과정에서 빈 마커일 때 정규식이 다음 섹션까지 잘못 삼키는 경계 버그도 추가 발견·수정. (2) `app.js`: RAG pending 정리 기준(2분)이 nginx 실제 타임아웃(300초)보다 짧아 정상 요청도 지울 수 있던 문제 → 10분으로 상향. (3) `index.html`: "틀이 채워집니다" 안내 문구가 실제로는 placeholder일 뿐이라 부정확 → 문구 수정. `fix/codex-review-r1-v1.4.14` 브랜치에서 `main`에 merge 완료(2026-08-21, v1.4.15).
- ✅ 재분석 응답 지연 중 다른 화면 이동 시 가짜 에러 뜨던 문제 — 실사용 중 발견(2026-08-21). 저장·전체재분석·재평가·원티드동기화 4곳 모두, API 응답을 기다리는 동안 다른 화면으로 이동하면 `currentSlug`가 `null`로 바뀌어 뒤늦게 `initDetail(null)` → 404 + 가짜 "로딩 실패" 에러 + 강제 대시보드 이동이 발생하던 문제(실제 저장은 정상 완료됨). 각 함수 시작 시점에 slug를 지역 변수로 고정, 화면 갱신은 그 시점과 `currentSlug`가 같을 때만 수행하도록 수정. Playwright로 브라우저 이벤트 루프 안에서 지연시키는 방식으로 레이스 재현 — 옛날 코드는 정확히 재현, 수정 코드는 재현 안 됨 확인. `fix/stale-currentSlug-refresh` 브랜치에서 `main`에 merge 완료(2026-08-21, v1.4.16).
- ✅ 적합도 평가 이력을 항상 펼쳐서 표시 — UI 개선 요청(2026-08-21). "평가 이력 보기" 클릭해야만 열리던 패널을 데이터 로드 시 바로 렌더링해 항상 열려있게 변경, 버튼은 클릭 시 그 위치로 스크롤 이동만 하도록 단순화(기존 스크롤 동작은 유지). Playwright로 페이지 로드만으로 패널 열림·내용 렌더링·버튼 클릭 시 스크롤 이동 모두 확인. `feat/fit-history-always-open` 브랜치에서 `main`에 merge 완료(2026-08-21, v1.4.17).
- ✅ QnA·RAG 대화 기록을 서버(SQLite)에 저장하도록 전환 — 여러 기기(모바일·집 데스크탑·개인 맥북)를 오가며 쓰는데 대화 기록이 브라우저 localStorage에만 있어 기기 간 연속성이 없던 문제(사용자 제보, 2026-08-21). `data/app.db`에 `qa_messages`, `rag_chats`+`rag_messages` 테이블 추가, pending 상태도 서버에 보존(질문 즉시 INSERT, 응답 시 UPDATE). 설계 중 핵심 발견: `navigate()`가 화면 전환 시 SSE 연결을 끊는데 LLM 호출을 요청 코루틴 안에서 직접 돌리면 페이지 이동 시 처리도 같이 끊겨 "떠났다 돌아오면 답변이 채워져 있다"는 목적이 깨짐 → `asyncio.create_task()` 기반 독립 태스크로 LLM 호출 분리(QnA는 SSE 큐 중계, RAG는 단일 응답이라 그냥 await). 컨텍스트도 클라이언트가 보내던 방식 대신 서버가 직접 조회(최근 20턴, done만)하도록 변경. 좀비 pending은 시간 추측 없이 서버 시작 시점 일괄 정리로 확정적 해결. RAG 채팅방 삭제 시 고아 메시지 방지를 위해 `PRAGMA foreign_keys=ON`+`ON DELETE CASCADE` 적용(SQLite는 FK를 나중에 ALTER로 못 넣어 테이블 생성 시점에 결정). localStorage→서버 1회성 마이그레이션(`migrate-qa`/`migrate-chats`)도 기기별 자동·조용히 실행되도록 구현. curl 강제 연결종료·Playwright 실제 브라우저 시나리오(질문 전송 후 화면 이동→복귀) 양쪽으로 QnA·RAG 각각 검증 — 초반 대기시간을 짧게 잡아 "취소된 줄" 여러 번 오판했으나 충분히 기다리면 매번 정상 완료 확인. prod 실사용 데이터로 QnA 마이그레이션 실제 이관까지 확인(`(주)플래티어` 회사 과거 대화 1건). `feat/chat-history-server-storage` 브랜치에서 QnA·RAG 각각 커밋 후 `main`에 merge 완료(2026-08-22, v1.5.0).
- ✅ v1.5.0 후속 버그 2건 수정 — 배포 직후 검토 중 발견(2026-08-22). (1) `migrate-qa` 재호출 시 중복 삽입 가능 — 서버 처리 성공 후 응답만 유실되면 클라이언트가 완료 플래그를 못 세우고 재호출하는데, 서버 쪽 중복 방지가 없어서(RAG의 `migrate-chats`는 `chat_id` 존재 검사로 이미 막고 있었음) QnA만 이력이 중복될 수 있었음 → 슬러그에 이미 메시지 있으면 건너뛰도록 수정, curl로 동일 페이로드 2회 호출해 1차 삽입·2차 스킵(`inserted:0`) 확인. (2) 회사 삭제 시 QnA 대화 기록 미정리 — `delete_company()`가 `fit_history`는 지우면서 `qa_messages`는 안 지워서, slug 재사용(같은 이름 재등록) 시 예전 QnA 대화가 새 회사에 다시 붙는 문제(v1.4.2의 fit_history 버그와 동일 패턴) → `delete_qa_history_for_slug()` 추가해 같이 호출, 실제 삭제 후 DB에서 0건 확인. `fix/qa-migration-dedup`, `fix/qa-history-orphan-on-delete` 두 브랜치에서 각각 `main`에 merge 완료(2026-08-22, v1.5.1).
- ✅ v1.5.1을 Codex 코드 리뷰에 올려 5라운드 순차 대응, 버그 6건 수정 — (1) v1.5.1 완료 플래그가 있는 기기는 기기별 멱등 처리로 고쳐도 재시도 자체가 안 걸려 누락 이력이 영영 복구 안 되던 문제 → 별도 1회성 복구 플래그(`job-fitcheck-qa-migrated-v2`) + 서버 내용 기반 중복 방지 추가. (2) QnA POST 503 오류 문구가 history 재조회 실패로 즉시 지워지던 문제 → non-OK 응답과 연결 단절 구분, `renderQAHistory()`는 GET 성공 후에만 화면 교체. (3) 마이그레이션 내용 중복 체크가 boolean이라 완전 동일한 반복 턴이 최초 이관에서도 유실되던 문제 → 기존 occurrence 개수를 `Counter`로 세어 그만큼만 소비. (4) `crypto.randomUUID()`가 secure context 전용이라 TLS 없는 기본 배포에서 LAN IP로 접속하면 device ID 생성 자체가 실패하던 문제 → `crypto.getRandomValues()` fallback 추가. (5) 서로 다른 두 기기가 동시에 마이그레이션하면 같은 occurrence 스냅샷을 읽어 중복 삽입되던 경합 → `BEGIN IMMEDIATE`로 트랜잭션 직렬화. (6) RAG 채팅방 동시 마이그레이션 시 기본키 충돌로 500 나던 문제 → `INSERT ... ON CONFLICT DO NOTHING` 원자적 처리. 매 수정마다 self-check(동시성은 threading 재현)·"수정 전 코드로 돌리면 실제로 실패하는지" 대조 검증까지 거친 뒤, `fix/codex-review-r1-v1.5.2` 브랜치 하나에 순서대로 커밋해 마지막에 한 번만 `main`에 merge 완료(2026-08-22, v1.5.2).
- ✅ QnA 버블 대화 시각 표시 + 여백 버그 수정 (2026-08-22)
- ✅ RAG 에이전트 근거 프로젝트 섞임 버그 수정 (2026-08-22, v1.5.4)
- ✅ 코드 구조 리팩토링 4건(RAG 재색인 경계·적합도 평가 통합·app_db 자체검증 이동·프론트 화면 분리) + 재평가 근무지 갭 보정 누락 버그 수정 (2026-08-25, v1.5.5)
- ⬜ **프롬프트 버전 관리** — LLM 호출마다 프롬프트 ID/버전/해시 기록. Codex 1차 제안, Claude 교차 검토 전. 상세: `docs/planning/prompt_versioning_plan.md`(로컬 전용)
- 💡 RAG 에이전트 타이밍 디버그 로그 — 지연 반복 체감 시 재검토. 상세: `docs/planning/rag_agent_timing_debug.md`(로컬 전용)
- ✅ RAG 로컬 임베딩 provider 사용자 문서·설정 공백 — merge 후 회귀 테스트 중 발견·즉시 수정
  (2026-08-15). `LocalEmbeddingProvider`/`resolve_rag_embedding_provider()` 코드는 GPU 있는
  사용자면 누구나 쓸 수 있게 만들어졌는데, `RAG_LOCAL_SSH_*` 5개 변수가 `.env.example`에
  전혀 없고 SSH 키 볼륨 마운트 예시도 `docker-compose.yml`에 없어서(개인 전용
  `docker-compose.dev.yml`에만 있었음) 일반 사용자는 이 기능이 있는지조차 알 방법이 없었음.
  `.env.example`에 변수 5개+설명 추가, `docker-compose.yml`에 주석 처리된 볼륨 마운트 예시
  추가, `RAG_GUIDE.md`에 "개인 GPU 서버로 로컬 임베딩 쓰기" 섹션 신설(설정 방법 4단계 +
  실패 시 동작 설명)로 전부 채움. 전환 성공 케이스 자체는 실제 개인 GPU 서버로 검증 완료
  (2026-08-15 이전, RAG 자체 개발 단계) — 이번 merge 회귀 테스트에서는 서버가 꺼져있어
  실패 시나리오만 재확인(503 + override 유지, `docs/rag_testing_checklist.md` 참고).
- ✅ Claude Sonnet 5 지원 + adaptive thinking 응답 처리 버그 수정 (긴급 패치, 2026-09-02, v1.6.5)
- ✅ 적합도 평가 구조 개편 — 판정/보고서 2단계 분리, 표 코드 렌더링, 결정론·완결성 보장 (2026-09-02, v1.7.0)
- ✅ MCP도 같은 구조화 저장 계약 적용 — `create_company`가 raw_text/company_data/judge_result를 재전송 없이 workflow_id 캐시로 참조. Codex 리뷰 4라운드(중간 4·낮음 4 전부 수정) 통과, 실사용량 절감폭은 측정 방법 한계로 신뢰 가능한 숫자를 못 냄(재전송 제거 자체는 코드 레벨로 검증). `main`에 v1.8.0으로 병합·배포 완료(2026-09-04). 상세: `docs/mcp-structured-contract/PLAN.md`·`HISTORY.md`(dev worktree, 로컬 전용)
- ✅ 마크다운 단일 물결표(~) 취소선 오인 수정 (긴급 패치, 2026-09-03, v1.7.1)
- ✅ 직무 적합도 분석 표 레이아웃 고정 (긴급 패치, 2026-09-03, v1.7.2)
- ✅ 공고 추출 개선 — 필수·우대 요건을 기술 키워드로 쪼개던 문제를 추출 모델 High 전환·프롬프트 규칙·스크래퍼 경력 표기(원티드 연차 보존·리멤버 경력 무관)로 개선, 항목 요약 + 주요 업무 상위/하위 묶음 구조 적용. 알려진 한계: 하위 불릿이 딸린 상위 줄을 공고마다 빼거나 펼치거나 합침(약 13%). `main`에 v1.9.0으로 병합·배포 완료(2026-11-01). 상세: `docs/extract-line-items/`(dev worktree, 로컬 전용)
- ✅ Claude Sonnet 5.5 전환 — 5.5 전용 JSON outputs 호출 경로 추가, 기본 모델 High=sonnet-5-5·Light=haiku-5-5, Claude 허용 모델 목록 4개로 제한(서버 검증), temperature 전송 삭제, 원문 4000자 제한 해제. `main`에 v1.9.0으로 병합·배포 완료(2026-11-01). 미반영: 운영 모델은 `runtime_settings.json`/설정 화면 값이라 별도 확인. 상세: `docs/sonnet-5-5-migration/`(로컬 전용)
- ✅ 프로필 생성 개선 — 사실 목록 추출 후 원문 대조로 본문·요약표(이름·희망 근무지·희망 고용형태)를 쓰는 AI 2회 방식. `main`에 v1.9.0으로 병합·배포 완료(2026-11-01). **기존 프로필은 자동으로 바뀌지 않음** — prod 프로필(8/20판)은 재업로드해야 새 방식 적용(약 $0.39, 백업+승인 후). 상세: `docs/profile-generation-improvement/`(로컬 전용)
- ✅ 적합도 평가 개선 — 점수 산정을 평가 호출에서 점수 산정 호출로 이동(점수는 모델이 정함, 코드는 판정 표 정리·점수→라벨 변환), 요건 심각도 제거, 판정 규칙·점수 지침 개선. 정답표(6공고 120항목) 일치 88→99(같은 정답표 기준), 전체 경로 6공고에서 정책 위반 서술 확정/의심 6/4→0/2. `main`에 v1.9.0으로 병합·배포 완료(2026-11-01). 상세: `docs/eval-improvement/`·`docs/eval-roadmap.md`(로컬 전용)
- ⬜ 평가 후속 개선(브랜치 `feat/eval-followup`, ①은 2026-11-12, ②는 2026-11-14 구현·시험 완료·미병합, ③·④는 접음) — prod 재평가 5건(2026-11-01) 리뷰에서 3차(5.5·새 프로필) 기준으로 성립한 공통 문제: ①정보 없음을 "조건부/미달"로 표시(안정성 상태값이 충족/조건부/미달로 고정돼 "미확인" 불가, 사용자 지정 기준은 프롬프트에 정보 없음 처리 없음) ②연차 "3개월 이내 부족은 충족" 규칙 미준수(SCK·씨디알아이; 11/14 연차를 판정 표 한 곳에서만 판정하도록 구현·시험 완료·커밋 `05979e1`) ③나열·"또는"·"및" 요건(11/14 수정안 시험에서 개선 없음·확인된 틀림 한 행뿐이라 접음, 프롬프트 변경 없음) ④근거 없을 때 `unmet`·`unclear` 경계(11/14 채택 → 11/15 수정안 시험에서 합격 기준 4개 모두 미달·정답표가 이 경계에서 일관되지 않아 접음, 현재 문구 유지). 잡플래닛이 `company_name`으로 못 찾으면 `display_name`·별칭 등으로 다시 조회(11/16 구현·커밋, 후보 최소 2글자). 마감 공고 `refill`(11/16 구현·dev 화면 확인·커밋: 사이트가 404·410이면 재분석 없이 410과 안내 문구로 응답, 그 밖의 실패는 502 그대로). 순서 ①→②→③(2026-11-02 번호 재배정), 사용자 결정 대기(합격 기준 등). 상세: `docs/eval-followup/PLAN.md`·`HISTORY.md`(로컬 전용)
- ✅ 스크래퍼 개선(평가 입력 정비, 브랜치 `feat/eval-followup`, 구현·커밋·dev 재빌드 완료 2026-11-10, main 병합 전) — 단축 주소 `wntd.co`·리멤버 기업 페이지 수집, 상장 판단 변경, 리멤버 임직원 수 오류 수정, 회사 정보 테이블 `company_info`(기업 페이지 원본 + 평가용 컬럼 + 회사 이름·별칭), 수집 실패 사유 로그, 잡플래닛 점수 수집(Gemini 구글 검색 → 네이버 → DuckDuckGo, 같은 회사로 아는 다른 이름도 검증에서 인정), 공고 원문 버전 테이블과 평가 이력 연결, 재분석(`refill`)에 사이트 재수신 편입(원티드 동기화 제거), 회사 페이지 값으로 AI 추출값 덮어쓰기(임직원 수·투자 단계·누적 투자금·매출·회사 이름), 추출 스키마에서 50명 이상 여부·웹사이트·업종 제거, 화면 표시를 `company_name`으로 통일. 남은 것: 마감 공고 `refill`(502 중단), 기존 공고 백필(보류), 점수가 크게 움직인 사례 디버깅. 상세: `docs/eval-followup/PLAN.md`·`HISTORY.md`(로컬 전용)
- ✅ 코드 정리(죽은 코드·경위 주석) — 호출처 없는 함수·상수·RAG `hybrid.py`와 provider 재시도 루프 뒤 도달 불가 종료문 삭제, 주석·README의 경위 표기·낡은 설명 정정, `CLAUDE.md`에 주석 규칙 추가(브랜치 `chore/dead-code-cleanup`, v1.10.2, 2026-11-19). 후속 과제(MCP `create_company` 거부, 주간 요약 최신 날짜)는 미착수
- ✅ 비용·토큰 집계 정정 + 대시보드 UI — OpenAI 출력 단가·Gemini 사고 토큰과 3.6 단가·Claude 캐시 토큰 정정, README 비용표 재측정, 즐겨찾기 카드 상태 변경·결론 칸 너비(브랜치 `fix/usage-cost-accuracy`·`fix/pinned-status-chip`, v1.10.3, 2026-11-19). 미착수 후속: Gemini 판정 호출 TypeError, OpenAI 300초 제한 근접, Claude 평가 재호출 비용, 2027-01-01 Gemini 단가 갱신
- ✅ 잡플래닛 평점이 채용공고 페이지의 옛 값으로 저장되던 문제 — Gemini 답에 근거 제목·URL을 받아 회사 리뷰 페이지(`/companies/{id}/reviews`)일 때만 채택(브랜치 `fix/jobplanet-posting-page`, v1.10.4, 2026-11-23). 구글에 남은 회사 리뷰 페이지 스냅샷이 실제보다 오래된 문제는 못 고침(룰루랩 3.0/45 vs 실제 3.3/40), 이미 저장된 값은 재분석 시 갱신
- ✅ 적합도 평가 시스템 프롬프트 provider별 분기 복원 — 판정·보고서 시스템 프롬프트를 `EVALUATE_FIT_JUDGE_SYSTEMS`·`EVALUATE_FIT_REPORT_SYSTEMS` dict(키 claude·openai·gemini·mcp)에서 고르게 함, 동작 불변(브랜치 `refactor/codebase-audit`, v1.10.5, 2026-11-25). 후속: OpenAI 전용 보완은 `feat/openai-6-migration`에서, 단수 상수 세분화·추출 프롬프트의 provider별 칸은 마이그레이션 때
- ✅ OpenAI gpt-6 계열 지원 — gpt-6 모델을 Responses API로 호출(실패 시 재요청·기록), OpenAI 기본 모델 gpt-6.2-sol/gpt-6-luna, 단계별 모델 허용 목록, 본문 프롬프트 provider별 dict(브랜치 `feat/openai-6-migration`, v1.11.0, 2026-11-27). 후속: 판정 `"openai"` 칸·추출 provider별 칸은 v1.11.1에서 반영, 미착수는 sol이 함수 호출 없이 끝나는 드문 실패의 원인
- ✅ OpenAI 전용 프롬프트 반영 + 실패 응답 전체 기록 — 판정 `"openai"` 칸에 Astra 보완 2블록, 추출을 provider별 dict `EXTRACT_COMPANY_SYSTEMS`로 나눠 openai 칸에만 P1 보완, 판정·보고서 단수 상수 제거, sol이 함수 호출 없이 끝난 시도마다 요청·응답 전체를 `data/llm_incidents/`에 저장(`dump_full`, 원인 확인 후 제거)(브랜치 `feat/openai-6-migration`, v1.11.1, 2026-11-28). 새 프롬프트가 결과 품질에 주는 영향은 미평가, 함수 호출 없는 실패 원인은 다음 발생 때 그 파일로 확인
- ✅ 모바일 URL 등록 연결 끊김 처리 — 백그라운드 전환으로 fetch가 끊기면 실패 표시 대신 저장 여부를 확인해 상세로 이동(브랜치 `fix/mobile-fetch-interrupted`, v1.11.2, 2026-12-01). `from-text`·`from-image`는 미적용
- ✅ 분석 중인 URL 중복 등록 차단 — 첫 분석이 끝나기 전 같은 URL 요청은 409(`in_progress`)로 막고 프론트는 완료를 기다려 이동(REST `from-url`만, 브랜치 `fix/duplicate-url-in-flight`, v1.11.3, 2026-12-03)
- ⬜ 로깅 시스템 확장 — 서버 로그를 `data/logs/`에 파일로 저장하고 보관 기간(TTL)을 설정(표준 `TimedRotatingFileHandler`). 지금은 콘솔 출력뿐이라 재빌드하면 사라짐(`main.py:27`). 파일에 쓰기 전에 텔레그램 봇 토큰 등 비밀값 마스킹 필터가 먼저 필요(httpx 요청 URL에 토큰이 찍힘). 미정: 범위(서버 전체/스크래퍼 실패만), 보관 일수, 백업 ZIP 포함 여부. 스크래퍼 수집 실패 사유는 이 작업과 별개로 이미 서버 로그(경고·오류)로 남기도록 함(수집 실패 시 회사 정보 행은 만들지 않음). 상세: `docs/eval-followup/PLAN.md`(로컬 전용)
