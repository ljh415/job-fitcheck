"""새 회사 등록 때 국민연금 채우기(services/nps_fill.py) 점검 — 가짜 CSV·가짜 국민연금 응답과 임시 폴더·DB만 쓰고
네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_nps_fill`
"""
import asyncio
import csv
import pathlib
import tempfile

from config import settings
from scripts.check_nps import FakeApi, rows_for
from services import app_db, nps, nps_csv, nps_fill

NAME, BNO = "주식회사마키나락스", "4418601234"
_HEADER = ["자료생성년월", "사업장명", "사업자등록번호", "사업장가입상태코드 1 등록 2 탈퇴", "가입자수", "신규취득자수", "상실가입자수"]


def write_csv(path, month, rows):
    """rows: (사업장명, 번호 앞 6자리, 가입자, 신규취득, 상실)."""
    with open(path, "w", encoding="cp949", newline="") as f:
        w = csv.writer(f)
        w.writerow(_HEADER)
        for name, prefix, members, acquired, lost in rows:
            w.writerow([month, name, prefix, "1", members, acquired, lost])


def new_row(business_no=BNO, name=NAME):
    return app_db.get_company_row(app_db.upsert_company_info(business_no, "wanted", "u", None, None, company_name=name, employee_count="51-300명"))


def fake_lookup(rows, members=None):
    return lambda names, bno: nps.lookup_names(names, bno, call=FakeApi(rows, members=members))


def run_registered(company_info_id, lookup, waits=None):
    """on_registered를 부르고 띄운 백그라운드 채우기가 끝날 때까지 기다린다(가짜 조회·대기 없음으로 바꿔서)."""
    original = nps_fill.fill_months
    nps_fill.fill_months = lambda row, **kw: original(row, lookup=lookup, wait=(waits.append if waits is not None else lambda s: None))

    async def go():
        await nps_fill.on_registered(company_info_id)
        started = len(nps_fill._tasks)
        await asyncio.gather(*list(nps_fill._tasks))
        return started

    try:
        return asyncio.run(go())
    finally:
        nps_fill.fill_months = original


