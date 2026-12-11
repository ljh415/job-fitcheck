"""국민연금 월간 갱신을 정해진 때에 돌린다: 새 CSV 확인 → 받기 → etc 공고 연결 → 월별 갱신 → 옛 CSV 삭제.
연결이 갱신보다 먼저라야 이번에 생긴 회사 행도 같은 실행에서 CSV의 최신 달을 받는다.

평소에는 확인하지 않고, 포털의 차기 등록 예정일 다음날부터 새 파일이 보일 때까지 매일 새벽에 확인한다. 실패하면
하루 한 번씩 3번 더 시도하고 그 파일은 포기한다. 실패할 때마다 알림을 보낸다 — 다음 날 알림이 없으면 성공한 것으로
읽히므로, 더 시도하지 않는 마지막 실패는 문구로 구분한다.

상태를 따로 두지 않고 갱신 기록(nps_update_log.jsonl)으로 판단한다: "받았는가"가 아니라 "그 파일로 갱신에 성공한
기록이 있는가"라서, 받은 뒤 갱신에서 실패했거나 중간에 서버가 내려가도 다시 한다. 실패 횟수도 기록의 끝에서 센다.
"""
import asyncio
import json
import logging
from datetime import datetime, time, timedelta

from config import settings
from notify import send_notification
from services import company_link, nps_csv, nps_download

logger = logging.getLogger(__name__)

_RUN_AT = time(4, 0)
_MAX_ATTEMPTS = 4                       # 첫 시도 + 하루 간격 재시도 3번
_GIVE_UP_WAIT = timedelta(days=30)      # 포털 페이지를 못 읽어 다음 예정일을 알 수 없을 때


def _entries() -> list[dict]:
    try:
        lines = (settings.data_dir / nps_csv.LOG_FILE).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    return entries


def failures(filename: str | None) -> int:
    """기록 끝에서 이어지는 filename의 실패 횟수(filename=None은 포털 페이지를 못 읽은 실패)."""
    count = 0
    for entry in reversed(_entries()):
        if entry.get("result") != "failed" or entry.get("file") != filename:
            break
        count += 1
    return count


def needs_update(filename: str) -> bool:
    done = any(e.get("result") == "ok" and e.get("file") == filename for e in _entries())
    return not done and failures(filename) < _MAX_ATTEMPTS


def next_run(now: datetime, info: dict | None) -> datetime:
    """다음에 확인할 시각. info는 nps_download.check()의 결과, 못 읽었으면 None."""
    tomorrow = datetime.combine(now.date(), _RUN_AT)
    if tomorrow <= now:
        tomorrow += timedelta(days=1)
    if info is None:
        return tomorrow + _GIVE_UP_WAIT if failures(None) >= _MAX_ATTEMPTS else tomorrow
    if needs_update(info["filename"]):
        return tomorrow
    expected = datetime.combine(info["next"] + timedelta(days=1), _RUN_AT)
    return expected if expected > now else tomorrow    # 예정일이 지났는데 새 파일이 없으면 매일 확인


def update(filename: str, download=nps_download.download, link=company_link.link_etc_postings) -> None:
    """filename으로 갱신한다. 실패는 기록에 남긴다(예외를 올리지 않는다)."""
    before = failures(filename)
    try:
        path = nps_download.latest_csv()
        if path is None or path.name != filename:
            path = download()
        try:
            link()
        except Exception:
            logger.warning("etc 공고 연결 실패(다음 갱신 때 다시 시도)", exc_info=True)
        summary = nps_csv.update_all(path)
    except Exception as e:
        logger.warning("국민연금 월간 갱신 실패 (%s)", filename, exc_info=True)
        if failures(filename) == before:    # update_all이 스스로 남긴 실패는 두 번 적지 않는다
            nps_csv.write_log({"result": "failed", "reason": str(e)[:200], "file": filename})
        return
    logger.info("국민연금 월간 갱신 완료 (%s): %s", filename, summary)
    nps_download.remove_old()


def run_once(check=nps_download.check, **steps) -> dict | None:
    """포털을 확인하고 갱신할 파일이 있으면 갱신한다. 포털 정보를 돌려주고, 못 읽으면 None."""
    try:
        info = check()
    except Exception as e:
        logger.warning("국민연금 포털 확인 실패", exc_info=True)
        nps_csv.write_log({"result": "failed", "reason": f"포털 확인 실패: {e}"[:200], "file": None})
        return None
    if needs_update(info["filename"]):
        update(info["filename"], **steps)
    return info


def failure_notice(seen: int) -> dict | None:
    """seen번째 이후에 남은 기록의 마지막이 실패면 알림 재료를, 아니면 None."""
    entries = _entries()[seen:]
    if not entries or entries[-1].get("result") != "failed":
        return None
    filename = entries[-1].get("file")
    attempt = failures(filename)
    if attempt < _MAX_ATTEMPTS:
        progress, action = f" ({attempt}/{_MAX_ATTEMPTS})", "내일 새벽 다시 시도합니다."
    elif filename:
        progress, action = f" ({_MAX_ATTEMPTS}/{_MAX_ATTEMPTS})", "더 시도하지 않습니다. 직접 확인이 필요합니다."
    else:
        progress, action = "", f"{_GIVE_UP_WAIT.days}일 뒤에 다시 확인합니다. 직접 확인이 필요합니다."
    # 텔레그램은 HTML로 보내서 오류 문장의 <, >, &가 남아 있으면 전송이 거절된다
    reason = str(entries[-1].get("reason", "")).translate(str.maketrans("<>&", "()+"))
    return {"kind": "nps_failure", "progress": progress, "file": filename, "reason": reason, "action": action}


async def run_and_notify(run=run_once, send=send_notification) -> dict | None:
    """run_once를 별도 스레드에서 돌리고, 이번 실행이 실패로 남으면 알린다."""
    seen = len(_entries())
    info = await asyncio.to_thread(run)
    notice = failure_notice(seen)
    if notice:
        await send(notice)
    return info


async def update_loop():
    """main.py의 lifespan에서 백그라운드 태스크로 시작한다. 켜질 때는 예정일만 읽고, 갱신은 새벽에 한다."""
    try:
        info = await asyncio.to_thread(nps_download.check)
    except Exception:
        logger.warning("국민연금 포털 확인 실패(다음 새벽에 다시 확인)", exc_info=True)
        info = None
    while True:
        try:
            wake = next_run(datetime.now(), info)
            logger.info("국민연금 다음 확인: %s", wake.isoformat(sep=" ", timespec="minutes"))
            await asyncio.sleep((wake - datetime.now()).total_seconds())
            info = await run_and_notify()
        except Exception:
            logger.exception("국민연금 갱신 루프 오류")
            await asyncio.sleep(24 * 3600)
