"""국민연금 가입 사업장 내역 조회(공공데이터포털 15083277, NpsBplcInfoInqireServiceV2).

회사 1곳을 사업장 한 곳으로 좁혀 최근 12개월의 가입자·신규취득·상실 수를 받아 온다.
- 사업장 검색 1회(이름 부분 일치, 100행씩) + 달마다 상세·기간별 현황 각 1회라 회사 1곳에 최대 약 25회 호출한다.
  일일 한도는 오퍼레이션별 10000건, 초당 30건이다.
- API는 사업자번호를 앞 6자리 + `****`로만 준다. 3인 이상 법인만 있어 3인 미만·개인사업장은 조회되지 않는다.
- 제공 시점 기준 1년치만 유지되고 월 단위(매월 15일 이후 갱신)이며 기간 파라미터가 없어 한 달씩 호출해야 한다.
- 사업장이 한 곳으로 안 좁혀지면(여럿·없음) 값을 만들지 않는다. 호출 자체가 실패한 것(NpsError)과 "없음"은 다르다.

`nps_data`에 저장하는 값은 API 응답 원본을 모은 JSON이다(lookup()이 만든다).
"""
import logging
import re
import time
import unicodedata
from datetime import datetime
from urllib.parse import quote, urlencode

import httpx

from config import settings

logger = logging.getLogger(__name__)

_BASE = "https://apis.data.go.kr/B552015/NpsBplcInfoInqireServiceV2/"
_MAX_SEARCH_PAGES = 10   # 이름 검색이 수천 행인 회사(토스 등)에서 끝없이 받지 않도록 하는 상한
_PAGE_ROWS = 100
_MONTHS = 12
_RETRIES = 3

# 영문 약자 법인명은 국민연금에 한글로 등록돼 있다("SK온" → "에스케이온주식회사"). 영문 단어의 일부
# (TVING의 TV)는 바꾸지 않도록 앞뒤가 영문자가 아닐 때만 바꾼다.
_ABBREVIATIONS = (("SK", "에스케이"), ("GS", "지에스"), ("LG", "엘지"), ("KB", "케이비"), ("CJ", "씨제이"), ("TV", "티브이"))
_CORP_WORDS = re.compile(r"주식회사|유한책임회사|유한회사|\(주\)|\(유\)|\(사\)")


class NpsError(Exception):
    """국민연금 API 호출 자체가 실패했다(키 없음·한도 초과·네트워크·응답 형식 오류)."""


def strip_name(name: str | None) -> str:
    """검색어로 쓸 이름: 영문 괄호 병기·법인 표기를 지우고 영문 약자를 한글로 바꾼다."""
    s = unicodedata.normalize("NFKC", name or "")
    s = re.sub(r"\([A-Za-z0-9 .,&'-]+\)", "", s)
    for abbr, hangul in _ABBREVIATIONS:
        s = re.sub(rf"(?<![A-Za-z]){abbr}(?![A-Za-z])", hangul, s)
    return _CORP_WORDS.sub("", s).strip()


def normalize_name(name: str | None) -> str:
    """이름 비교용 키: strip_name 후 공백·구두점을 지우고 소문자로."""
    return re.sub(r"[\s.,·\-_/&'\"()]", "", strip_name(name)).lower()


def _call(operation: str, **params) -> dict:
    """오퍼레이션 하나를 호출해 응답의 body를 돌려준다. 실패는 재시도 후 NpsError."""
    key = settings.data_go_kr_api_key
    if not key:
        raise NpsError("DATA_GO_KR_API_KEY가 설정돼 있지 않다")
    # 인증키는 이미 URL 인코딩된 형태로 발급되기도 해서(%가 있으면) 그대로 쓴다.
    query = urlencode({"dataType": "json", **params})
    url = f"{_BASE}{operation}?serviceKey={key if '%' in key else quote(key, safe='')}&{query}"
    last = ""
    for attempt in range(_RETRIES):
        try:
            response = httpx.get(url, timeout=40)
            response.raise_for_status()
            body = response.json()["response"]
            if body["header"]["resultCode"] != "00":
                raise NpsError(f"{operation} 응답 오류 {body['header']['resultCode']} {body['header'].get('resultMsg', '')}")
            return body["body"]
        except NpsError:
            raise
        except (httpx.HTTPError, ValueError, KeyError) as e:
            last = f"{type(e).__name__}"
            time.sleep(1 + attempt)
    # 응답 URL에 인증키가 들어 있어 예외 문구를 그대로 쓰지 않는다
    raise NpsError(f"{operation} 호출 실패({last})")


def _items(body: dict) -> list[dict]:
    items = (body.get("items") or {})
    items = items.get("item", []) if isinstance(items, dict) else items
    return [items] if isinstance(items, dict) else list(items or [])


def search_workplaces(name: str, business_no6: str | None = None, call=_call) -> list[dict]:
    """이름(부분 일치)으로 사업장 행(사업장×월)을 찾는다. 번호 앞 6자리가 있으면 같이 건다."""
    rows: list[dict] = []
    for page in range(1, _MAX_SEARCH_PAGES + 1):
        params = {"wkplNm": strip_name(name), "numOfRows": _PAGE_ROWS, "pageNo": page}
        if business_no6:
            params["bzowrRgstNo"] = business_no6
        body = call("getBassInfoSearchV2", **params)
        rows += _items(body)
        if page * _PAGE_ROWS >= int(body.get("totalCount") or 0):
            break
    return rows


