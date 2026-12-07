"""그 외 사이트 — 본문 영역만 추출한다(회사 정보 없음)."""
import logging

from bs4 import BeautifulSoup

from .common import _MAX_TEXT_CHARS, _log_url

logger = logging.getLogger(__name__)


def _extract_main_content(soup: BeautifulSoup) -> str:
    """불필요한 태그를 제거하고 본문 영역만 추출."""
    for tag in soup(["nav", "header", "footer", "script", "style", "aside", "iframe"]):
        tag.decompose()

    # main > article > #content 순으로 주요 영역 우선 탐색
    for selector in ["main", "article", "#content", "#job-content", ".job-description"]:
        el = soup.select_one(selector)
        if el:
            return el.get_text(separator="\n", strip=True)

    return soup.get_text(separator="\n", strip=True)


def extract(url: str, html: str) -> tuple[str, None]:
    soup = BeautifulSoup(html, "lxml")
    text = _extract_main_content(soup)

    # 추출된 본문이 300자 미만이면 JS 렌더링 사이트로 판단
    if len(text) < 300:
        logger.info("본문이 %d자뿐이라 JS 렌더링 사이트로 판단해 거부 (url=%s)", len(text), _log_url(url))
        raise ValueError(
            "이 URL은 JavaScript 렌더링이 필요해 자동 스크래핑이 어렵습니다. "
            "'텍스트 붙여넣기' 탭에서 공고 내용을 복사해 입력해주세요."
        )

    return text[:_MAX_TEXT_CHARS], None
