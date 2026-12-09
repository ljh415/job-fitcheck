"""스크래퍼 공용 부분 — 요청 안전장치(SSRF 방어), 요청 상수, 사이트 공통 도우미, 회사 페이지 값 반영."""
import asyncio
import ipaddress
import re
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
}

# LLM 입력 토큰 절약을 위해 약 6,000 토큰 분량으로 제한
_MAX_TEXT_CHARS = 24_000

_ALLOWED_SCHEMES = {"http", "https"}
_MAX_REDIRECTS = 5
# 채용공고 페이지는 보통 수백 KB~2MB 수준. 그 대비 넉넉하게 잡아 비정상적으로
# 큰 응답(잘못된 URL, 대용량 파일 등)만 걸러내는 안전판.
_MAX_RESPONSE_BYTES = 10 * 1024 * 1024


def _log_url(url: str) -> str:
    """로그에는 주소의 ? 앞부분만 남긴다 — 뒤의 추적용 코드가 길고 원인 파악에 필요 없다."""
    return url.split("?")[0]


def _error_summary(e: httpx.HTTPError) -> str:
    """오류 응답은 번호만(기본 문구에는 접속에 쓴 IP와 안내문이 길게 붙는다), 나머지는 종류와 내용."""
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    return f"{type(e).__name__}: {e}"


class SSRFBlockedError(ValueError):
    """사용자 입력 URL이 내부/사설 네트워크를 가리켜 요청을 차단했을 때 발생."""


def _is_blocked_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_reserved or ip.is_multicast or ip.is_unspecified
    )