def main():
    data_dir = settings.data_dir / "nps"
    data_dir.mkdir(parents=True, exist_ok=True)

    # 1. 최신 CSV 고르기: 파일명 순 마지막, 없으면 None
    assert nps_fill.latest_csv() is None
    write_csv(data_dir / "nps_202610.csv", "2026-10", [(NAME, "441860", 180, 2, 1)])
    write_csv(data_dir / "nps_202611.csv", "2026-11", [(NAME, "441860", 190, 5, 1), ("다른회사", "999999", 3, 0, 0)])
    assert nps_fill.latest_csv().name == "nps_202611.csv"
    print("1. data/nps/에서 파일명 순 최신 CSV를 쓰고 없으면 None")

    # 2. CSV로 당월 한 달분 만들기: 이름이 같은 사업장만, 이름이 다르면 번호가 맞아도 만들지 않는다
    csv11 = data_dir / "nps_202611.csv"
    d = nps_csv.build_from_csv(csv11, [None, "마키나락스"], BNO)
    assert d and list(d["detail"]) == ["202611"] and nps.employee_count_text(d) == "190명 (국민연금 기준 2026-11)", d
    assert d["period"]["202611"] == {"nwAcqzrCnt": 5, "lssJnngpCnt": 1, "source": "csv"} and nps.workplace_names(d) == [NAME]
    assert nps_csv.build_from_csv(csv11, ["이름바뀐회사"], BNO) is None and nps_csv.build_from_csv(csv11, [NAME], "999") is None
    print("2. CSV 당월 값: 이름이 같은 사업장만 만들고(API와 같은 키), 이름이 다르거나 번호가 짧으면 None")

    # 3. 새 회사 당월 채우기: 값·인원 문구가 들어가고 "12개월 못 받음" 표시가 붙는다. CSV가 없으면 아무것도 안 한다
    row = new_row()
    assert nps_fill.fill_current_month(row)
    saved = app_db.get_company_row(row["id"])
    assert nps_fill.MONTHS_STATUS not in saved["nps_data"] and nps.monthly(saved["nps_data"])[0]["members"] == 190
    with app_db.get_connection() as conn:
        assert conn.execute("SELECT employee_count FROM company_info WHERE id = ?", (row["id"],)).fetchone()[0] == "190명 (국민연금 기준 2026-11)"
    none_row = new_row("1111111111", "없는회사")
    assert not nps_fill.fill_current_month(none_row) and app_db.get_company_row(none_row["id"])["nps_data"] is None
    print("3. 새 회사: CSV 당월 값·인원 문구 저장(표시는 아직 없음), CSV에 없으면 저장 없음")

    # 4. 12개월 채우기: API 12개월 + CSV 당월(API보다 늦은 달) 덧붙임, 표시 없음
    got = nps_fill.fill_months(saved, lookup=fake_lookup(rows_for(NAME, "441860", first_ym=202609, months=14)))
    data = app_db.get_company_row(row["id"])["nps_data"]
    months = nps.monthly(data)
    assert got == "ok" and len(months) == 13 and months[0]["ym"] == "202611" and months[0]["members"] == 190 and nps_fill.MONTHS_STATUS not in data, (got, months[:2])
    print("4. API 12개월 + CSV 당월 덧붙임(API가 한 달 늦어도 최신월 유지), 표시 제거")

    # 5. API가 12개월 미만만 주면 "API 제공분만" 표시, 재분석에서 다시 부르지 않는다
    short = new_row("2222222222", "짧은회사")
    got = nps_fill.fill_months(short, lookup=fake_lookup(rows_for("짧은회사", "222222", first_ym=202610, months=10)))
    assert got == nps_fill.API_LIMITED and app_db.get_company_row(short["id"])["nps_data"][nps_fill.MONTHS_STATUS] == nps_fill.API_LIMITED
    calls = []
    run_registered(short["id"], lambda names, bno: calls.append(names))
    assert calls == []
    print("5. API 12개월 미만이면 'API 제공분만' 표시를 남기고 재분석 때 다시 조회하지 않는다")

    # 6. 호출 실패는 5번까지 재시도: 중간에 성공하면 ok, 5번 모두 실패하면 기존 값·표시 유지
    flaky = new_row("3333333333", "불안정회사")
    state = {"n": 0}
    api_ok = fake_lookup(rows_for("불안정회사", "333333", months=14))

    def flaky_lookup(names, bno):
        state["n"] += 1
        if state["n"] <= 2:
            raise nps.NpsError("가짜 실패")
        return api_ok(names, bno)

    waits = []
    assert nps_fill.fill_months(flaky, lookup=flaky_lookup, wait=waits.append) == "ok" and state["n"] == 3 and len(waits) == 2
    dead = new_row("4444444444", "실패회사")
    attempts = []

    def always_fail(names, bno):
        attempts.append(1)
        raise nps.NpsError("가짜 실패")

    waits = []
    assert nps_fill.fill_months(dead, lookup=always_fail, wait=waits.append) == nps_fill.FAILED and len(attempts) == 5 and len(waits) == 4
    assert app_db.get_company_row(dead["id"])["nps_data"] is None
    csv_only = new_row("7777777777", "당월만회사")
    write_csv(data_dir / "nps_202611.csv", "2026-11", [(NAME, "441860", 190, 5, 1), ("당월만회사", "777777", 12, 0, 0)])
    assert nps_fill.fill_current_month(csv_only)
    csv_only = app_db.get_company_row(csv_only["id"])
    assert nps_fill.MONTHS_STATUS not in csv_only["nps_data"]
    assert nps_fill.fill_months(csv_only, lookup=always_fail, wait=lambda s: None) == nps_fill.FAILED
    assert app_db.get_company_row(csv_only["id"])["nps_data"][nps_fill.MONTHS_STATUS] == nps_fill.FAILED and len(nps.monthly(app_db.get_company_row(csv_only["id"])["nps_data"])) == 1
    assert run_registered(csv_only["id"], fake_lookup(rows_for("당월만회사", "777777", first_ym=202611, months=14))) == 1
    assert nps_fill.MONTHS_STATUS not in app_db.get_company_row(csv_only["id"])["nps_data"]
    marked = app_db.get_company_row(row["id"])
    marked["nps_data"][nps_fill.MONTHS_STATUS] = nps_fill.FAILED
    app_db.set_nps_data(row["id"], marked["nps_data"], None)
    assert nps_fill.fill_months(app_db.get_company_row(row["id"]), lookup=always_fail, wait=lambda s: None) == nps_fill.FAILED
    assert app_db.get_company_row(row["id"])["nps_data"][nps_fill.MONTHS_STATUS] == nps_fill.FAILED
    print("6. 호출 실패는 5번까지 재시도(대기 4번), 모두 실패하면 당월 값에 '12개월 못 받음' 표시를 붙이고 재분석 때 다시 채운다")

    # 7. 등록 흐름: 새 회사는 CSV 당월을 바로 넣고 백그라운드 채우기를 띄운다 → 끝나면 12개월
    reg = new_row("5555555555", "등록회사")
    write_csv(data_dir / "nps_202611.csv", "2026-11", [(NAME, "441860", 190, 5, 1), ("등록회사", "555555", 77, 1, 0)])
    started = run_registered(reg["id"], fake_lookup(rows_for("등록회사", "555555", first_ym=202611, months=14)))
    data = app_db.get_company_row(reg["id"])["nps_data"]
    assert started == 1 and len(nps.monthly(data)) == 12 and nps_fill.MONTHS_STATUS not in data
    print("7. 새 회사 등록: CSV 당월 + 백그라운드 12개월 채우기가 끝나면 12개월·표시 없음")

    # 8. 기존 회사: 표시가 없으면 아무것도 안 하고, '12개월 못 받음' 표시가 있으면 다시 채운다
    calls = []
    assert run_registered(reg["id"], lambda names, bno: calls.append(names)) == 0 and calls == []
    assert run_registered(row["id"], fake_lookup(rows_for(NAME, "441860", first_ym=202611, months=14))) == 1
    assert nps_fill.MONTHS_STATUS not in app_db.get_company_row(row["id"])["nps_data"]
    print("8. 기존 회사: 표시 없으면 건드리지 않고, '12개월 못 받음'이면 재분석 때 다시 채운다")

    # 9. 채우기 안에서 예외가 나도 등록은 막히지 않고, 같은 회사의 채우기가 겹쳐 돌지 않는다
    boom = new_row("6666666666", "예외회사")

    def explode(names, bno):
        raise RuntimeError("예상 밖 오류")

    run_registered(boom["id"], explode)
    assert boom["id"] not in nps_fill._in_flight
    nps_fill._in_flight.add(boom["id"])
    assert run_registered(boom["id"], fake_lookup([])) == 0
    nps_fill._in_flight.discard(boom["id"])
    print("9. 채우기 중 예외가 나도 등록은 계속되고, 같은 회사는 동시에 두 번 돌지 않는다")

    # 10. 표시가 없어도 12개월이 안 되면 다시 받고(받는 중 서버가 내려간 회사), 갖고 있던 달은 사라지지 않는다
    gap = new_row("8888888888", "공백회사")
    csv_path = data_dir / "nps_202611.csv"
    for ym, members in (("2026-09", 31), ("2026-10", 32), ("2026-11", 33)):
        write_csv(csv_path, ym, [("공백회사", "888888", members, 0, 0)])
        if gap["nps_data"] is None:
            assert nps_fill.fill_current_month(gap)
        else:
            month, index = nps_csv.load_index(csv_path, {"888888"})
            nps_csv.append_month(gap["nps_data"], month, index)
            app_db.set_nps_data(gap["id"], gap["nps_data"], None)
        gap = app_db.get_company_row(gap["id"])
    api = fake_lookup(rows_for("공백회사", "888888", first_ym=202609, months=3), members=lambda r: 100)
    assert run_registered(gap["id"], api) == 1
    data = app_db.get_company_row(gap["id"])["nps_data"]
    got = {m["ym"]: m["members"] for m in nps.monthly(data)}
    assert got == {"202607": 100, "202608": 100, "202609": 100, "202610": 32, "202611": 33}, got
    assert [str(r["dataCrtYm"]) for r in data["workplace_rows"]] == sorted(got, reverse=True)
    assert data[nps_fill.MONTHS_STATUS] == nps_fill.API_LIMITED
    calls = []
    assert run_registered(gap["id"], lambda names, bno: calls.append(names)) == 0 and calls == []
    print("10. 표시 없이 12개월 미만이면 다시 받고, 저장돼 있던 달(API에 없는 달)은 남으며, 그래도 모자라면 이후 안 받는다")

    # 11. 받는 동안 다른 곳에서 달이 추가된 뒤 실패해도, 표시만 붙고 추가된 달은 남는다
    late = new_row("9999999999", "늦은회사")
    write_csv(data_dir / "nps_202611.csv", "2026-10", [("늦은회사", "999999", 20, 0, 0)])
    assert nps_fill.fill_current_month(late)
    stale = app_db.get_company_row(late["id"])

    def fail_after_update(names, bno):
        current = app_db.get_company_row(late["id"])["nps_data"]
        write_csv(data_dir / "nps_202611.csv", "2026-11", [("늦은회사", "999999", 21, 0, 0)])
        month, index = nps_csv.load_index(data_dir / "nps_202611.csv", {"999999"})
        nps_csv.append_month(current, month, index)
        app_db.set_nps_data(late["id"], current, None)
        return {"status": "none", "nps_data": None}

    assert nps_fill.fill_months(stale, lookup=fail_after_update) == nps_fill.FAILED
    data = app_db.get_company_row(late["id"])["nps_data"]
    assert [m["ym"] for m in nps.monthly(data)] == ["202611", "202610"] and data[nps_fill.MONTHS_STATUS] == nps_fill.FAILED, data
    print("11. 받는 중에 추가된 달은 실패 표시를 붙여도 남는다")

    # 12. 인증키가 없으면 재시도·대기 없이 no_key 표시를 남기고, 키를 넣은 뒤에는 다시 받는다
    keyless = new_row("1212121212", "키없는회사")
    write_csv(data_dir / "nps_202611.csv", "2026-11", [("키없는회사", "121212", 40, 0, 0)])
    assert nps_fill.fill_current_month(keyless)
    saved_key, settings.data_go_kr_api_key = settings.data_go_kr_api_key, ""
    waits = []
    try:
        got = nps_fill.fill_months(app_db.get_company_row(keyless["id"]), wait=waits.append)  # 실제 조회 함수(호출 전에 막힌다)
    finally:
        settings.data_go_kr_api_key = saved_key
    data = app_db.get_company_row(keyless["id"])["nps_data"]
    assert got == nps_fill.NO_KEY and waits == [] and data[nps_fill.MONTHS_STATUS] == nps_fill.NO_KEY, (got, waits)
    assert run_registered(keyless["id"], fake_lookup(rows_for("키없는회사", "121212", months=12))) == 1
    assert nps_fill.MONTHS_STATUS not in app_db.get_company_row(keyless["id"])["nps_data"]
    print("12. 인증키가 없으면 재시도 없이 표시하고, 키를 넣은 뒤 재분석하면 다시 받아 표시가 없어진다")

with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    main()

print("nps_fill self-check 통과")
