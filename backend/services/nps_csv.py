"""월간 국민연금 가입 사업장 CSV(공공데이터포털 15083277) 읽기와 월별 갱신.

CSV 파일 하나는 한 달분(`자료생성년월`)이고 cp949, 사업자등록번호는 앞 6자리다. 새 달 파일이 오면 이전 파일은
받을 수 없으므로, 갱신은 "이미 국민연금 값(nps_data)이 있는 행에 새 달 한 달분을 덧붙이는" 것만 한다.
덧붙인 값은 API 응답과 같은 키(jnngpCnt·nwAcqzrCnt·lssJnngpCnt)로 넣어 nps.monthly()가 그대로 읽는다.
"""
import csv
import json
import logging
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from config import settings
from services import app_db, nps, pension_file

logger = logging.getLogger(__name__)

LOG_FILE = "nps_update_log.jsonl"
# CSV 헤더는 "사업장가입상태코드 1 등록 2 탈퇴"처럼 설명이 붙어 있어 앞부분으로 찾는다.
_HEADERS = {"month": "자료생성년월", "name": "사업장명", "number": "사업자등록번호",
            "status": "사업장가입상태코드", "members": "가입자수", "acquired": "신규취득자수", "lost": "상실가입자수"}


def _columns(header: list[str]) -> dict[str, int]:
    found = {}
    for key, prefix in _HEADERS.items():
        idx = next((i for i, h in enumerate(header) if h.startswith(prefix)), None)
        if idx is None:
            raise ValueError(f"CSV에 '{prefix}' 컬럼이 없다")
        found[key] = idx
    return found


def _int(value: str) -> int:
    return int(value) if value.strip() else 0


def load_index(csv_path, prefixes: set[str], names: frozenset[str] = frozenset()) -> tuple[str, dict[str, list[dict]]]:
    """CSV에서 번호 앞 6자리가 prefixes에 있거나 정규화한 사업장명이 names에 있는 등록 사업장 행만 모아 (기준월 YYYYMM, {앞 6자리: [행]})로 돌려준다.
    행은 API 사업장 행과 같은 이름(wkplNm·bzowrRgstNo)에 members·acquired·lost를 더한 dict다. 탈퇴 사업장은 뺀다.
    파일에 두 달 이상이 섞여 있거나 필요한 컬럼이 없으면 ValueError."""
    month, index = "", {}
    with open(csv_path, encoding="cp949", errors="replace", newline="") as f:
        reader = csv.reader(f)
        cols = _columns(next(reader))
        for row in reader:
            ym = row[cols["month"]].replace("-", "")
            if month and ym != month:
                raise ValueError(f"CSV에 여러 달이 섞여 있다: {month}, {ym}")
            month = ym
            prefix = row[cols["number"]]
            if row[cols["status"]] != "1" or not (prefix in prefixes or (names and nps.normalize_name(row[cols["name"]]) in names)):
                continue
            index.setdefault(prefix, []).append({
                "wkplNm": row[cols["name"]], "bzowrRgstNo": prefix + "****", "dataCrtYm": ym,
                "members": _int(row[cols["members"]]), "acquired": _int(row[cols["acquired"]]),
                "lost": _int(row[cols["lost"]]),
            })
    if not month:
        raise ValueError("CSV에 데이터 행이 없다")
    return month, index


def _match(rows: list[dict], name: str, renamable: bool) -> dict | None:
    """같은 번호의 CSV 행 중 저장된 사업장 한 곳을 찾는다. 이름(정규화)이 같은 사업장이 있으면 그것, 없으면
    renamable일 때 번호에 사업장이 하나뿐이면 그것(이름이 바뀐 경우). 같은 이름이 여러 행이거나 후보가 여럿이면 None.
    renamable은 회사의 사업장이 하나일 때만 켠다 — 사업장이 여럿(합산 번호)이면 한 곳의 행이 없을 때 다른 사업장
    행이 대신 잡혀 합계가 틀어진다."""
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(nps.normalize_name(row["wkplNm"]), []).append(row)
    group = groups.get(nps.normalize_name(name)) or (next(iter(groups.values())) if renamable and len(groups) == 1 else None)
    return group[0] if group and len(group) == 1 else None


def build_from_csv(csv_path, names: list[str | None], business_no: str) -> dict | None:
    """새 회사의 당월 한 달분 nps_data(사업장 한 곳)를 CSV에서 만든다. 번호 앞 6자리가 같고 이름(정규화)이 names 중
    하나와 같은 등록 사업장이 정확히 한 곳일 때만 만들고, 아니면 None. 이름이 바뀐 사업장을 번호만으로 잡지는 않는다."""
    prefix = re.sub(r"\D", "", business_no or "")[:6]
    if len(prefix) < 6:
        return None
    ym, index = load_index(csv_path, {prefix})
    rows = index.get(prefix, [])
    for name in names:
        row = _match(rows, name, renamable=False) if nps.normalize_name(name) else None
        if row:
            return _one_month(row, ym, name)
    return None


