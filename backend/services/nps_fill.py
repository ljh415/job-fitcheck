"""등록·재분석 때 국민연금 값 채우기.

1) 국민연금 값이 없는 회사는 `data/nps/`의 최신 월간 CSV에서 당월 한 달분을 바로 넣는다.
2) 12개월이 안 되는 회사는 응답을 기다리지 않고 백그라운드에서 그 회사만 API로 받는다(실패 시 재시도).
   받는 중에 서버가 내려가면 표시를 남길 수 없으므로, 표시가 아니라 저장된 개월 수로 판단한다.
nps_data의 `months_status`가 상태 표시다:
- "failed"(12개월 못 받음): API 조회가 모두 실패해(또는 사업장을 확정 못 해) 갖고 있던 값만 남은 상태. 조회가 진행 중일
  때는 붙지 않는다.
- "no_key"(인증키 없음): 인증키가 없어 12개월을 못 받은 상태.
- "api_limited"(API 제공분만): API 조회는 성공했지만 12개월이 안 되는 상태. 다시 조회하지 않는다.
- 없음: 12개월이 있거나, 아직 API로 받아 보지 않은 상태.
"""
import asyncio
import logging
import time

from config import settings
from services import app_db, nps, nps_csv, pension_file
from services.nps_download import latest_csv

logger = logging.getLogger(__name__)

MONTHS_STATUS, FAILED, API_LIMITED = nps.MONTHS_STATUS, nps.MONTHS_FAILED, nps.MONTHS_API_LIMITED
NO_KEY = nps.MONTHS_NO_KEY
_ATTEMPTS = 5
_RETRY_WAIT_SECONDS = 10

_in_flight: set[int] = set()    # 같은 회사의 채우기가 겹쳐 돌지 않도록(등록 직후 재분석 등)
_tasks: set[asyncio.Task] = set()  # 진행 중 태스크 참조 보관(없으면 GC로 중간에 사라질 수 있다)


def _names(row: dict) -> list[str]:
    return [n for n in [row["company_name"]] + (row["display_name"] or "").split(app_db.ALIAS_SEP) if n]


def fill_current_month(row: dict, csv_result: dict | None = None) -> bool:
    """CSV 당월 값을 값이 없는 회사 행에 넣는다. 넣었으면 True. CSV가 없거나 사업장을 못 찾으면 False.
    csv_result({"nps_data": 값 또는 None})는 평가 전에 이미 CSV를 읽은 결과이고, 있으면 다시 읽지 않는다."""
    if csv_result is not None:
        data = csv_result["nps_data"]
    else:
        path = latest_csv()
        if path is None:
            return False
        try:
            data = nps_csv.build_from_csv(path, _names(row), row["business_no"])
        except (OSError, ValueError) as e:
            logger.warning("국민연금 CSV 읽기 실패 (%s): %s", path.name, e)
            return False
    if data is None:
        return False
    app_db.set_nps_data(row["id"], data, nps.employee_count_text(data), nps.workplace_names(data)[0])
    return True


def _mark_failed(row: dict, status: str = FAILED) -> None:
    """저장된 국민연금 값(당월 값 등)에 "12개월 못 받음" 표시를 붙인다. 저장된 값이 없으면 붙일 곳이 없다."""
    # 받는 동안 월간 갱신이 달을 더했을 수 있어, 들고 있던 row 값이 아니라 지금 저장된 값에 표시한다
    current = app_db.get_company_row(row["id"])
    data = current and current["nps_data"]
    if data is not None and data.get(MONTHS_STATUS) != status:
        data[MONTHS_STATUS] = status
        app_db.set_nps_data(row["id"], data, None)


def _keep_stored_months(data: dict, stored: dict | None) -> None:
    """stored에만 있는 달을 data에 옮긴다(같은 달은 data 값). API는 CSV보다 늦고 최근 1년만 줘서, 덮어쓰면 CSV로 쌓아 둔
    달이 사라지고 다시 구할 수 없다. 이름이 같은 사업장끼리 합치고, stored에만 있는 사업장은 그대로 남긴다."""
    if not stored:
        return
    def key(part):
        return nps.part_key(part["workplace_rows"][0]["wkplNm"], part["workplace_rows"][0]["bzowrRgstNo"])

    old = {key(p): p for p in nps.workplace_parts(stored)}
    new = [dict(p) for p in nps.workplace_parts(data)]
    single = len(new) == 1 and len(old) == 1  # 사업장 한 곳끼리는 이름이 바뀌었어도 같은 곳이다
    for part in new:
        before = old.pop(key(part), None)
        if before is None and single:
            before = old.popitem()[1]
        if before is None:
            continue
        rows = {str(r["dataCrtYm"]): r for r in before["workplace_rows"] + part["workplace_rows"]}
        part["workplace_rows"] = [rows[ym] for ym in sorted(rows, reverse=True)]
        part["detail"] = {**before["detail"], **part["detail"]}
        part["period"] = {**before["period"], **part["period"]}
    nps.set_parts(data, new + list(old.values()))


