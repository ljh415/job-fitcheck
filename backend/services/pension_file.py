"""공고 파일(.md)에 국민연금 값과 회사 주소를 치환해 넣는다.

공고가 연결된 company_info 행(최신 원문 버전 기준)의 값으로 파일의 곳만 바꾼다. 회사 주소는 머리말 `company_address`와 본문 "2. 회사 규모" 절 맨 윗줄의
`회사 주소` 행(services/company_address.py)이다. 국민연금 값은 세 곳이다:
머리말 `employee_count`(국민연금 문구), 머리말 `pension`(월별 값·기준월·마커), 적합도 리포트 앞 본문의 임직원 수
(`| 임직원 수 | … |` 표 줄, `- **임직원 수**: …` 목록 줄의 숫자. 라벨의 굵은 글씨는 있어도 된다).
나머지 머리말·본문(분석 문장·평가 포함)은 건드리지 않고, `updated_at`도 바꾸지 않는다(자동 치환이라 목록 정렬이
뒤섞이면 안 된다). 적합도 리포트는 평가 때 본 숫자와 판정이 한 묶음이라 바꾸지 않는다. 바뀐 게 없으면 파일을 다시 쓰지 않는다.
"""
import logging
import re

import storage
from services import app_db, company_address, nps

logger = logging.getLogger(__name__)

_EMPLOYEE_ROW = re.compile(r"^(\|\s*(?:\*\*)?임직원 수(?:\*\*)?\s*\|)[^|\n]*\|", re.MULTILINE)
# 목록 줄은 숫자(범위 포함)만 바꾸고 뒤에 붙은 설명은 둔다. 국민연금 기준 괄호는 새 문구에 있으므로 같이 바꾼다.
# 적합도 리포트 안에도 "## " 소제목이 있어, 리포트는 이 제목부터 본문 끝까지로 본다.
_FIT_REPORT = re.compile(r"^## [^\n]*적합도 리포트", re.MULTILINE)
_EMPLOYEE_ITEM = re.compile(r"^([-*]\s*\*\*임직원 수\*\*\s*:\s*)\d[\d,]*명?(?:\s*[~\-]\s*\d[\d,]*)?\s*명(?:\s*\(국민연금[^)]*\))?",
                            re.MULTILINE)


def _pension_field(nps_data: dict) -> dict | None:
    """머리말 `pension` 값. 월별 값이 없으면 None. None인 칸은 넣지 않는다(YAML을 단순하게 유지).
    DB에는 달이 누적되지만 파일(화면)에는 최근 12개월만 넣는다."""
    months = []
    for m in nps.monthly(nps_data)[:nps._MONTHS]:
        months.append({"ym": m["ym"], **{k: m[k] for k in ("members", "acquired", "lost") if m[k] is not None}})
    if not months:
        return None
    field = {"source": "국민연금", "base_month": months[0]["ym"], "months": months}
    # 어느 법인의 값인지 화면에서 알 수 있게 국민연금 등록 이름을 같이 넣는다(여럿이면 기준월에 합산한 곳 수)
    names = nps.workplace_names(nps_data)
    if names:
        field["workplace"] = names[0]
        field["workplace_count"] = sum(months[0]["ym"] in p["detail"] for p in nps.workplace_parts(nps_data))
    if nps_data.get(nps.MONTHS_STATUS):
        field[nps.MONTHS_STATUS] = nps_data[nps.MONTHS_STATUS]
    return field


def apply(slug: str) -> str:
    """공고(slug) 파일에 국민연금 값과 회사 주소를 치환한다. 돌려주는 값: "updated"(파일을 바꿈) | "unchanged"(이미 같아서 쓰지 않음) |
    "no_pension"(연결된 회사 행이 없거나 국민연금 값·주소가 없음) | "no_file"(공고 파일이 없음)."""
    record = storage.read_company(slug)
    if record is None:
        return "no_file"
    link = app_db.latest_raw_version(slug)
    row = app_db.get_company_row(link["company_info_id"]) if link and link["company_info_id"] is not None else None
    if row is None:
        return "no_pension"
    nps_data, address = row["nps_data"], row["company_address"]
    text = nps.employee_count_text(nps_data) if nps_data else None
    pension = _pension_field(nps_data) if nps_data else None
    if text is None and pension is None and not address:
        return "no_pension"

    update = {}
    if text is not None or pension is not None:
        update.update(employee_count=text or record.frontmatter.employee_count, pension=pension)
    if address:
        update["company_address"] = address
    fm = record.frontmatter.model_copy(update=update)
    report = _FIT_REPORT.search(record.body)
    cut = report.start() if report else len(record.body)
    info = record.body[:cut]
    if text:
        info = _EMPLOYEE_ITEM.sub(lambda m: m.group(1) + text, _EMPLOYEE_ROW.sub(lambda m: f"{m.group(1)} {text} |", info))
    if address:
        info = company_address.apply_to_body(info, address)
    body = info + record.body[cut:]
    if fm == record.frontmatter and body == record.body:
        return "unchanged"
    storage.write_company(slug, fm, body, touch_updated_at=False)
    return "updated"


def apply_company(company_info_id: int) -> int:
    """그 회사 행에 연결된 모든 공고(공고마다 최신 원문 버전 기준)의 파일을 치환하고, 바뀐 파일 수를 돌려준다.
    한 공고가 실패해도 나머지는 계속한다."""
    changed = 0
    for slug in app_db.list_slugs_for_company(company_info_id):
        try:
            changed += apply(slug) == "updated"
        except Exception:
            logger.warning("공고 파일 국민연금 치환 실패 (slug=%s)", slug, exc_info=True)
    return changed
