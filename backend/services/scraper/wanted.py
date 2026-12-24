"""원티드(wanted.co.kr) 공고·기업 페이지 수집."""
import json
import logging
import re
from urllib.parse import urlparse

import httpx

from .common import (
    _MAX_TEXT_CHARS, _clean_rich_text, _error_summary, _listing_label, _log_url, _safe_get, business_no,
)

logger = logging.getLogger(__name__)


def is_wanted_host(url: str) -> bool:
    """호스트명이 정확히 wanted.co.kr 도메인(또는 원티드 단축 링크 wntd.co)인지 검사 (부분 문자열 검사 대체)."""
    host = (urlparse(url).hostname or "").lower()
    return host in ("wanted.co.kr", "wntd.co") or host.endswith(".wanted.co.kr")


def _flight_stream(html: str) -> str:
    """App Router 페이지가 self.__next_f.push([1,"..."]) 조각으로 심어 둔 데이터를 이어 붙인 글자."""
    dec = json.JSONDecoder()
    parts = []
    for m in re.finditer(r"self\.__next_f\.push\(\[1,", html):
        try:
            piece, _ = dec.raw_decode(html, m.end())
        except ValueError:
            continue
        if isinstance(piece, str):
            parts.append(piece)
    return "".join(parts)


def _flight_dehydrate_queries(html: str) -> list:
    """기업 페이지의 dehydrateState.queries를 self.__next_f 조각에서 꺼낸다. 없으면 빈 목록."""
    stream = _flight_stream(html)
    marker = '"dehydrateState":'
    start = stream.find(marker)
    if start < 0:
        return []
    try:
        state, _ = json.JSONDecoder().raw_decode(stream, start + len(marker))
    except ValueError:
        return []
    return state.get("queries", []) if isinstance(state, dict) else []


