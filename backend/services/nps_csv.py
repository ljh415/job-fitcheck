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
    """CSV에서 번호 앞 6자리가 prefixes에 있거나 정규화한 사업장명이 names 중 하나로 시작하는 등록 사업장 행만 모아 (기준월 YYYYMM, {앞 6자리: [행]})로 돌려준다.
    행은 API 사업장 행과 같은 이름(wkplNm·bzowrRgstNo)에 members·acquired·lost를 더한 dict다. 탈퇴 사업장은 뺀다.
    파일에 두 달 이상이 섞여 있거나 필요한 컬럼이 없으면 ValueError."""
    month, index = "", {}
    starts = tuple(n for n in names if n)
    with open(csv_path, encoding="cp949", errors="replace", newline="") as f:
        reader = csv.reader(f)
        cols = _columns(next(reader))
        for row in reader:
            ym = row[cols["month"]].replace("-", "")
            if month and ym != month:
                raise ValueError(f"CSV에 여러 달이 섞여 있다: {month}, {ym}")
            month = ym
            prefix = row[cols["number"]]
            if row[cols["status"]] != "1" or not (prefix in prefixes or (starts and nps.normalize_name(row[cols["name"]]).startswith(starts))):
                continue
            index.setdefault(prefix, []).append({
                "wkplNm": row[cols["name"]], "bzowrRgstNo": prefix + "****", "dataCrtYm": ym,
                "members": _int(row[cols["members"]]), "acquired": _int(row[cols["acquired"]]),
                "lost": _int(row[cols["lost"]]),
            })
    if not month:
        raise ValueError("CSV에 데이터 행이 없다")
    return month, index


def _by_name(rows: list[dict]) -> dict[str, dict]:
    """{(정규화한 사업장명, 번호): 행}. 같은 번호에 같은 이름으로 두 번 등록된 사업장은 인원·취득·상실을 더해 한 곳으로 본다."""
    merged: dict[str, dict] = {}
    for row in rows:
        key = nps.part_key(row["wkplNm"], row["bzowrRgstNo"])
        before = merged.get(key)
        merged[key] = {**before, **{f: before[f] + row[f] for f in ("members", "acquired", "lost")}} if before else row
    return merged


def _company_workplaces(rows: dict[str, dict], name: str | None) -> dict[str, dict]:
    """이 회사의 사업장(본사와 "…창원사업장" 같은 곳)."""
    return {k: r for k, r in rows.items() if nps.is_workplace_of(r["wkplNm"], name)}


def _branches(index: dict[str, list[dict]], prefix: str, name: str | None) -> dict:
    """번호 앞 6자리가 prefix가 아닌 지점들."""
    return _by_name([r for other, rows in index.items() if other != prefix for r in rows
                     if nps.is_branch_of(r["wkplNm"], other, name)])


def build_from_csv(csv_path, names: list[str | None], business_no: str) -> dict | None:
    """새 회사의 당월 한 달분 nps_data를 CSV에서 만든다. 번호 앞 6자리가 같고 names 중 하나의 사업장
    (nps.is_workplace_of)인 등록 사업장을 모두 담는다(앞의 이름부터 본다). 없으면 None. 이름이 바뀐 사업장을 번호만으로 잡지는 않는다."""
    prefix = re.sub(r"\D", "", business_no or "")[:6]
    if len(prefix) < 6:
        return None
    ym, index = load_index(csv_path, {prefix}, frozenset(nps.normalize_name(n) for n in names) - {""})
    rows = _by_name(index.get(prefix, []))
    for name in names:
        found = _company_workplaces(rows, name)
        if found:
            return _one_month([*found.values(), *_branches(index, prefix, name).values()], ym, name)
    return None


def _one_month(rows: list[dict], ym: str, name: str) -> dict:
    """CSV 사업장 행들을 당월 한 달분 nps_data(API 조회 결과와 같은 모양)로 만든다."""
    parts = []
    for row in rows:
        workplace = {"wkplNm": row["wkplNm"], "bzowrRgstNo": row["bzowrRgstNo"]}
        parts.append({
            "workplace_rows": [{**workplace, "dataCrtYm": ym, "source": "csv"}],
            "detail": {ym: {**workplace, "jnngpCnt": row["members"], "source": "csv"}},
            "period": {ym: {"nwAcqzrCnt": row["acquired"], "lssJnngpCnt": row["lost"], "source": "csv"}},
        })
    data = {"fetched_at": datetime.now().isoformat(timespec="seconds"),
            "query": {"name": name, "business_no6": rows[0]["bzowrRgstNo"][:6]}}
    nps.set_parts(data, parts)
    return data