def pick_workplace(rows: list[dict], name: str, business_no6: str | None) -> tuple[str, list[dict]]:
    """검색 행에서 사업장 한 곳을 고른다. 돌려주는 값은 (상태, 그 사업장의 월별 행).

    상태: "matched"(한 곳으로 좁혀짐) | "ambiguous"(여럿) | "none"(없음).
    사업장은 (정규화한 이름, 번호 앞 6자리)로 구분한다 — 월에 따라 "지신"/"주식회사 지신"처럼 표기가
    달라도 같은 사업장으로 이어 붙인다. 번호가 있으면 같은 번호의 사업장이 하나뿐일 때, 여럿이면
    이름이 정확히 같은 사업장이 하나뿐일 때 확정한다. 번호가 없으면 이름이 정확히 같은 사업장만 본다."""
    want = normalize_name(name)
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        prefix = str(row.get("bzowrRgstNo") or "")[:6]
        if business_no6 and prefix != business_no6:
            continue
        groups.setdefault((normalize_name(row.get("wkplNm")), prefix), []).append(row)
    candidates = {k: v for k, v in groups.items() if k[0] == want}
    if business_no6 and len(groups) == 1:
        candidates = groups
    elif business_no6 and not candidates and groups:
        return "ambiguous", []
    if not candidates:
        return "none", []
    if len(candidates) > 1:
        return "ambiguous", []
    return "matched", next(iter(candidates.values()))


def lookup(name: str, business_no: str | None = None, call=_call) -> dict:
    """회사 1곳을 조회한다.

    business_no는 사업자번호 10자리(앞 6자리만 쓴다). 마스킹된 번호(`375870****`)면 앞 6자리만 남는다.
    돌려주는 dict의 status는 "matched"|"ambiguous"|"none"이고, matched일 때만 nps_data(응답 원본 JSON용
    dict)가 들어 있다. 호출 실패는 NpsError."""
    digits = re.sub(r"\D", "", business_no or "")
    prefix = digits[:6] if len(digits) >= 6 else None
    status, rows = pick_workplace(search_workplaces(name, prefix, call), name, prefix)
    if status != "matched":
        return {"status": status, "nps_data": None}

    by_month: dict[str, dict] = {}
    for row in rows:
        by_month.setdefault(str(row["dataCrtYm"]), row)
    detail, period = {}, {}
    for ym in sorted(by_month, reverse=True)[:_MONTHS]:
        seq = by_month[ym]["seq"]
        detail[ym] = (_items(call("getDetailInfoSearchV2", seq=seq)) or [{}])[0]
        period[ym] = (_items(call("getPdAcctoSttusInfoSearchV2", seq=seq, dataCrtYm=ym)) or [{}])[0]
    nps_data = {
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "query": {"name": name, "business_no6": prefix},
        "workplace_rows": [by_month[ym] for ym in sorted(detail, reverse=True)],
        "detail": detail,
        "period": period,
    }
    return {"status": "matched", "nps_data": nps_data}


def lookup_names(names: list[str | None], business_no: str | None = None, call=_call) -> dict:
    """이름을 차례로 조회해 처음으로 사업장 한 곳으로 확정되는 결과를 돌려준다(앞에서부터 대표 이름, 별칭 순).
    확정이 없으면 여럿이 한 번이라도 있었으면 "ambiguous", 아니면 "none". 같은 이름은 한 번만 조회한다."""
    status, seen = "none", set()
    for name in names:
        key = normalize_name(name)
        if not key or key in seen:
            continue
        seen.add(key)
        got = lookup(name, business_no, call)
        if got["status"] == "matched":
            return got
        if got["status"] == "ambiguous":
            status = "ambiguous"
    return {"status": status, "nps_data": None}


def workplace_name(nps_data: dict) -> str | None:
    """nps_data에 담긴 사업장의 국민연금 등록 이름(가장 최근 달 기준)."""
    rows = nps_data.get("workplace_rows") or []
    return rows[0].get("wkplNm") if rows else None


def monthly(nps_data: dict) -> list[dict]:
    """nps_data에서 월별 값(최신 먼저)을 뽑는다: [{ym, members, acquired, lost}]. 응답에 값이 없는 칸은 None."""
    def num(item, field):
        value = (item or {}).get(field)
        return int(value) if value not in (None, "") else None
    return [
        {"ym": ym, "members": num(nps_data["detail"].get(ym), "jnngpCnt"),
         "acquired": num(nps_data["period"].get(ym), "nwAcqzrCnt"), "lost": num(nps_data["period"].get(ym), "lssJnngpCnt")}
        for ym in sorted(nps_data["detail"], reverse=True)
    ]


def employee_count_text(nps_data: dict) -> str | None:
    """가장 최근 달의 가입자 수를 "54명 (국민연금 기준 2026-10)" 형태로. 가입자 수가 없으면 None."""
    for month in monthly(nps_data):
        if month["members"] is not None:
            return f"{month['members']}명 (국민연금 기준 {month['ym'][:4]}-{month['ym'][4:]})"
    return None
