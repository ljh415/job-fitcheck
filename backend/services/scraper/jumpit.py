"""점핏(jumpit.saramin.co.kr) 공고·기업 페이지 수집."""
import json
import logging
import re
from urllib.parse import urlparse

import httpx

from .common import _MAX_TEXT_CHARS, _error_summary, _log_url, _safe_get, business_no

logger = logging.getLogger(__name__)

# Next.js가 페이지 데이터를 self.__next_f.push([1,"…"]) 조각으로 HTML에 넣는다.
_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
# 값이 실제로 공개된 상태. 화면은 이 외의 상태를 가리고, 값이 없으면 EMPTY가 온다.
_EXPOSED = "EXPOSURE"


def is_jumpit_host(url: str) -> bool:
    """호스트명이 정확히 jumpit.saramin.co.kr인지 검사한다."""
    return (urlparse(url).hostname or "").lower() == "jumpit.saramin.co.kr"


def _flight_text(html: str) -> str:
    """HTML 속 데이터 조각을 풀어 이어 붙인다. 한 객체가 조각 경계에 걸칠 수 있어 이어 붙인 뒤에 찾는다."""
    chunks = []
    for m in _PUSH_RE.finditer(html):
        try:
            chunks.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue
    return "".join(chunks)


def _decode_at(text: str, start: int) -> dict | None:
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _position_object(html: str) -> dict | None:
    """공고 페이지의 공고 객체(제목·본문 항목·회사 일련번호 포함). 못 찾으면 None.

    객체의 시작 위치를 알 수 없어서 회사 일련번호가 나오는 자리 앞쪽의 `{"id":` 후보를
    거꾸로 시도해 공고 본문 항목(responsibility)까지 가진 첫 객체를 고른다."""
    text = _flight_text(html)
    anchor = text.find('"serialNumber":"')
    if anchor < 0:
        return None
    end = anchor
    for _ in range(200):
        start = text.rfind('{"id":', 0, end)
        if start < 0:
            return None
        obj = _decode_at(text, start)
        if obj and "serialNumber" in obj and "responsibility" in obj:
            return obj
        end = start
    return None


def _company_object(html: str) -> dict | None:
    """회사 페이지의 회사 객체. 화면에서 가려진 값(직원 수·연봉·매출 등)도 여기에 들어 있다."""
    text = _flight_text(html)
    m = re.search(r'"company":(\{"serialNumber")', text)
    if not m:
        return None
    obj = _decode_at(text, m.start(1))
    return obj if obj and "encodedSerialNumber" in obj else None


def _plain(value: str | None) -> str:
    """본문 항목의 줄바꿈 표기를 \\n으로 통일하고 보이지 않는 공백 문자를 지운다."""
    return (value or "").replace("\r\n", "\n").replace("​", "").strip()


def _month_label(name: str) -> str:
    """"26.09"를 "2026.09"로."""
    return f"20{name}" if re.fullmatch(r"\d{2}\.\d{2}", name or "") else name


def _latest_employees(company: dict) -> tuple[int, str] | None:
    """월별 직원 수에서 값이 있는 가장 최근 달의 (직원 수, 월). 월은 오래된 순으로 온다."""
    summary = company.get("employeeSummary") or {}
    if summary.get("status") != _EXPOSED:
        return None
    pairs = zip(summary.get("names") or [], summary.get("totalCounts") or [])
    latest = [(total, _month_label(name)) for name, total in pairs if total]
    return latest[-1] if latest else None


def _won_label(won: int) -> str:
    """원 단위 금액을 "137.1억원"으로, 1억 미만은 "-3,200만원"처럼 만원 단위로 적는다.
    억 단위 한 자리 반올림이 0.0억이 되는 작은 금액(적자 포함)을 "-0.0억원"으로 적지 않기 위해서다."""
    if abs(won) >= 100_000_000:
        return f"{won / 100_000_000:,.1f}억원"
    return f"{round(won / 10_000):,}만원"