def _flight_initial_data(html: str) -> dict | None:
    """공고 페이지의 initialData 객체를 self.__next_f 조각에서 꺼낸다.

    긴 글(intro 등)은 값 자리에 "$53" 같은 참조만 있고 본문은 "53:T<16진 바이트 길이>,글자"
    조각에 따로 있어서 참조를 글자로 바꿔 돌려준다. 길이는 글자 수가 아니라 UTF-8 바이트 수다.
    """
    dec = json.JSONDecoder()
    stream = _flight_stream(html)
    marker = '"initialData":'
    start = stream.find(marker)
    if start < 0:
        return None
    try:
        job, _ = dec.raw_decode(stream, start + len(marker))
    except ValueError:
        return None
    if not isinstance(job, dict):
        return None

    raw = stream.encode("utf-8")
    texts = {}
    for m in re.finditer(rb"(?:^|\n)([0-9a-f]+):T([0-9a-f]+),", raw):
        size = int(m.group(2), 16)
        texts[m.group(1).decode()] = raw[m.end():m.end() + size].decode("utf-8", "replace")

    def resolve(value):
        if isinstance(value, str) and value.startswith("$") and value[1:] in texts:
            return texts[value[1:]]
        if isinstance(value, dict):
            return {k: resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [resolve(v) for v in value]
        return value

    return resolve(job)


def _parse_wanted(html: str) -> tuple[str | None, int | None, dict | None]:
    """원티드 페이지의 __NEXT_DATA__ JSON에서 공고 정보를 추출.

    Wanted는 pageProps 구조가 바뀐 이력이 있음:
      구버전: pageProps.job.*
      현버전: pageProps.initialData.* (2025년 이후 확인)
      __NEXT_DATA__ 없는 페이지: self.__next_f 조각 안의 initialData
    세 경로를 차례로 시도한다.

    Returns:
        (공고 텍스트 | None, company_id | None, 공고 페이지의 회사 객체 | None).
        회사 객체에는 사업자번호(registration_number)가 들어 있다.
    """
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    try:
        if match:
            data = json.loads(match.group(1))
            page_props = data.get("props", {}).get("pageProps", {})

            # 현재 구조: pageProps.initialData
            job = page_props.get("initialData") or {}
            # 폴백: 구버전 구조 pageProps.job
            if not job:
                job = page_props.get("job") or {}
        else:
            # __NEXT_DATA__가 없는 페이지(App Router)는 self.__next_f 조각 안에 같은 필드가 들어 있다
            job = _flight_initial_data(html)
        if not job:
            return None, None, None

        # 현재 구조에서 회사 정보
        company = job.get("company", {})
        company_id = company.get("company_id")
        career = job.get("career", {})

        # 경력 범위 문자열 조합
        career_str = ""
        if career:
            a = career.get("annual_from")
            b = career.get("annual_to")
            # annual_to 100은 상한 없음(사이트의 "경력 N년 이상"). 경력자 표시가 있어도 연차 숫자를 버리지 않는다.
            if b is not None and b >= 100:
                b = None
            if career.get("is_newbie") and career.get("is_expert"):
                career_str = f"신입-경력 {b}년" if b else "신입-경력"
            elif career.get("is_newbie"):
                career_str = "신입"
            elif a and b:
                career_str = f"{a}~{b}년"
            elif a:
                career_str = f"{a}년 이상"
            elif career.get("is_expert"):
                career_str = "경력"

        employment_map = {"regular": "정규직", "contract": "계약직", "intern": "인턴"}
        employment = employment_map.get(job.get("employment_type", ""), job.get("employment_type", ""))

        parts = [
            f"회사명: {company.get('company_name', '')}",
            f"직무: {job.get('position', '')}",
            f"회사 소개: {_clean_rich_text(job.get('intro', '') or company.get('company_description', ''))}",
            f"주요업무: {_clean_rich_text(job.get('main_tasks', ''))}",
            f"자격요건: {_clean_rich_text(job.get('requirements', ''))}",
            f"우대사항: {_clean_rich_text(job.get('preferred_points', ''))}",
            f"혜택 및 복지: {_clean_rich_text(job.get('benefits', ''))}",
            f"채용 전형: {_clean_rich_text(job.get('hire_rounds', ''))}",
            f"근무지: {job.get('address', {}).get('full_location', '')}",
            f"경력: {career_str}",
            f"고용형태: {employment}",
            f"산업군: {company.get('industry_name', '')}",
        ]
        text = "\n".join(p for p in parts if p.split(": ", 1)[-1].strip())
        return text or None, company_id, company or None
    except (json.JSONDecodeError, KeyError) as e:
        logger.warning("원티드 공고 데이터 해석 실패 — 사이트 구조가 바뀌었을 수 있음: %s: %s", type(e).__name__, e)
        return None, None, None


async def _fetch_wanted_company(client: httpx.AsyncClient, company_id: int) -> tuple[str, dict] | None:
    """Wanted 기업 페이지에서 회사 규모·재무 정보를 추출.

    dehydrateState 안의 companyInfo / companySummary 쿼리를 파싱한다. 반환은
    (원문에 붙일 글자, 쿼리 전체를 {queryKey: data}로 보존한 원본 dict).
    실패해도 공고 분석 전체를 막지 않도록 None을 반환한다.
    """
    try:
        resp = await _safe_get(
            client,
            f"https://www.wanted.co.kr/company/{company_id}",
            timeout=15,
        )
        resp.raise_for_status()
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.DOTALL)
        if m:
            queries = (
                json.loads(m.group(1))
                .get("props", {})
                .get("pageProps", {})
                .get("dehydrateState", {})
                .get("queries", [])
            )
        else:
            queries = _flight_dehydrate_queries(resp.text)
        if not queries:
            logger.warning("원티드 기업 페이지에 데이터가 없음 (company_id=%s)", company_id)
            return None
        info, summary = {}, {}
        payload = {}
        for q in queries:
            key = q.get("queryKey", [None])[0]
            qdata = q.get("state", {}).get("data") or {}
            payload[key] = qdata
            if key == "companyInfo":
                info = qdata
            elif key == "companySummary":
                summary = qdata

        if not info and not summary:
            logger.warning("원티드 기업 페이지에 회사 데이터가 없음 (company_id=%s)", company_id)
            return None

        detail = summary.get("detail") or {}
        employee = summary.get("employee") or {}
        sales_data = summary.get("sales") or {}
        salary_data = summary.get("salary") or {}

        # 임직원 수: 국민연금(NPS) 우선, 없으면 고용보험(EI)
        emp_count = employee.get("total") or detail.get("eiEmployeeCount")
        emp_source = "국민연금 기준" if employee.get("total") else "고용보험 기준"

        # 매출 (원 → 억 단위)
        total_sales = sales_data.get("total") or detail.get("totalSales")
        sales_str = f"{int(total_sales) // 100_000_000:,}억원" if total_sales else None

        # 평균 연봉 (원 → 만원)
        avg_salary = salary_data.get("salary") or detail.get("salary")
        salary_str = f"{int(avg_salary) // 10_000:,}만원" if avg_salary else None

        # 상장 구분
        corp_class = detail.get("corpClass")  # 코스피, 코스닥, None
        ticker = detail.get("tickerSymbol")

        parts = ["[원티드 기업 정보]"]
        if info.get("foundedYear"):
            parts.append(f"설립연도: {info['foundedYear']}년 (업력 {info.get('age', '')}년)")
        if emp_count:
            parts.append(f"임직원 수: {emp_count:,}명 ({emp_source})")
        if sales_str:
            parts.append(f"연매출: {sales_str} (출처: {sales_data.get('source', '')})")
        if salary_str:
            parts.append(f"평균 연봉: {salary_str}")
        listing = _listing_label(corp_class, ticker)
        if listing:
            parts.append(f"상장 구분: {listing}" + (f" ({ticker})" if ticker else ""))
        if info.get("status") == "RUNNING":
            parts.append("사업자 상태: 영업 중")
        if info.get("location"):
            parts.append(f"본사 위치: {info['location']}")

        # mainTags에서 연봉 티어, 임직원 범위 등 가져오기
        main_tags = [t["title"] for t in info.get("mainTags", [])]
        if main_tags:
            parts.append(f"원티드 태그: {', '.join(main_tags)}")

        if len(parts) == 1:
            logger.warning("원티드 기업 페이지에서 뽑을 값이 없음 (company_id=%s)", company_id)
            return None
        return "\n".join(parts), payload
    except httpx.HTTPError as e:
        logger.warning("원티드 기업 페이지 수집 실패 (company_id=%s): %s", company_id, _error_summary(e))
        return None
    except Exception:
        logger.exception("원티드 기업 페이지 수집 중 예상 못 한 오류 (company_id=%s)", company_id)
        return None