def lookup_by_names(csv_path, names: list[str | None]) -> dict:
    """사업자번호 없이 이름만으로 당월 사업장을 찾는다. 돌려주는 모양은 nps.lookup_names와 같다.
    번호가 없어서, 이름(정규화)이 같은 등록 사업장이 전국에 정확히 한 곳일 때만 matched다. 이름은 앞에서부터 본다.
    지점 번호(85)의 같은 이름은 본점이 있으면 후보로 세지 않는다. 확정되면 그 번호 앞 6자리의 다른 사업장과 지점도 담는다."""
    keys = {nps.normalize_name(n): n for n in reversed(names) if nps.normalize_name(n)}
    status = "none"
    if keys:
        ym, index = load_index(csv_path, set(), frozenset(keys))
        rows = [r for group in index.values() for r in group]
        for key in dict.fromkeys(nps.normalize_name(n) for n in names):
            found = [r for r in rows if nps.normalize_name(r["wkplNm"]) == key]
            found = [r for r in found if r["bzowrRgstNo"][3:5] != "85"] or found
            if len(found) == 1:
                prefix = found[0]["bzowrRgstNo"][:6]
                same_number = _company_workplaces(_by_name(index[prefix]), keys[key])
                workplaces = [*same_number.values(), *_branches(index, prefix, keys[key]).values()]
                return {"status": "matched", "nps_data": _one_month(workplaces, ym, keys[key])}
            if found:
                status = "ambiguous"
    return {"status": status, "nps_data": None}


def append_month(nps_data: dict, ym: str, index: dict[str, list[dict]]) -> str:
    """nps_data에 ym 달 값을 덧붙인다. 돌려주는 상태:
    "updated"(덧붙임) | "unchanged"(이미 그 달 이후 값이 있어 건드리지 않음) | "not_found"(CSV에 회사의 사업장이 하나도 없음).
    그 달에 등록돼 있는 사업장을 다시 모은다: 새로 생긴 곳은 추가하고, 없어진 곳은 그 달 값 없이 옛 달만 남는다.
    옛 달은 지우지 않고 누적한다(API는 1년치만 주고 CSV는 한 달분이다)."""
    parts = [dict(p) for p in nps.workplace_parts(nps_data)]
    if ym <= max((m for p in parts for m in p["detail"]), default=""):
        return "unchanged"
    old = {nps.part_key(p["workplace_rows"][0]["wkplNm"], p["workplace_rows"][0]["bzowrRgstNo"]): p for p in parts}
    query = nps_data.get("query") or {}
    own = query.get("business_no6") or next(iter(old))[1]
    prefixes = {own} | {prefix for _, prefix in old}
    rows = _by_name([r for prefix in prefixes for r in index.get(prefix, [])])
    main = _by_name(index.get(own, []))
    found = {**_company_workplaces(main, query.get("name")), **_branches(index, own, query.get("name")),
             **{k: rows[k] for k in old if k in rows}}
    if not found:
        if len(parts) != 1 or len(rows) != 1:
            return "not_found"
        found, old = rows, {next(iter(rows)): parts[0]}  # 사업장 한 곳이 이름을 바꾼 경우
    for key, row in found.items():
        part = old.get(key)
        if part is None:
            part = {"workplace_rows": [], "detail": {}, "period": {}}
            parts.append(part)
        workplace = {"wkplNm": row["wkplNm"], "bzowrRgstNo": row["bzowrRgstNo"]}
        part["detail"][ym] = {**workplace, "jnngpCnt": row["members"], "source": "csv"}
        part["period"][ym] = {"nwAcqzrCnt": row["acquired"], "lssJnngpCnt": row["lost"], "source": "csv"}
        part["workplace_rows"].insert(0, {**workplace, "dataCrtYm": ym, "source": "csv"})
    nps.set_parts(nps_data, parts)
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
        month, index = load_index(
            csv_path, {str(p["workplace_rows"][0]["bzowrRgstNo"])[:6] for _, d in rows for p in nps.workplace_parts(d)},
            frozenset(nps.normalize_name((d.get("query") or {}).get("name")) for _, d in rows) - {""})  # 새로 생긴 지점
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
