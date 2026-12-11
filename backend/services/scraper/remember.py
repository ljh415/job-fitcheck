"""리멤버 커리어(rememberapp.co.kr) 공고·기업 페이지 수집."""
import json
import logging
import re

import httpx

from .common import _MAX_TEXT_CHARS, _clean_rich_text, _error_summary, _log_url, _safe_get, business_no

logger = logging.getLogger(__name__)


def _remember_chip_facts(chips: list) -> tuple[str, str, str]:
    """리멤버 공고 페이지의 회사 요약 태그(chips)에서 (임직원 규모 구간, 투자 단계, 누적 투자금)을 읽는다.

    `startup_info`에 투자 단계("시리즈 C")와 임직원 규모 구간("51-300명")이 같은 이름으로
    섞여 오므로 값의 모양으로 구분한다 — 숫자+"명"이면 규모, 시리즈·Pre IPO 등이면 투자 단계.
    어느 쪽도 아닌 값은 모르는 것으로 두고 쓰지 않는다. 없으면 빈 문자열.
    """
    size = stage = funding = ""
    for chip in chips:
        value = (chip.get("value") or "").strip()
        if chip.get("category") == "startup_info":
            if re.search(r"\d\s*명", value):
                size = size or value
            elif re.search(r"시리즈|series|pre[\s-]*ipo|시드|seed|엔젤", value, re.IGNORECASE):
                stage = stage or value
        elif chip.get("category") == "investment":
            funding = funding or value.removeprefix("누적 투자").strip()
    return size, stage, funding


def _parse_remember(html: str) -> str | None:
    """리멤버 커리어 페이지의 __NEXT_DATA__ JSON에서 공고 정보를 추출.

    URL 패턴: career.rememberapp.co.kr/job/posting/{id}
    데이터 경로: props.pageProps.dehydratedState.queries[0].state.data.data
    """
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
        queries = (
            data.get("props", {})
            .get("pageProps", {})
            .get("dehydratedState", {})
            .get("queries", [])
        )
        if not queries:
            return None

        posting = queries[0].get("state", {}).get("data", {}).get("data", {})
        if not posting:
            return None

        org = posting.get("organization") or {}

        # 근무지
        addresses = posting.get("addresses") or []
        location = ""
        if addresses:
            addr = addresses[0]
            location = " ".join(
                p for p in [addr.get("addressLevel1", ""), addr.get("addressLevel2", "")] if p
            )

        # 경력
        min_exp = posting.get("minExperience")
        max_exp = posting.get("maxExperience")
        if min_exp and max_exp:
            career_str = f"{min_exp}~{max_exp}년"
        elif min_exp:
            career_str = f"{min_exp}년 이상"
        elif min_exp is None and max_exp is None:
            career_str = "경력 무관"  # 사이트가 두 값이 비면 "경력 무관"으로 표시한다
        else:
            career_str = ""

        # 연봉 (원 단위 → 만원)
        min_sal = posting.get("minSalary")
        max_sal = posting.get("maxSalary")
        if min_sal and max_sal:
            salary_str = f"{int(min_sal) // 10_000:,}만원 ~ {int(max_sal) // 10_000:,}만원"
        elif min_sal:
            salary_str = f"{int(min_sal) // 10_000:,}만원 이상"
        else:
            salary_str = ""

        employee_range, funding_stage, funding_total = _remember_chip_facts(posting.get("chips") or [])

        parts = [
            f"회사명: {org.get('name', '')}",
            f"직무: {posting.get('title', '')}",
            f"회사 소개: {_clean_rich_text(posting.get('introduction') or posting.get('companyDescription') or '')}",
            f"주요업무:\n{_clean_rich_text(posting.get('jobDescription', ''))}",
            f"자격요건:\n{_clean_rich_text(posting.get('qualifications', ''))}",
            f"우대사항:\n{_clean_rich_text(posting.get('preferredQualifications', ''))}",
            f"혜택 및 복지:\n{_clean_rich_text(posting.get('additionalInformation', ''))}",
            f"채용절차:\n{_clean_rich_text(posting.get('recruitingProcess', ''))}",
            f"근무지: {location}",
            f"경력: {career_str}",
            f"연봉: {salary_str}",
            f"임직원 규모: {employee_range}",
            f"투자 단계: {funding_stage}",
            f"누적 투자금: {funding_total}",
            f"웹사이트: {org.get('url', '')}",
        ]
        text = "\n".join(
            p for p in parts
            if (": " in p and p.split(": ", 1)[1].strip())
            or (":\n" in p and p.split(":\n", 1)[1].strip())
        )
        return text or None
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        logger.warning("리멤버 공고 데이터 해석 실패 — 사이트 구조가 바뀌었을 수 있음: %s: %s", type(e).__name__, e)
        return None