def _one_month(row: dict, ym: str, name: str) -> dict:
    """CSV 한 행을 당월 한 달분 nps_data(API 조회 결과와 같은 모양)로 만든다."""
    workplace = {"wkplNm": row["wkplNm"], "bzowrRgstNo": row["bzowrRgstNo"]}
    return {
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "query": {"name": name, "business_no6": row["bzowrRgstNo"][:6]},
        "workplace_rows": [{**workplace, "dataCrtYm": ym, "source": "csv"}],
        "detail": {ym: {**workplace, "jnngpCnt": row["members"], "source": "csv"}},
        "period": {ym: {"nwAcqzrCnt": row["acquired"], "lssJnngpCnt": row["lost"], "source": "csv"}},
    }


def lookup_by_names(csv_path, names: list[str | None]) -> dict:
    """사업자번호 없이 이름만으로 당월 사업장을 찾는다. 돌려주는 모양은 nps.lookup_names와 같다.
    번호가 없어서, 이름(정규화)이 같은 등록 사업장이 전국에 정확히 한 곳일 때만 matched다. 이름은 앞에서부터 본다."""
    keys = {nps.normalize_name(n): n for n in reversed(names) if nps.normalize_name(n)}
    status = "none"
    if keys:
        ym, index = load_index(csv_path, set(), frozenset(keys))
        rows = [r for group in index.values() for r in group]
        for key in dict.fromkeys(nps.normalize_name(n) for n in names):
            found = [r for r in rows if nps.normalize_name(r["wkplNm"]) == key]
            if len(found) == 1:
                return {"status": "matched", "nps_data": _one_month(found[0], ym, keys[key])}
            if found:
                status = "ambiguous"
    return {"status": status, "nps_data": None}


def append_month(nps_data: dict, ym: str, index: dict[str, list[dict]]) -> str:
    """nps_data(사업장 한 곳, 또는 합산 번호의 여러 곳)에 ym 달 값을 덧붙인다. 돌려주는 상태:
    "updated"(덧붙임) | "unchanged"(이미 그 달 이후 값이 있어 건드리지 않음) | "not_found"(CSV에서 사업장을 못 찾음).
    합산 번호는 사업장 중 하나라도 못 찾으면 합계가 틀어지므로 아무것도 바꾸지 않는다.
    옛 달은 지우지 않고 누적한다(API는 1년치만 주고 CSV는 한 달분이다)."""
    picked = []
    parts = nps.workplace_parts(nps_data)
    for part in parts:
        if ym <= max(part["detail"]):
            picked.append((part, None))
            continue
        workplace = part["workplace_rows"][0]
        row = _match(index.get(str(workplace["bzowrRgstNo"])[:6], []), workplace["wkplNm"], renamable=len(parts) == 1)
        if row is None:
            return "not_found"
        picked.append((part, row))
    if all(row is None for _, row in picked):
        return "unchanged"
    for part, row in picked:
        if row is None:
            continue
        part["detail"][ym] = {"wkplNm": row["wkplNm"], "bzowrRgstNo": row["bzowrRgstNo"], "jnngpCnt": row["members"], "source": "csv"}
        part["period"][ym] = {"nwAcqzrCnt": row["acquired"], "lssJnngpCnt": row["lost"], "source": "csv"}
        part["workplace_rows"].insert(0, {"wkplNm": row["wkplNm"], "bzowrRgstNo": row["bzowrRgstNo"], "dataCrtYm": ym, "source": "csv"})
    return "updated"


def write_log(entry: dict) -> None:
    """갱신 실행 한 번을 nps_update_log.jsonl에 한 줄로 남긴다(services/nps_schedule.py가 읽어 다시 할지 판단한다)."""
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "kind": "monthly_update", **entry}
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with open(settings.data_dir / LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.warning("국민연금 갱신 기록 실패: %s", e)


def update_all(csv_path) -> dict:
    """CSV 한 달분을 nps_data가 있는 모든 company_info 행에 덧붙이고(임직원 수 문구도 최신월로) 결과를 돌려준다:
    {month, total, updated, unchanged, not_found}. 실행 결과는 기록 파일에 한 줄 남고, CSV를 못 읽으면
    실패로 기록한 뒤 예외를 그대로 올린다(재시도는 호출하는 쪽)."""
    csv_path = Path(csv_path)
    rows = app_db.list_nps_data()
    try:
        month, index = load_index(csv_path, {str(p["workplace_rows"][0]["bzowrRgstNo"])[:6] for _, d in rows for p in nps.workplace_parts(d)})
    except Exception as e:
        write_log({"result": "failed", "reason": "CSV 파일 없음" if isinstance(e, FileNotFoundError) else "CSV 읽기 실패", "file": csv_path.name})
        raise
    counts, updated_ids = Counter(), []
    for company_info_id, data in rows:
        status = append_month(data, month, index)
        counts[status] += 1
        if status == "updated":
            app_db.set_nps_data(company_info_id, data, nps.employee_count_text(data))
            updated_ids.append(company_info_id)
    files = sum(pension_file.apply_company(i) for i in updated_ids)  # 값이 바뀐 회사의 연결된 공고 파일도 치환한다
    summary = {"month": month, "total": len(rows), "updated": counts["updated"], "unchanged": counts["unchanged"], "not_found": counts["not_found"], "files_updated": files}
    write_log({"result": "ok", "file": csv_path.name, **summary})
    return summary