def _funding_total(investment: dict) -> str | None:
    """투자 금액(원 단위로 보이는 값)을 Remember의 누적 투자금 표기("180억")에 맞춘다. 1억 미만·값 없음은 None."""
    amount = investment.get("amount") if investment.get("status") != "EMPTY" else None
    return f"{int(amount) // 100_000_000:,}억" if amount and int(amount) >= 100_000_000 else None


def _parse_jumpit(html: str) -> tuple[str, dict] | None:
    """점핏 공고 페이지에서 (본문 글자, 공고 객체)를 꺼낸다. 읽지 못하면 None."""
    posting = _position_object(html)
    if not posting:
        logger.warning("점핏 공고 데이터를 찾지 못함 — 사이트 구조가 바뀌었거나 공고 페이지가 아닐 수 있음")
        return None
    min_career, max_career = posting.get("minCareer"), posting.get("maxCareer")
    if posting.get("newcomer") and not min_career:
        career = f"신입 ~ {max_career}년" if max_career else "신입"
    elif min_career and max_career:
        career = f"{min_career}~{max_career}년"
    elif min_career:
        career = f"{min_career}년 이상"
    else:
        career = ""
    stacks = ", ".join(s.get("stack", "") for s in posting.get("techStacks") or [] if s.get("stack"))
    categories = ", ".join(c.get("name", "") for c in posting.get("jobCategories") or [] if c.get("name"))
    place = posting.get("location") or next(
        (p.get("address") for p in posting.get("workingPlaces") or [] if p.get("address")), "")
    parts = [
        f"회사명: {posting.get('companyName', '')}",
        f"직무: {posting.get('title', '')}",
        f"직무 분야: {categories}",
        f"회사 소개: {_plain(posting.get('serviceInfo'))}",
        f"기술스택: {stacks}",
        f"주요업무:\n{_plain(posting.get('responsibility'))}",
        f"자격요건:\n{_plain(posting.get('qualifications'))}",
        f"우대사항:\n{_plain(posting.get('preferredRequirements'))}",
        f"혜택 및 복지:\n{_plain(posting.get('welfares'))}",
        f"채용절차:\n{_plain(posting.get('recruitProcess'))}",
        f"근무지: {place}",
        f"경력: {career}",
        f"마감일: {posting.get('closedAt', '')}",
        f"웹사이트: {posting.get('companyUrl', '')}",
    ]
    text = "\n".join(
        p for p in parts
        if (": " in p and p.split(": ", 1)[1].strip())
        or (":\n" in p and p.split(":\n", 1)[1].strip())
    )
    return (text, posting) if text else None


def _posting_company(posting: dict) -> dict:
    """공고 객체에서 회사 관련 항목만 원본 그대로 꺼낸다. 공고 본문은 .raw.txt에 있어 보관하지 않는다."""
    keys = ("serialNumber", "encodedSerialNumber", "companyName", "companyUrl", "establishDate",
            "establishPeriod", "workingPlaces", "tags")
    return {k: posting.get(k) for k in keys}