def _wanted_eval_columns(payload: dict) -> dict:
    """원티드 기업 페이지 원본(payload)에서 평가용 컬럼 값을 뽑는다. 모르면 None."""
    summary = payload.get("companySummary") or {}
    detail = summary.get("detail") or {}
    employee = summary.get("employee") or {}
    sales = summary.get("sales") or {}
    nps = employee.get("total")
    emp = nps or detail.get("eiEmployeeCount")
    revenue = sales.get("total") or detail.get("totalSales")
    return {
        "company_name": (payload.get("companyInfo") or {}).get("name") or None,
        "employee_count": f"{emp:,}명 ({'국민연금' if nps else '고용보험'} 기준)" if emp else None,
        "revenue_won": int(revenue) if revenue else None,
        "revenue_as_of": sales.get("updatedAt") if revenue else None,
        "listing_status": _listing_label(detail.get("corpClass"), detail.get("tickerSymbol")),
    }


async def fetch(client: httpx.AsyncClient, url: str, html: str) -> tuple[str, dict | None]:
    # 원티드는 SSR JSON에 구조화된 공고 데이터가 있어 파싱 품질이 높음.
    # 개별 공고(/wd/)가 아니라 회사 채용정보 목록(/company/) 등 다른 페이지면
    # __NEXT_DATA__에 job/initialData가 없어 _parse_wanted()가 None을 반환하는데,
    # 이때 아래 범용 스크래핑으로 넘어가면 회사 소개문 등을 공고 원문으로 오인해
    # 실제 요건과 무관한 분석·적합도 평가가 생성된다(/company/{id} URL로 등록하면
    # 회사 소개 텍스트가 공고인 것처럼 분석된다). 원티드
    # 도메인이 확인되면 구조화 파싱 실패 시 바로 명확히 거부한다.
    text, company_id, posting_company = _parse_wanted(html)
    if text:
        company = None
        if company_id:
            extra = await _fetch_wanted_company(client, company_id)
            if extra:
                text = text + "\n\n" + extra[0]
                company = {
                    "source": "wanted",
                    "source_url": f"https://www.wanted.co.kr/company/{company_id}",
                    "company_payload": extra[1],
                    "posting_company_payload": posting_company,
                    "business_no": business_no((posting_company or {}).get("registration_number")),
                    **_wanted_eval_columns(extra[1]),
                }
        else:
            logger.warning("원티드 공고에서 회사 번호를 찾지 못해 기업 페이지를 건너뜀 (url=%s)", _log_url(url))
        return text[:_MAX_TEXT_CHARS], company
    logger.info("원티드 공고 본문을 읽지 못해 거부 (url=%s)", _log_url(url))
    raise ValueError(
        "이 URL에서 채용공고 정보를 찾을 수 없습니다. 회사 페이지가 아니라 "
        "개별 채용공고 페이지(wanted.co.kr/wd/...) URL인지 확인해주세요."
    )
