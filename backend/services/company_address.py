"""회사 주소 고르기 — company_info.company_address 값과 공고 파일(.md)에 넣는 주소를 정한다.

규칙: 국민연금 주소가 기본이다. 사이트(리멤버·점핏·원티드) 주소가 있고 구(시)가 국민연금과 다르면 사이트 주소를 쓴다
(국민연금은 옛 사업장을 가리킬 수 있고 사이트는 현재 본사 위치다). 구가 같으면 더 긴(자세한) 쪽. 사이트끼리는
리멤버·점핏이 원티드보다 앞(자세한 정도가 다르다). 둘 다 없으면 None. 시·도는 짧은 표기로 통일해 저장하고
나머지는 원문 그대로 둔다.
"""
import re

# 첫 단어가 정확히 이 이름일 때만 바꾼다. "광주시"는 경기도의 시라서 넣지 않는다.
_SIDO = {
    "서울특별시": "서울", "서울시": "서울", "경기도": "경기",
    "부산광역시": "부산", "부산시": "부산", "대구광역시": "대구", "대구시": "대구",
    "인천광역시": "인천", "인천시": "인천", "광주광역시": "광주",
    "대전광역시": "대전", "대전시": "대전", "울산광역시": "울산", "울산시": "울산",
    "세종특별자치시": "세종", "세종시": "세종", "강원도": "강원", "강원특별자치도": "강원",
    "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북",
    "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주", "제주도": "제주",
}
# 사이트 우선순위(앞이 우선). 원티드는 구 단위라 가장 뒤.
_SITE_ORDER = ("remember", "jumpit", "wanted")
_SITE_ADDRESS = {
    "remember": lambda p: p.get("address"),
    "jumpit": lambda p: p.get("companyAddress"),
    "wanted": lambda p: (p.get("companyInfo") or {}).get("location"),
}

ROW_LABEL = "회사 주소"
_ROW = re.compile(r"^\|\s*회사 주소\s*\|[^|\n]*\|[ \t]*\n", re.MULTILINE)
_ITEM = re.compile(r"^- \*\*회사 주소\*\*: [^\n]*\n", re.MULTILINE)
_SECTION = re.compile(r"^#{1,3}[ \t]*2\.[ \t]*회사 규모[^\n]*\n(?:[ \t]*\n)*", re.MULTILINE)
_TABLE_HEAD = re.compile(r"[ \t]*\|[^\n]*\|[ \t]*\n[ \t]*\|[\s:|-]+\|[ \t]*\n")


def normalize(address: str | None) -> str | None:
    """공백을 정리하고 첫 단어가 긴 시·도 이름이면 짧은 표기로 바꾼다. 빈 값이면 None."""
    words = (address or "").split()
    if not words:
        return None
    words[0] = _SIDO.get(words[0], words[0])
    return " ".join(words)


def _district(address: str) -> str | None:
    """시·도 다음 한 칸(구 또는 시). 시 아래에 구가 있으면 구까지("성남시 분당구")."""
    w = address.split()
    if len(w) < 2:
        return None
    return f"{w[1]} {w[2]}" if w[1].endswith("시") and len(w) > 2 and w[2].endswith("구") else w[1]


def site_address(source_data: dict | None) -> str | None:
    """source_data에서 우선순위가 가장 높은 사이트의 주소(정리한 것). 없으면 None."""
    for site in _SITE_ORDER:
        payload = ((source_data or {}).get(site) or {}).get("company_payload")
        address = normalize(_SITE_ADDRESS[site](payload) if isinstance(payload, dict) else None)
        if address:
            return address
    return None


def nps_address(nps_data: dict | None) -> str | None:
    rows = (nps_data or {}).get("workplace_rows") or []
    return normalize(rows[0].get("wkplRoadNmDtlAddr")) if rows else None


def pick(source_data: dict | None, nps_data: dict | None) -> str | None:
    site, nps = site_address(source_data), nps_address(nps_data)
    if not (site and nps):
        return site or nps
    a, b = _district(site), _district(nps)
    # "성남시"와 "성남시 분당구"처럼 한쪽이 시까지만 적었으면 같은 곳으로 본다
    if a and b and a != b and not (a.startswith(b + " ") or b.startswith(a + " ")):
        return site
    return site if len(site) > len(nps) else nps


def apply_to_body(body: str, address: str) -> str:
    """본문 "2. 회사 규모" 절의 맨 윗줄에 `회사 주소`를 넣는다(이미 있으면 값만 바꾼다). 절 첫머리가 표면 표 행,
    아니면 목록 줄이다. 절이 없으면 그대로 둔다. 적합도 리포트 안은 건드리지 않는다(리포트 앞 본문만 넘겨야 한다)."""
    row, item = f"| {ROW_LABEL} | {address} |\n", f"- **{ROW_LABEL}**: {address}\n"
    if _ROW.search(body):
        return _ROW.sub(lambda m: row, body, count=1)
    if _ITEM.search(body):
        return _ITEM.sub(lambda m: item, body, count=1)
    section = _SECTION.search(body)
    if not section:
        return body
    head = _TABLE_HEAD.match(body, section.end())
    if head:  # 표: 머리줄과 구분줄 바로 아래가 맨 윗줄
        return body[:head.end()] + row + body[head.end():]
    return body[:section.end()] + item + "\n" + body[section.end():]
