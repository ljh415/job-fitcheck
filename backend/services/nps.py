"""국민연금 가입 사업장 내역 조회(공공데이터포털 15083277, NpsBplcInfoInqireServiceV2).

회사의 사업장들을 찾아 최근 12개월의 가입자·신규취득·상실 수를 받아 온다.
- 번호를 알면 "번호 앞 6자리가 같고 이름이 이 회사의 사업장(is_workplace_of)인" 등록 사업장을 모두 합산한다(공장·지점·현장이 따로 등록돼 있다).
  앞 6자리는 무관한 회사들이 같이 쓰므로 번호만으로는 합산하지 않는다.
- 지점은 번호가 따로 나올 수 있어(가운데 두 자리 85) 앞 6자리가 달라도 이 회사의 지점(is_branch_of)이면 더한다.
- 사업장 검색(이름 부분 일치, 100행씩) + 사업장·달마다 상세·기간별 현황 각 1회라, 사업장 한 곳이면 약 25회 호출하고 사업장 수만큼 는다.
  일일 한도는 오퍼레이션별 10000건, 초당 30건이다.
- API는 사업자번호를 앞 6자리 + `****`로만 준다. 3인 이상 법인만 있어 3인 미만·개인사업장은 조회되지 않는다.
- 제공 시점 기준 1년치만 유지되고 월 단위(매월 15일 이후 갱신)이며 기간 파라미터가 없어 한 달씩 호출해야 한다.
- 어느 회사인지 안 정해지면(번호 없이 같은 이름 여럿·없음) 값을 만들지 않는다. 호출 자체가 실패한 것(NpsError)과 "없음"은 다르다.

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
# nps_data 안의 12개월 수신 상태 표시(값은 services/nps_fill.py가 정하고 services/pension_file.py가 파일에 옮긴다)
MONTHS_STATUS = "months_status"
MONTHS_FAILED = "failed"            # 12개월 못 받음(재분석 때 다시 채운다)
MONTHS_API_LIMITED = "api_limited"  # API가 준 만큼만(다시 조회하지 않는다)
MONTHS_NO_KEY = "no_key"            # 인증키가 없어 12개월 못 받음(재분석 때 다시 채운다)

# 영문 약자 법인명은 국민연금에 한글로 등록돼 있다("SK온" → "에스케이온주식회사"). 영문 단어의 일부
# (TVING의 TV)는 바꾸지 않도록 앞뒤가 영문자가 아닐 때만 바꾼다.
_ABBREVIATIONS = (("SK", "에스케이"), ("GS", "지에스"), ("LG", "엘지"), ("KB", "케이비"), ("CJ", "씨제이"), ("TV", "티브이"))
_PART_KEYS = ("workplace_rows", "detail", "period")   # 사업장 한 곳의 데이터
_SITE_ENDINGS = ("사업장", "공장", "지점", "점", "센터", "캠퍼스")
_CORP_WORDS = re.compile(r"주식회사|유한책임회사|유한회사|\(주\)|\(유\)|\(사\)")


class NpsError(Exception):
    """국민연금 API 호출 자체가 실패했다(키 없음·한도 초과·네트워크·응답 형식 오류)."""


class NpsKeyMissing(NpsError):
    """인증키가 설정돼 있지 않다. 다시 시도해도 같으므로 재시도하지 않는다."""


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
        raise NpsKeyMissing("DATA_GO_KR_API_KEY가 설정돼 있지 않다")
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


def hangul_part(name: str | None) -> str | None:
    """이름에서 법인 표기를 지우고 가장 긴 한글 덩어리를 돌려준다(2자 미만이면 None). API는 영문자가 든
    검색어를 못 찾는데("SK이노베이션", "비큐AI"), 한글 덩어리에 번호를 걸면 찾는다. strip_name과 달리 영문
    약자를 한글로 바꾸지 않는다 — 국민연금에 영문 그대로 등록된 이름("SK이노베이션")은 바꾸면 안 잡힌다."""
    parts = re.findall(r"[가-힣]+", _CORP_WORDS.sub("", unicodedata.normalize("NFKC", name or "")))
    best = max(parts, key=len) if parts else ""
    return best if len(best) >= 2 else None


def search_workplaces(name: str, business_no6: str | None = None, call=_call) -> list[dict]:
    """이름(부분 일치)으로 사업장 행(사업장×월)을 찾는다. 번호 앞 6자리가 있으면 같이 건다."""
    return _search(strip_name(name), business_no6, call)


def _search(term: str, business_no6: str | None, call) -> list[dict]:
    """검색어를 이름 정리 없이 그대로 API에 보낸다."""
    rows: list[dict] = []
    for page in range(1, _MAX_SEARCH_PAGES + 1):
        params = {"wkplNm": term, "numOfRows": _PAGE_ROWS, "pageNo": page}
        if business_no6:
            params["bzowrRgstNo"] = business_no6
        body = call("getBassInfoSearchV2", **params)
        rows += _items(body)
        if page * _PAGE_ROWS >= int(body.get("totalCount") or 0):
            break
    else:
        logger.warning("국민연금 검색 결과가 %d행을 넘어 일부만 봤다: %s", _MAX_SEARCH_PAGES * _PAGE_ROWS, term)
    return rows


def pick_workplace(rows: list[dict], name: str, business_no6: str | None) -> tuple[str, list[list[dict]]]:
    """검색 행에서 회사의 사업장들을 고른다. 돌려주는 값은 (상태, 사업장별 월별 행 목록).

    상태: "matched"(확정) | "ambiguous"(여럿) | "none"(없음). 탈퇴 사업장 행은 보지 않는다.
    사업장은 (정규화한 이름, 번호 앞 6자리)로 구분한다 — 월에 따라 "지신"/"주식회사 지신"처럼 표기가
    달라도 같은 사업장으로 이어 붙인다. 번호가 있으면 같은 번호에서 이 회사의 사업장(is_workplace_of) 전부이고,
    그런 곳이 없으면 그 번호의 사업장이 하나뿐일 때만 그것이다. 번호가 있고 그 번호에서 확정되면 지점(is_branch_of)도
    더한다. 번호가 없으면 이름이 정확히 같은 사업장 하나만 본다."""
    want = normalize_name(name)
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        prefix = str(row.get("bzowrRgstNo") or "")[:6]
        other = business_no6 and prefix != business_no6
        if str(row.get("wkplJnngStcd") or "1") == "2" or (other and not is_branch_of(row.get("wkplNm"), prefix, name)):
            continue
        groups.setdefault((normalize_name(row.get("wkplNm")), prefix), []).append(row)
    if business_no6:
        own = [v for k, v in groups.items() if k[1] == business_no6]
        members = [v for v in own if is_workplace_of(v[0].get("wkplNm"), name)]
        if not members and len(own) == 1:
            members = own
        if not members:
            return ("ambiguous" if own else "none"), []
        return "matched", members + [v for k, v in groups.items() if k[1] != business_no6]
    candidates = [v for k, v in groups.items() if k[0] == want]
    if len(candidates) != 1:
        return ("ambiguous" if candidates else "none"), []
    return "matched", candidates


def is_workplace_of(workplace_name: str | None, company_name: str | None) -> bool:
    """사업장 이름이 이 회사의 것인가. 회사명으로 시작하고, 회사명 뒤가 공백·`-`·괄호·법인 표기 등으로 끊기거나
    바로 이어졌으면 사업장을 뜻하는 말로 끝나야 한다("그렙게임즈"처럼 다른 단어가 붙은 별도 법인을 합치지 않는다)."""
    key, full = normalize_name(company_name), normalize_name(workplace_name)
    if not key or not full.startswith(key):
        return False
    return full.endswith(_SITE_ENDINGS) or _cut_after(workplace_name, key)


def is_branch_of(workplace_name: str | None, prefix: str, company_name: str | None) -> bool:
    """번호가 다른 사업장이 이 회사의 지점인가: 지점 번호(가운데 두 자리 85)이고, 이름이 회사명이거나 회사명 뒤가
    끊겨야 한다. 번호가 달라 이름만이 근거라서 "…점"으로 끝나는 것만으로는 받지 않는다."""
    key = normalize_name(company_name)
    return bool(key) and prefix[3:5] == "85" and _cut_after(workplace_name, key)


def _cut_after(workplace_name: str | None, key: str) -> bool:
    """사업장 이름이 key(정규화한 회사명)와 같거나, key 바로 뒤가 공백·구두점·법인 표기로 끊기는가."""
    if normalize_name(workplace_name) == key:
        return True
    words = re.split(r"[\s.,·\-_/&'\"()]+", _CORP_WORDS.sub(" ", unicodedata.normalize("NFKC", workplace_name)).strip())
    return any("".join(normalize_name(w) for w in words[:i]) == key for i in range(1, len(words)))


def part_key(workplace_name: str | None, business_no) -> tuple[str, str]:
    """사업장 구분 키. 본점과 지점이 같은 이름일 수 있어 번호를 같이 본다."""
    return normalize_name(workplace_name), str(business_no or "")[:6]


def lookup(name: str, business_no: str | None = None, call=_call, branches=()) -> dict:
    """회사 1곳을 조회한다.

    business_no는 사업자번호 10자리(앞 6자리만 쓴다). 마스킹된 번호(`375870****`)면 앞 6자리만 남는다.
    branches는 번호가 다른 지점의 [(사업장 이름, 번호 앞 6자리)]다. API는 이름으로만 전국을 찾을 수 없어, 월간 CSV에서
    알아낸 것을 받아 하나씩 조회한다.
    돌려주는 dict의 status는 "matched"|"ambiguous"|"none"이고, matched일 때만 nps_data(응답 원본 JSON용
    dict)가 들어 있다. 호출 실패는 NpsError."""
    digits = re.sub(r"\D", "", business_no or "")
    prefix = digits[:6] if len(digits) >= 6 else None
    rows = search_workplaces(name, prefix, call)
    # 번호가 있는데 0건이면 한글 덩어리 + 번호로 한 번 더 찾는다(영문자가 든 이름은 검색어로 못 찾는다).
    # 이름 전체가 한글이라 같은 검색어가 되면 다시 부르지 않는다.
    retry = hangul_part(name)
    if not rows and prefix and retry and retry != strip_name(name):
        rows = _search(retry, prefix, call)
    # 지점 등록명은 가운데에 법인 표기가 끼어("…(주)서울본부") 그 이름으로는 못 찾는다. 회사 이름에 지점 번호를 건다.
    for branch_no in dict.fromkeys(no for _, no in branches):
        rows += _search(hangul_part(name) or strip_name(name), branch_no, call)
    status, workplaces = pick_workplace(rows, name, prefix)
    if status != "matched":
        return {"status": status, "nps_data": None}

    # 달은 회사 전체의 최근 것으로 자른다(일찍 닫힌 사업장만 있는 옛 달이 합계에 끼지 않게)
    months = sorted({str(r["dataCrtYm"]) for g in workplaces for r in g}, reverse=True)[:_MONTHS]
    parts = [_fetch_workplace(g, call, months) for g in workplaces if any(str(r["dataCrtYm"]) in months for r in g)]
    nps_data = {
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "query": {"name": name, "business_no6": prefix},
    }
    set_parts(nps_data, parts)
    return {"status": "matched", "nps_data": nps_data}


def _fetch_workplace(rows: list[dict], call, months: list[str]) -> dict:
    """사업장 한 곳의 월별 행에서 months에 든 달의 상세·기간별 현황을 받는다."""
    by_month: dict[str, dict] = {}
    for row in rows:
        by_month.setdefault(str(row["dataCrtYm"]), row)
    detail, period = {}, {}
    for ym in sorted(set(by_month) & set(months), reverse=True):
        seq = by_month[ym]["seq"]
        detail[ym] = (_items(call("getDetailInfoSearchV2", seq=seq)) or [{}])[0]
        period[ym] = (_items(call("getPdAcctoSttusInfoSearchV2", seq=seq, dataCrtYm=ym)) or [{}])[0]
    return {"workplace_rows": [by_month[ym] for ym in sorted(detail, reverse=True)], "detail": detail, "period": period}


def lookup_names(names: list[str | None], business_no: str | None = None, call=_call, branches=()) -> dict:
    """이름을 차례로 조회해 처음으로 사업장 한 곳으로 확정되는 결과를 돌려준다(앞에서부터 대표 이름, 별칭 순).
    확정이 없으면 여럿이 한 번이라도 있었으면 "ambiguous", 아니면 "none". 같은 이름은 한 번만 조회한다."""
    status, seen = "none", set()
    for name in names:
        key = normalize_name(name)
        if not key or key in seen:
            continue
        seen.add(key)
        got = lookup(name, business_no, call, branches)
        if got["status"] == "matched":
            return got
        if got["status"] == "ambiguous":
            status = "ambiguous"
    return {"status": status, "nps_data": None}


def workplace_parts(nps_data: dict) -> list[dict]:
    """nps_data의 사업장별 데이터. 사업장이 여럿이면 "workplaces", 한 곳이면 최상위가 그 데이터."""
    return nps_data.get("workplaces") or [nps_data]


def set_parts(nps_data: dict, parts: list[dict]) -> None:
    """사업장별 데이터를 nps_data에 넣는다(한 곳이면 최상위, 여럿이면 "workplaces").
    첫 번째가 대표 이름으로 쓰이므로 회사명과 같은 사업장, 그다음 최근 달이 있고 인원이 많은 순으로 둔다."""
    want = normalize_name((nps_data.get("query") or {}).get("name"))

    def order(part):
        latest = max(part["detail"], default="")
        return (normalize_name(part["workplace_rows"][0]["wkplNm"]) != want, -int(latest or 0),
                -int((part["detail"].get(latest) or {}).get("jnngpCnt") or 0))

    parts = sorted(({k: p[k] for k in _PART_KEYS} for p in parts), key=order)
    for key in (*_PART_KEYS, "workplaces"):
        nps_data.pop(key, None)
    if len(parts) == 1:
        nps_data.update(parts[0])
    else:
        nps_data["workplaces"] = parts


def workplace_names(nps_data: dict) -> list[str]:
    """nps_data에 담긴 사업장들의 국민연금 등록 이름(각각 가장 최근 달 기준)."""
    return [p["workplace_rows"][0]["wkplNm"] for p in workplace_parts(nps_data) if p.get("workplace_rows")]


def monthly(nps_data: dict) -> list[dict]:
    """nps_data에서 월별 값(최신 먼저)을 뽑는다: [{ym, members, acquired, lost}]. 응답에 값이 없는 칸은 None.
    사업장이 여럿이면 그 달에 값이 있는 사업장을 합산한다(사업장은 새로 생기고 없어진다)."""
    def num(item, field):
        value = (item or {}).get(field)
        return int(value) if value not in (None, "") else None

    def total(values):
        return None if any(v is None for v in values) else sum(values)

    parts = workplace_parts(nps_data)
    months = sorted(set().union(*(p["detail"] for p in parts)), reverse=True)
    return [
        {"ym": ym,
         "members": total([num(p["detail"][ym], "jnngpCnt") for p in parts if ym in p["detail"]]),
         "acquired": total([num(p["period"].get(ym), "nwAcqzrCnt") for p in parts if ym in p["detail"]]),
         "lost": total([num(p["period"].get(ym), "lssJnngpCnt") for p in parts if ym in p["detail"]])}
        for ym in months
    ]


def employee_count_text(nps_data: dict) -> str | None:
    """가장 최근 달의 가입자 수를 "54명 (국민연금 기준 2026-10)" 형태로. 가입자 수가 없으면 None."""
    for month in monthly(nps_data):
        if month["members"] is not None:
            return f"{month['members']}명 (국민연금 기준 {month['ym'][:4]}-{month['ym'][4:]})"
    return None