async def _fetch_jumpit_company(client: httpx.AsyncClient, encoded: str) -> tuple[str, dict] | None:
    """점핏 기업 페이지에서 설립일·직원 수·평균 연봉·매출·투자·본사 위치를 추출한다.

    화면은 직원 수·연봉·매출을 로그인 전에 가리지만 값은 페이지 데이터에 들어 있다.
    값이 없는 회사는 해당 줄을 빼고, 실패해도 공고 분석 전체를 막지 않도록 None을 반환한다.
    반환은 (원문에 붙일 글자, 기업 페이지의 회사 객체 원본)."""
    try:
        resp = await _safe_get(client, f"https://jumpit.saramin.co.kr/company/{encoded}")
        resp.raise_for_status()
        info = _company_object(resp.text)
        if not info:
            logger.warning("점핏 기업 페이지에 회사 데이터가 없음 (company_id=%s)", encoded)
            return None
        parts = ["[점핏 기업 정보]"]
        if info.get("establishDate"):
            parts.append(f"설립: {info['establishDate']}")
        employees = _latest_employees(info)
        if employees:
            parts.append(f"임직원 수: {employees[0]:,}명 ({employees[1]} 기준)")
        salary = info.get("salary") or {}
        if salary.get("status") == _EXPOSED and salary.get("salary"):
            reliability = f" (신뢰도 {salary['reliability']})" if salary.get("reliability") else ""
            parts.append(f"평균 연봉: {int(salary['salary']) // 10_000:,}만원{reliability}")
        financial = info.get("financial") or {}
        if financial.get("status") == _EXPOSED:
            as_of = f" ({financial['updatedAt']} 기준)" if financial.get("updatedAt") else ""
            if financial.get("sales"):
                parts.append(f"연매출: {_won_label(int(financial['sales']))}{as_of}")
            if financial.get("opProfit"):
                parts.append(f"영업이익: {_won_label(int(financial['opProfit']))}{as_of}")
        investment = info.get("investment") or {}
        if investment.get("status") != "EMPTY" and investment.get("phase"):
            parts.append(f"투자 단계: {investment['phase']}")
        if _funding_total(investment):
            parts.append(f"누적 투자금: {_funding_total(investment)}")
        if info.get("companyAddress"):
            parts.append(f"본사 위치: {info['companyAddress']}")
        if len(parts) == 1:
            logger.warning("점핏 기업 페이지에서 뽑을 값이 없음 (company_id=%s)", encoded)
            return None
        return "\n".join(parts), info
    except httpx.HTTPError as e:
        logger.warning("점핏 기업 페이지 수집 실패 (company_id=%s): %s", encoded, _error_summary(e))
        return None
    except Exception:
        logger.exception("점핏 기업 페이지 수집 중 예상 못 한 오류 (company_id=%s)", encoded)
        return None


def _jumpit_eval_columns(payload: dict) -> dict:
    """점핏 회사 객체 원본에서 평가용 컬럼 값을 뽑는다. 모르면 None. 상장 여부는 태그(코스닥 등)뿐이라
    채우지 않는다. 투자 금액의 단위(원)는 공식 설명이 아니라 값의 크기(매출과 같은 자릿수)로 추정한 것이다."""
    employees = _latest_employees(payload)
    financial = payload.get("financial") or {}
    sales = financial.get("sales") if financial.get("status") == _EXPOSED else None
    investment = payload.get("investment") or {}
    stage = investment.get("phase") if investment.get("status") != "EMPTY" else None
    return {
        "company_name": payload.get("companyName") or None,
        "employee_count": f"{employees[0]:,}명 ({employees[1]} 기준)" if employees else None,
        "revenue_won": int(sales) if sales else None,
        "revenue_as_of": financial.get("updatedAt") if sales else None,
        "listing_status": None,
        "funding_stage": stage or None,
        "funding_total": _funding_total(investment),
    }


async def fetch(client: httpx.AsyncClient, url: str, html: str) -> tuple[str, dict | None]:
    # 점핏도 페이지에 구조화 데이터가 있어 같은 이유로 파싱 실패 시 범용 스크래핑으로
    # 넘어가지 않고 거부한다(회사 페이지 URL 등을 공고로 오인해 분석하는 것을 막는다).
    parsed = _parse_jumpit(html)
    if parsed:
        text, posting = parsed
        company = None
        encoded = posting.get("encodedSerialNumber")
        serial = posting.get("serialNumber")
        if encoded and serial:
            extra = await _fetch_jumpit_company(client, encoded)
            if extra:
                text = text + "\n\n" + extra[0]
                company = {
                    "source": "jumpit",
                    "source_url": f"https://jumpit.saramin.co.kr/company/{encoded}",
                    "company_payload": extra[1],
                    "posting_company_payload": _posting_company(posting),
                    "business_no": business_no(serial),
                    **_jumpit_eval_columns(extra[1]),
                }
        else:
            logger.warning("점핏 공고에서 회사 일련번호를 찾지 못해 기업 페이지를 건너뜀 (url=%s)", _log_url(url))
        return text[:_MAX_TEXT_CHARS], company
    logger.info("점핏 공고 본문을 읽지 못해 거부 (url=%s)", _log_url(url))
    raise ValueError(
        "이 URL에서 채용공고 정보를 찾을 수 없습니다. 개별 채용공고 페이지 URL인지 확인해주세요."
    )