def _remember_company_id(html: str) -> int | None:
    """리멤버 공고 페이지의 __NEXT_DATA__에서 기업 ID를 읽는다."""
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not match:
        return None
    try:
        queries = json.loads(match.group(1))["props"]["pageProps"]["dehydratedState"]["queries"]
        return int(queries[0]["state"]["data"]["data"]["company"]["id"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _remember_posting_company(html: str) -> dict | None:
    """리멤버 공고 페이지에서 회사 관련 세 항목(chips·company·organization)만 원본 그대로
    꺼낸다. 공고 본문은 .raw.txt에 있어 보관하지 않는다. 못 찾으면 None."""
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not match:
        return None
    try:
        queries = json.loads(match.group(1))["props"]["pageProps"]["dehydratedState"]["queries"]
        posting = queries[0]["state"]["data"]["data"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
        logger.warning("리멤버 공고의 회사 부분을 읽지 못함: %s: %s", type(e).__name__, e)
        return None
    return {k: posting.get(k) for k in ("chips", "company", "organization")}


async def _fetch_remember_company(client: httpx.AsyncClient, company_id: int) -> tuple[str, dict] | None:
    """리멤버 기업 페이지에서 설립일·임직원 수·평균 연봉·본사 위치를 추출한다.

    공고 페이지에는 임직원 수 구간(chips)만 있고 정확한 수치는 기업 페이지에만 있다.
    리멤버에 값이 없는 회사(null)는 해당 줄을 빼고, 실패해도 공고 분석 전체를
    막지 않도록 None을 반환한다. 반환은 (원문에 붙일 글자, 기업 페이지 원본 dict).
    """
    try:
        resp = await _safe_get(client, f"https://career.rememberapp.co.kr/job/company/{company_id}")
        resp.raise_for_status()
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.DOTALL)
        if not m:
            logger.warning("리멤버 기업 페이지에 데이터가 없음 (company_id=%s)", company_id)
            return None
        queries = json.loads(m.group(1))["props"]["pageProps"]["dehydratedState"]["queries"]
        info = {}
        for q in queries:
            data = q.get("state", {}).get("data") or {}
            data = data.get("data", data)
            if isinstance(data, dict) and "employeeStatistics" in data:
                info = data
                break

        parts = ["[리멤버 기업 정보]"]
        if info.get("establishmentDate"):
            parts.append(f"설립일: {info['establishmentDate']}")
        # 월별 통계는 최신 월부터 오고 최신 월은 null일 수 있어 값이 있는 첫 달을 쓴다
        latest = next((s for s in info.get("employeeStatistics") or [] if s.get("total")), None)
        if latest:
            parts.append(f"임직원 수: {latest['total']:,}명 ({latest['month']} 기준)")
        avg_salary = (info.get("salaryStatistics") or {}).get("average")
        if avg_salary:
            parts.append(f"평균 연봉: {int(avg_salary) // 10_000:,}만원")
        if info.get("address"):
            parts.append(f"본사 위치: {info['address']}")
        if len(parts) == 1:
            logger.warning("리멤버 기업 페이지에서 뽑을 값이 없음 (company_id=%s)", company_id)
            return None
        return "\n".join(parts), info
    except httpx.HTTPError as e:
        logger.warning("리멤버 기업 페이지 수집 실패 (company_id=%s): %s", company_id, _error_summary(e))
        return None
    except Exception:
        logger.exception("리멤버 기업 페이지 수집 중 예상 못 한 오류 (company_id=%s)", company_id)
        return None


def _remember_eval_columns(payload: dict, posting: dict | None) -> dict:
    """리멤버 기업 페이지 원본(payload)과 공고 페이지의 회사 부분(posting)에서 평가용 컬럼
    값을 뽑는다. 임직원 수는 기업 페이지의 정확한 수치를 쓰고, 그게 비었을 때만 공고
    페이지 태그의 규모 구간("301-1,000명")을 원본 그대로 쓴다. 매출·상장 여부는 원본에 없다."""
    size, stage, funding = _remember_chip_facts((posting or {}).get("chips") or [])
    latest = next((s for s in payload.get("employeeStatistics") or [] if s.get("total")), None)
    return {
        "company_name": payload.get("name") or None,
        "employee_count": f"{latest['total']:,}명 ({latest['month']} 기준)" if latest else size or None,
        "revenue_won": None,
        "revenue_as_of": None,
        "listing_status": None,
        "funding_stage": stage or None,
        "funding_total": funding or None,
    }


async def fetch(client: httpx.AsyncClient, url: str, html: str) -> tuple[str, dict | None]:
    # 리멤버 커리어도 __NEXT_DATA__ JSON에 구조화 데이터 포함 — 같은 이유로
    # 구조화 파싱 실패 시 범용 스크래핑으로 넘어가지 않고 거부한다.
    text = _parse_remember(html)
    if text:
        company = None
        company_id = _remember_company_id(html)
        if company_id:
            extra = await _fetch_remember_company(client, company_id)
            if extra:
                text = text + "\n\n" + extra[0]
                posting_company = _remember_posting_company(html)
                company = {
                    "source": "remember",
                    "source_url": f"https://career.rememberapp.co.kr/job/company/{company_id}",
                    "company_payload": extra[1],
                    "posting_company_payload": posting_company,
                    "business_no": business_no(extra[1].get("businessCode")),
                    **_remember_eval_columns(extra[1], posting_company),
                }
        else:
            logger.warning("리멤버 공고에서 회사 번호를 찾지 못해 기업 페이지를 건너뜀 (url=%s)", _log_url(url))
        return text[:_MAX_TEXT_CHARS], company
    logger.info("리멤버 공고 본문을 읽지 못해 거부 (url=%s)", _log_url(url))
    raise ValueError(
        "이 URL에서 채용공고 정보를 찾을 수 없습니다. 개별 채용공고 페이지 URL인지 확인해주세요."
    )