async def _resolve_public_address(hostname: str) -> str:
    """호스트명의 DNS 응답 중 사설/루프백 등이 하나라도 있으면 차단하고, 검증에 사용한
    주소를 그대로 반환한다. 검증(DNS 조회)과 실제 연결을 별도로 조회하면 그 사이 응답이
    바뀌는 DNS 리바인딩으로 SSRF 방어가 무력화될 수 있어, 반환된 주소로 직접 연결해야 한다."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(hostname, None)
    except OSError as e:
        raise SSRFBlockedError(f"호스트를 확인할 수 없습니다: {hostname}") from e
    if not infos:
        raise SSRFBlockedError(f"호스트를 확인할 수 없습니다: {hostname}")
    for info in infos:
        ip_str = info[4][0]
        if _is_blocked_ip(ip_str):
            raise SSRFBlockedError(f"내부/사설 네트워크로의 요청은 차단됩니다: {hostname} → {ip_str}")
    return infos[0][4][0]


def _pin_to_ip(url: str, ip: str) -> str:
    """URL의 호스트 부분만 검증된 IP로 교체한다 (포트는 유지)."""
    parsed = urlparse(url)
    ip_literal = f"[{ip}]" if ":" in ip else ip
    netloc = f"{ip_literal}:{parsed.port}" if parsed.port else ip_literal
    return parsed._replace(netloc=netloc).geturl()


def _listing_label(corp_class: str | None, ticker: str | None) -> str | None:
    """상장 여부를 확실히 알 수 있을 때만 값을 돌려준다 — 상장 구분이 코스피·코스닥이거나
    종목 코드가 있을 때. 둘 다 없으면 모르는 것이라 None이다(법인 유형은 상장 여부와 무관)."""
    if corp_class in ("코스피", "코스닥"):
        return corp_class
    return "상장" if ticker else None


async def _safe_get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """SSRF 방지: 요청 전 및 각 redirect마다 스킴/호스트/DNS 목적지를 재검사하고,
    검증에 사용한 IP로 직접 연결한다 (DNS 리바인딩으로 검증 후 연결 대상이 바뀌는 것을 방지).
    Host 헤더와 TLS SNI는 원래 호스트명으로 유지해 가상호스팅/인증서 검증이 정상 동작하게 한다.
    응답은 스트리밍으로 받아 _MAX_RESPONSE_BYTES를 넘기면 즉시 중단한다
    (Content-Length가 없거나 거짓인 응답도 실제 수신 바이트 기준으로 막기 위함)."""
    current_url = url
    for _ in range(_MAX_REDIRECTS + 1):
        parsed = urlparse(current_url)
        if parsed.scheme not in _ALLOWED_SCHEMES:
            raise SSRFBlockedError(f"허용되지 않은 URL 스킴입니다: {parsed.scheme}")
        if not parsed.hostname:
            raise SSRFBlockedError("URL에 호스트가 없습니다.")
        ip = await _resolve_public_address(parsed.hostname)
        pinned_url = _pin_to_ip(current_url, ip)
        extensions = {"sni_hostname": parsed.hostname} if parsed.scheme == "https" else {}
        request = client.build_request(
            "GET", pinned_url, headers={"Host": parsed.netloc}, extensions=extensions, **kwargs
        )
        response = await client.send(request, stream=True, follow_redirects=False)
        try:
            if response.status_code in (301, 302, 303, 307, 308) and "location" in response.headers:
                current_url = urljoin(current_url, response.headers["location"])
                continue
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > _MAX_RESPONSE_BYTES:
                raise ValueError(f"응답 크기가 너무 큽니다 ({int(content_length):,} bytes).")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > _MAX_RESPONSE_BYTES:
                    raise ValueError(f"응답 크기가 제한({_MAX_RESPONSE_BYTES // (1024*1024)}MB)을 초과했습니다.")
            # aiter_bytes()는 이미 압축을 해제한 바이트를 반환하므로, 원본 헤더의
            # content-encoding/content-length를 그대로 넘기면 httpx.Response가 이미 풀린
            # 데이터를 다시 압축 해제하려다 실패한다 (DecodingError). 재구성 시 제거.
            headers = httpx.Headers(response.headers)
            headers.pop("content-encoding", None)
            headers.pop("content-length", None)
            return httpx.Response(
                status_code=response.status_code,
                headers=headers,
                content=bytes(body),
                request=response.request,
            )
        finally:
            await response.aclose()
    raise SSRFBlockedError("리다이렉트 횟수가 너무 많습니다.")


def _clean_rich_text(value: str) -> str:
    """리치텍스트 에디터로 작성된 JSON 필드(주요업무·자격요건 등)에 섞여 있는
    HTML 태그(<p>, <li>, <br> 등)를 제거하고 순수 텍스트만 남긴다."""
    if not value or "<" not in value:
        return value
    return BeautifulSoup(value, "lxml").get_text(separator="\n", strip=True)


# 공고 필드 ← 회사 페이지 값(company_info 컬럼) 대응. 매출(revenue_status)은 금액·기준일을 글자로
# 만들어야 해서 format_revenue로 따로 다룬다.
_COMPANY_PAGE_FIELDS = (
    ("company_name", "company_name"),
    ("employee_count", "employee_count"),
    ("investment_stage", "funding_stage"),
    ("funding_total", "funding_total"),
)


def business_no(value) -> str | None:
    """사업자번호 값에서 숫자만 남기고, 정확히 10자리일 때만 돌려준다(하이픈 유무가 사이트마다 다르다)."""
    digits = re.sub(r"\D", "", str(value or ""))
    return digits if len(digits) == 10 else None


def format_revenue(revenue_won: int | None, revenue_as_of: str | None) -> str | None:
    """매출 금액(원)을 "82.9억원 (2024-12-31 기준)"으로 만든다 — 억 단위 소수점 한 자리 사사오입,
    기준일이 날짜 모양이 아니면 괄호를 생략한다. 금액이 없거나 반올림하면 0.0억이 되는 작은
    값이면 None(덮어쓰지 않음)."""
    if not revenue_won:
        return None
    eok = (Decimal(int(revenue_won)) / Decimal(100_000_000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if eok <= 0:
        return None
    as_of = re.match(r"\d{4}-\d{2}-\d{2}", revenue_as_of or "")
    return f"{eok:,}억원" + (f" ({as_of.group()} 기준)" if as_of else "")


def apply_company_page_values(extracted: dict, company: dict | None) -> None:
    """AI가 공고에서 뽑은 값(extracted)을 스크래퍼가 회사 페이지에서 받은 값(company)으로 고친다.
    페이지 값이 있으면 덮어쓰거나 채우고(AI 값 유무와 상관없이), 없으면 AI 값을 그대로 둔다.
    company가 없으면(회사 페이지가 없는 입력) 아무것도 하지 않는다."""
    if not company:
        return
    values = {field: company.get(column) for field, column in _COMPANY_PAGE_FIELDS}
    values["revenue_status"] = format_revenue(company.get("revenue_won"), company.get("revenue_as_of"))
    for field, value in values.items():
        if value:
            extracted[field] = value
