"""새 회사 등록 때 국민연금 값 채우기.

1) 새 회사(등록 직전에 company_info에 그 사업자번호 행이 없던 회사)는 `data/nps/`의 최신 월간 CSV에서 당월 한 달분을
   바로 넣는다. 2) 12개월치는 응답을 기다리지 않고 백그라운드에서 그 회사만 API로 받는다(실패 시 재시도).
nps_data의 `months_status`가 상태 표시다:
- "failed"(12개월 못 받음): API 조회가 모두 실패해(또는 사업장을 확정 못 해) 당월 값만 남은 상태. 조회가 진행 중일 때는
  붙지 않는다. 재분석 때 이 표시가 있는 회사만 다시 채운다.
- "api_limited"(API 제공분만): API 조회는 성공했지만 12개월 미만만 받은 상태. 다시 조회하지 않는다.
- 없음: API로 12개월을 받은 상태.
"""
import asyncio
import logging
import time

from config import settings
from services import app_db, nps, nps_csv, pension_file

logger = logging.getLogger(__name__)

MONTHS_STATUS, FAILED, API_LIMITED = nps.MONTHS_STATUS, nps.MONTHS_FAILED, nps.MONTHS_API_LIMITED
_ATTEMPTS = 5
_RETRY_WAIT_SECONDS = 10

_in_flight: set[int] = set()    # 같은 회사의 채우기가 겹쳐 돌지 않도록(등록 직후 재분석 등)
_tasks: set[asyncio.Task] = set()  # 진행 중 태스크 참조 보관(없으면 GC로 중간에 사라질 수 있다)


def latest_csv():
    """data/nps/에서 파일명 순으로 가장 최신인 월간 CSV. 없으면 None."""
    files = sorted((settings.data_dir / "nps").glob("*.csv"))
    return files[-1] if files else None


def _names(row: dict) -> list[str]:
    return [n for n in [row["company_name"]] + (row["display_name"] or "").split(app_db.ALIAS_SEP) if n]


def fill_current_month(row: dict) -> bool:
    """CSV 당월 값을 새 회사 행에 넣는다. 넣었으면 True. CSV가 없거나 사업장을 못 찾으면 False."""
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


def _mark_failed(row: dict) -> None:
    """저장된 국민연금 값(당월 값 등)에 "12개월 못 받음" 표시를 붙인다. 저장된 값이 없으면 붙일 곳이 없다."""
    data = row["nps_data"]
    if data is not None and data.get(MONTHS_STATUS) != FAILED:
        data[MONTHS_STATUS] = FAILED
        app_db.set_nps_data(row["id"], data, None)


def fill_months(row: dict, lookup=nps.lookup_names, wait=time.sleep) -> str:
    """그 회사의 12개월치를 API로 받아 저장한다(최대 _ATTEMPTS번, 호출 실패 때만 재시도). 돌려주는 값:
    "ok"(12개월) | "api_limited"(조회는 됐으나 12개월 미만) | "failed"(조회 실패 또는 확정 못 함, 기존 값에 "12개월 못 받음" 표시).
    API가 CSV 당월보다 한 달 이상 늦을 수 있어 받은 뒤 CSV 당월을 덧붙인다."""
    got = None
    for attempt in range(_ATTEMPTS):
        try:
            got = lookup(_names(row), row["business_no"])
            break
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


async def on_registered(company_info_id: int, is_new: bool) -> None:
    """등록·재분석이 company_info 행을 정한 뒤 부른다. 새 회사면 CSV 당월을 채우고, 새 회사이거나 "12개월 못 받음"
    표시가 있으면 12개월 채우기를 백그라운드로 띄운다. 어떤 실패도 등록을 막지 않는다."""
    try:
        row = await asyncio.to_thread(app_db.get_company_row, company_info_id)
        if row is None:
            return
        if is_new and await asyncio.to_thread(fill_current_month, row):
            row = await asyncio.to_thread(app_db.get_company_row, company_info_id)
        marked = (row["nps_data"] or {}).get(MONTHS_STATUS) == FAILED
        if (is_new or marked) and row["id"] not in _in_flight:
            _in_flight.add(row["id"])
            task = asyncio.create_task(_fill_months_task(row))
            _tasks.add(task)
            task.add_done_callback(_tasks.discard)
    except Exception:
        logger.exception("국민연금 채우기 시작 실패 (company_info=%s)", company_info_id)
