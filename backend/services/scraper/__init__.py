"""
URL 스크래핑 모듈.

지원 사이트(모듈별):
- wanted.py: 원티드. __NEXT_DATA__ JSON에서 직접 파싱 (JS 렌더링 불필요)
- remember.py: 리멤버 커리어. __NEXT_DATA__ JSON에서 직접 파싱
- generic.py: 일반 사이트. BeautifulSoup으로 main/article 영역 추출

JS 렌더링이 필요한 사이트(잡코리아, 사람인 등)는 본문이 짧게 나오므로
ValueError를 raise해 프론트에서 텍스트 붙여넣기를 유도한다.
"""
import httpx

from . import generic, jumpit, remember, wanted
# SSRFBlockedError·apply_company_page_values·business_no·format_revenue는 바깥에서 services.scraper.<이름>으로 쓴다
from .common import (  # noqa: F401
    _HEADERS, SSRFBlockedError, _safe_get, apply_company_page_values, business_no, format_revenue,
)
from .wanted import is_wanted_host


def has_platform_scraper(url: str) -> bool:
    """전용 스크래퍼(원티드·점핏·리멤버)가 맡는 주소인가. 아니면 일반 사이트(etc)다."""
    return is_wanted_host(url) or jumpit.is_jumpit_host(url) or "rememberapp.co.kr" in url


async def fetch_url(url: str) -> tuple[str, dict | None]:
    """URL에서 채용공고 텍스트와 회사 정보를 추출한다.

    반환은 (원문 글자, 회사 정보). 회사 정보는 기업 페이지 수집에 성공한 원티드·리멤버
    공고만 있고 나머지는 None이다. 회사 정보 키: source,
    source_url(기업 페이지 주소), company_payload(기업 페이지 원본),
    posting_company_payload(공고 페이지의 회사 부분 — 리멤버는 chips·company·organization, 원티드는 사업자번호를 담은 회사 객체),
    employee_count·revenue_won·revenue_as_of·listing_status(원티드·리멤버),
    funding_stage·funding_total(리멤버만)은 원본에서 뽑은 평가용 값, 모르면 None.
    business_no는 사업자번호(숫자 10자리, 모르면 None) — 원티드는 공고 페이지의 회사 객체,
    리멤버는 기업 페이지 원본, 점핏은 공고의 회사 일련번호에서 온다.

    Raises:
        ValueError: JS 렌더링이 필요해 스크래핑이 불가능한 사이트
        httpx.HTTPError: 네트워크 오류 또는 4xx/5xx 응답
    """
    async with httpx.AsyncClient(headers=_HEADERS, timeout=20) as client:
        response = await _safe_get(client, url)
        response.raise_for_status()
        html = response.text

        if is_wanted_host(url):
            return await wanted.fetch(client, url, html)

        if jumpit.is_jumpit_host(url):
            return await jumpit.fetch(client, url, html)

        if "rememberapp.co.kr" in url:
            return await remember.fetch(client, url, html)

    return generic.extract(url, html)
