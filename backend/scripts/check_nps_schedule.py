"""국민연금 갱신 스케줄(services/nps_schedule.py) 점검 — 가짜 날짜·포털·받기 함수와 임시 폴더·DB만 쓴다.

실행: backend/에서 `python3 -m scripts.check_nps_schedule`
"""
import asyncio
import csv
import pathlib
import tempfile
from datetime import date, datetime

from config import settings
from notify.format import build_message
from services import app_db, nps_csv, nps_download, nps_schedule as sch

FILE = "nps_20261224.csv"
INFO = {"filename": "nps_20261123.csv", "next": date(2026, 12, 24)}
NEW = {"filename": FILE, "next": date(2027, 1, 22)}


def write_csv(path):
    with open(path, "w", encoding="cp949", newline="") as f:
        csv.writer(f).writerows([["자료생성년월", "사업장명", "사업자등록번호", "사업장가입상태코드", "가입자수", "신규취득자수", "상실가입자수"],
                                 ["2026-11", "가나다", "111111", "1", "10", "1", "0"]])


def main():
    folder = settings.data_dir / "nps"
    folder.mkdir(parents=True)
    now = datetime(2026, 12, 10, 16, 0)

    # 1. 성공 기록이 없으면 다음 새벽, 있으면 예정일 다음날 새벽
    assert sch.next_run(now, INFO) == datetime(2026, 12, 11, 4, 0)
    assert sch.next_run(datetime(2026, 12, 11, 3, 0), INFO) == datetime(2026, 12, 11, 4, 0)
    nps_csv.write_log({"result": "ok", "file": INFO["filename"]})
    assert sch.next_run(now, INFO) == datetime(2026, 12, 25, 4, 0) and not sch.needs_update(INFO["filename"])
    print("1. 갱신 안 한 파일은 다음 새벽 4시, 갱신한 파일이면 예정일 다음날 새벽 4시")

    # 2. 예정일이 지났는데 새 파일이 없으면 매일, 새 파일이 아니면 갱신하지 않는다
    assert sch.next_run(datetime(2026, 12, 26, 4, 0), INFO) == datetime(2026, 12, 27, 4, 0)
    calls = []
    assert sch.run_once(check=lambda: INFO, download=lambda: calls.append(1)) == INFO and not calls
    print("2. 예정일이 지나면 매일 확인하고, 같은 파일이면 아무것도 하지 않는다")

    # 3. 새 파일: 받기 → etc 연결 → 월별 갱신 → 옛 파일 삭제
    order = []
    write_csv(folder / INFO["filename"])

    def download():
        order.append("받기")
        write_csv(folder / FILE)
        nps_download._point_latest(folder / FILE)
        return folder / FILE

    update_all = nps_csv.update_all
    nps_csv.update_all = lambda path: order.append("월별 갱신") or update_all(path)
    try:
        sch.run_once(check=lambda: NEW, download=download, link=lambda: order.append("etc 연결"))
    finally:
        nps_csv.update_all = update_all
    assert order == ["받기", "etc 연결", "월별 갱신"] and not sch.needs_update(FILE), order
    assert sorted(p.name for p in folder.iterdir()) == [FILE, "nps_latest"]
    assert sch.next_run(datetime(2026, 12, 25, 4, 30), NEW) == datetime(2027, 1, 23, 4, 0)
    print("3. 새 파일이면 받기·etc 연결·갱신·옛 파일 삭제를 하고 다음 예정일을 기다린다")

    # 4. 실패: 첫 시도 + 재시도 3번 뒤 포기, 옛 파일은 지우지 않는다(받기에 실패하면 etc 연결도 하지 않는다)
    later = {"filename": "nps_20270122.csv", "next": date(2027, 2, 22)}

    def broken():
        raise nps_download.NpsDownloadError("캡차")

    for n in range(1, 5):
        assert sch.needs_update(later["filename"]), n
        sch.run_once(check=lambda: later, download=broken, link=lambda: order.append("연결하면 안 됨"))
        assert sch.failures(later["filename"]) == n
    assert not sch.needs_update(later["filename"]) and "연결하면 안 됨" not in order and (folder / FILE).exists()
    assert sch.next_run(datetime(2027, 1, 27, 4, 0), later) == datetime(2027, 2, 23, 4, 0)
    print("4. 실패는 4번(재시도 3번)까지, 이후 포기하고 다음 예정일을 기다린다")

    # 5. 받은 뒤 갱신에서 실패하면 다음번에 다시 받지 않고 갱신만 하고, 실패는 한 번만 기록된다
    bad = {"filename": "nps_20270222.csv", "next": date(2027, 3, 22)}

    def download_bad():
        (folder / bad["filename"]).write_bytes(b"not,a,csv\n")
        nps_download._point_latest(folder / bad["filename"])
        return folder / bad["filename"]

    sch.run_once(check=lambda: bad, download=download_bad)
    assert sch.failures(bad["filename"]) == 1 and (folder / FILE).exists()
    sch.run_once(check=lambda: bad, download=lambda: (_ for _ in ()).throw(AssertionError("다시 받으면 안 됨")))
    assert sch.failures(bad["filename"]) == 2
    print("5. 갱신 실패는 받아 둔 파일로 다시 시도하고 한 번에 한 줄만 기록한다")

    # 6. 포털을 못 읽으면 실패로 남기고 매일 확인, 4번이면 한 달 뒤
    def no_page():
        raise nps_download.NpsDownloadError("페이지 변경")

    for _ in range(3):
        assert sch.run_once(check=no_page) is None
    assert sch.next_run(now, None) == datetime(2026, 12, 11, 4, 0)
    sch.run_once(check=no_page)
    assert sch.failures(None) == 4 and sch.next_run(now, None) == datetime(2027, 1, 10, 4, 0)
    print("6. 포털을 못 읽으면 매일 다시 확인하고, 4번이면 30일 뒤")

    # 7. 실패할 때마다 알림 1건(몇 번째인지, 마지막은 더 시도하지 않음), 성공·할 일 없음은 알림 없음
    sent = []

    async def send(materials):
        sent.append(build_message(materials, bold=lambda t: t))

    def notify(run):
        sent.clear()
        asyncio.run(sch.run_and_notify(run=run, send=send))
        return list(sent)

    last = {"filename": "nps_20270322.csv", "next": date(2027, 4, 22)}

    def broken_html():
        raise nps_download.NpsDownloadError("<html> & 캡차")

    messages = [notify(lambda: sch.run_once(check=lambda: last, download=broken_html)) for _ in range(5)]
    assert [len(m) for m in messages] == [1, 1, 1, 1, 0], messages
    assert "(1/4)" in messages[0][0] and "내일 새벽" in messages[0][0] and "(3/4)" in messages[2][0]
    assert "(4/4)" in messages[3][0] and "더 시도하지 않습니다" in messages[3][0] and last["filename"] in messages[3][0]
    assert not set("<>&") & set(messages[0][0]), messages[0]
    portal = [notify(lambda: sch.run_once(check=no_page))[0] for _ in range(5)]
    assert "(1/4)" in portal[0] and "30일 뒤" in portal[3] and "30일 뒤" in portal[4] and "5/4" not in portal[4], portal
    ok = {"filename": "nps_20270422.csv", "next": date(2027, 5, 22)}

    def download_ok():
        write_csv(folder / ok["filename"])
        nps_download._point_latest(folder / ok["filename"])
        return folder / ok["filename"]

    assert notify(lambda: sch.run_once(check=lambda: ok, download=download_ok, link=lambda: None)) == []
    print("7. 실패할 때마다 알림 1건(몇 번째인지, 마지막은 문구 구분), 성공·할 일 없음은 알림 없음")
    print(messages[0][0]); print("--"); print(messages[3][0])
    print("nps_schedule self-check 통과")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        settings.data_dir = pathlib.Path(tmp)
        app_db.DB_PATH = settings.data_dir / "app.db"
        app_db.init_db()
        main()