def fill_months(row: dict, lookup=nps.lookup_names, wait=time.sleep) -> str:
    """그 회사의 12개월치를 API로 받아 저장된 값과 합친다(최대 _ATTEMPTS번, 호출 실패 때만 재시도). 돌려주는 값:
    "ok"(12개월) | "api_limited"(조회는 됐으나 12개월 미만) | "failed"(조회 실패 또는 확정 못 함, 기존 값에 "12개월 못 받음" 표시) |
    "no_key"(인증키 없음, 재시도 없이 표시).
    API가 CSV 당월보다 한 달 이상 늦을 수 있어 받은 뒤 CSV 당월을 덧붙인다."""
    own = (row["business_no"] or "")[:6]
    branches = [(p["workplace_rows"][0]["wkplNm"], str(p["workplace_rows"][0]["bzowrRgstNo"])[:6])
                for p in (nps.workplace_parts(row["nps_data"]) if row["nps_data"] else [])]
    branches = [(name, prefix) for name, prefix in branches if prefix != own and prefix[3:5] == "85"]
    got = None
    for attempt in range(_ATTEMPTS):
        try:
            got = lookup(_names(row), row["business_no"], **({"branches": branches} if branches else {}))
            break
        except nps.NpsKeyMissing as e:
            logger.warning("국민연금 12개월 조회 건너뜀 (company_info=%s): %s", row["id"], e)
            _mark_failed(row, NO_KEY)
            return NO_KEY
        except nps.NpsError as e:
            logger.warning("국민연금 12개월 조회 실패 %d/%d (company_info=%s): %s", attempt + 1, _ATTEMPTS, row["id"], e)
            if attempt + 1 < _ATTEMPTS:
                wait(_RETRY_WAIT_SECONDS)
    if got is None or got["status"] != "matched":
        _mark_failed(row)
        return FAILED
    data = got["nps_data"]
    path = latest_csv()
    if path is not None:
        try:
            month, index = nps_csv.load_index(path, {p["workplace_rows"][0]["bzowrRgstNo"][:6] for p in nps.workplace_parts(data)})
            nps_csv.append_month(data, month, index)
        except (OSError, ValueError) as e:
            logger.warning("국민연금 CSV 읽기 실패 (%s): %s", path.name, e)
    stored = app_db.get_company_row(row["id"])  # 조회에 시간이 걸려, 합칠 값은 저장 직전에 다시 읽는다
    _keep_stored_months(data, stored and stored["nps_data"])
    status = "ok" if len(nps.monthly(data)) >= nps._MONTHS else API_LIMITED
    if status == API_LIMITED:
        data[MONTHS_STATUS] = API_LIMITED
    app_db.set_nps_data(row["id"], data, nps.employee_count_text(data), nps.workplace_names(data)[0])
    return status


async def _fill_months_task(row: dict) -> None:
    try:
        await asyncio.to_thread(fill_months, row)
        await asyncio.to_thread(pension_file.apply_company, row["id"])  # 12개월이 나중에 도착하므로 공고 파일도 이때 다시 치환한다
    except Exception:
        logger.exception("국민연금 12개월 채우기 실패 (company_info=%s)", row["id"])
    finally:
        _in_flight.discard(row["id"])


def _needs_months(nps_data: dict | None) -> bool:
    if not nps_data:
        return True
    status = nps_data.get(MONTHS_STATUS)
    return status in (FAILED, NO_KEY) or (status != API_LIMITED and len(nps.monthly(nps_data)) < nps._MONTHS)


async def on_registered(company_info_id: int, csv_result: dict | None = None) -> None:
    """등록·재분석이 company_info 행을 정한 뒤 부른다. 값이 없으면 CSV 당월을 채우고, 12개월이 안 되면 12개월 채우기를
    백그라운드로 띄운다. 어떤 실패도 등록을 막지 않는다."""
    try:
        row = await asyncio.to_thread(app_db.get_company_row, company_info_id)
        if row is None:
            return
        if not row["nps_data"] and await asyncio.to_thread(fill_current_month, row, csv_result):
            row = await asyncio.to_thread(app_db.get_company_row, company_info_id)
        if _needs_months(row["nps_data"]) and row["id"] not in _in_flight:
            _in_flight.add(row["id"])
            task = asyncio.create_task(_fill_months_task(row))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
    except Exception:
        logger.exception("국민연금 채우기 시작 실패 (company_info=%s)", company_info_id)
