"""월간 CSV 읽기·월별 갱신(services/nps_csv.py) 점검 — 가짜 CSV와 임시 DB만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_nps_csv`
"""
import copy
import csv
import json
import pathlib
import tempfile

from config import settings
from scripts.check_nps import FakeApi, rows_for
from services import app_db, nps, nps_csv

HEADER = ["자료생성년월", "사업장명", "사업자등록번호", "사업장가입상태코드 1 등록 2 탈퇴", "우편번호", "사업장지번상세주소",
          "사업장도로명상세주소", "고객법정동주소코드", "고객행정동주소코드", "법정동주소광역시도코드",
          "법정동주소광역시시군구코드", "법정동주소광역시시군구읍면동코드", "사업장형태구분코드 1 법인 2 개인",
          "사업장업종코드", "사업장업종코드명", "적용일자", "재등록일자", "탈퇴일자", "가입자수", "당월고지금액",
          "신규취득자수", "상실가입자수"]


def write_csv(path, month, rows):
    """rows: (사업장명, 번호 앞 6자리, 가입자, 신규취득, 상실[, 상태코드])."""
    with open(path, "w", encoding="cp949", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for name, prefix, members, acquired, lost, *status in rows:
            r = [""] * len(HEADER)
            r[0], r[1], r[2], r[3], r[18], r[20], r[21] = month, name, prefix, (status[0] if status else "1"), members, acquired, lost
            w.writerow(r)


def make_nps_data(name, prefix, members=100, first_ym=202610):
    return nps.lookup(name, prefix + "0000", call=FakeApi(rows_for(name, prefix, first_ym=first_ym, months=14), members=lambda r: members))["nps_data"]


def main(tmp):
    csv11 = tmp / "nps_202611.csv"

    # 1. CSV 읽기: 필요한 번호만, 탈퇴 사업장 제외, 숫자는 정수, 기준월은 YYYYMM
    write_csv(csv11, "2026-11", [("주식회사마키나락스", "441860", 190, 5, 1), ("탈퇴회사", "441860", 9, 0, 0, "2"),
                                 ("다른회사", "999999", 3, 0, 0), ("빈값회사", "441860", "", "", "")])
    month, index = nps_csv.load_index(csv11, {"441860"})
    assert month == "202611" and sorted(index) == ["441860"] and [r["wkplNm"] for r in index["441860"]] == ["주식회사마키나락스", "빈값회사"], index
    assert index["441860"][0] == {"wkplNm": "주식회사마키나락스", "bzowrRgstNo": "441860****", "dataCrtYm": "202611", "members": 190, "acquired": 5, "lost": 1}
    assert index["441860"][1]["members"] == 0
    write_csv(tmp / "mixed.csv", "2026-11", [("가", "111111", 1, 0, 0)])
    write_csv(tmp / "other_month.csv", "2026-12", [("나", "111111", 1, 0, 0)])
    rows = list(csv.reader(open(tmp / "mixed.csv", encoding="cp949"))) + list(csv.reader(open(tmp / "other_month.csv", encoding="cp949")))[1:]
    with open(tmp / "mixed.csv", "w", encoding="cp949", newline="") as f:
        csv.writer(f).writerows(rows)
    try:
        nps_csv.load_index(tmp / "mixed.csv", {"111111"})
        raise AssertionError("두 달이 섞인 파일이 통과됨")
    except ValueError:
        pass
    print("1. CSV 읽기: 번호가 맞는 등록 사업장만(탈퇴 제외), 숫자·기준월 변환, 두 달이 섞이면 오류")

    # 2. 새 달 덧붙이기: 키가 API와 같아 monthly()·문구가 그대로 읽고, 옛 달은 남는다(누적)
    data = make_nps_data("주식회사마키나락스", "441860")
    assert nps_csv.append_month(data, month, index) == "updated"
    months = nps.monthly(data)
    assert months[0] == {"ym": "202611", "members": 190, "acquired": 5, "lost": 1} and len(months) == 13
    assert months[-1]["ym"] == "202511" and len(data["period"]) == 13 and len(data["workplace_rows"]) == 13
    assert nps.employee_count_text(data) == "190명 (국민연금 기준 2026-11)" and nps.workplace_names(data) == ["주식회사마키나락스"]
    print("2. 새 달 덧붙이기: monthly()·인원 문구가 그대로 읽고 옛 달은 남아 13개월로 누적")

    # 3. 같은 달 다시, 더 오래된 달은 건드리지 않는다
    before = copy.deepcopy(data)
    assert nps_csv.append_month(data, month, index) == "unchanged" and data == before
    assert nps_csv.append_month(data, "202509", index) == "unchanged" and data == before
    print("3. 같은 달 재적용·더 오래된 달은 unchanged(중복·역행 없음)")

    # 4. 사업장 여럿: 새 달에 등록된 곳을 다시 모은다 — 새 사업장은 추가, 없어진 곳은 옛 달만 남고 갱신은 계속된다
    write_csv(tmp / "sk10.csv", "2026-10", [("SK이노베이션", "101863", 1504, 9, 3), ("SK이노베이션(주) E&S", "101863", 547, 2, 1),
                                            ("무관한회사", "101863", 40, 0, 0), ("SK이노베이션 탈퇴지점", "101863", 5, 0, 0, "2")])
    built = nps_csv.build_from_csv(tmp / "sk10.csv", ["SK이노베이션(주)"], "1018630000")
    assert nps.monthly(built)[0]["members"] == 2051 and nps.workplace_names(built) == ["SK이노베이션", "SK이노베이션(주) E&S"]
    by_name = nps_csv.lookup_by_names(tmp / "sk10.csv", ["SK이노베이션"])
    assert by_name["status"] == "matched" and nps.monthly(by_name["nps_data"])[0]["members"] == 2051
    write_csv(tmp / "sk11.csv", "2026-11", [("SK이노베이션", "101863", 1510, 9, 3), ("SK이노베이션 새지점", "101863", 30, 30, 0)])
    m, idx = nps_csv.load_index(tmp / "sk11.csv", {"101863"})
    assert nps_csv.append_month(built, m, idx) == "updated"
    assert [(x["ym"], x["members"]) for x in nps.monthly(built)] == [("202611", 1540), ("202610", 2051)], nps.monthly(built)
    assert len(built["workplaces"]) == 3 and nps.workplace_names(built)[0] == "SK이노베이션"
    write_csv(tmp / "sk_none.csv", "2026-12", [("무관한회사", "101863", 40, 0, 0)])
    m, idx = nps_csv.load_index(tmp / "sk_none.csv", {"101863"})
    snapshot = copy.deepcopy(built)
    assert nps_csv.append_month(built, m, idx) == "not_found" and built == snapshot
    print("4. 사업장 여럿은 합산하고, 새 곳 추가·없어진 곳은 옛 달만, 회사 사업장이 하나도 없으면 그대로 둔다")

    # 5. 이름 표기가 API와 달라도 같은 사업장으로 찾는다(더스윙), 이름이 바뀐 단독 사업장도 찾는다, 후보가 여럿이면 못 찾음
    swing = make_nps_data("주식회사더스윙(TheSwingCO.,LTD)", "880880", 103)
    write_csv(tmp / "swing.csv", "2026-11", [("주식회사더스윙(TheSwingCO. LTD)", "880880", 104, 1, 0), ("주식회사엠피컴퍼니", "880880", 26, 0, 0)])
    m, idx = nps_csv.load_index(tmp / "swing.csv", {"880880"})
    assert nps_csv.append_month(swing, m, idx) == "updated" and nps.monthly(swing)[0]["members"] == 104
    renamed = make_nps_data("옛이름", "555555", 10)
    write_csv(tmp / "renamed.csv", "2026-11", [("새이름", "555555", 12, 0, 0)])
    m, idx = nps_csv.load_index(tmp / "renamed.csv", {"555555"})
    assert nps_csv.append_month(renamed, m, idx) == "updated"
    lost = make_nps_data("옛이름", "555555", 10)
    write_csv(tmp / "two.csv", "2026-11", [("새이름", "555555", 12, 0, 0), ("또다른이름", "555555", 7, 0, 0)])
    m, idx = nps_csv.load_index(tmp / "two.csv", {"555555"})
    assert nps_csv.append_month(lost, m, idx) == "not_found"
    dup = make_nps_data("같은이름", "666666", 10)
    write_csv(tmp / "dup.csv", "2026-11", [("같은이름", "666666", 5, 0, 0), ("같은이름", "666666", 6, 0, 0)])
    m, idx = nps_csv.load_index(tmp / "dup.csv", {"666666"})
    assert nps_csv.append_month(dup, m, idx) == "updated" and nps.monthly(dup)[0]["members"] == 11
    print("5. 표기가 달라도 같은 이름이면 찾고, 단독 사업장은 이름이 바뀌어도 찾고, 후보가 여럿이면 못 찾고, 같은 이름 중복은 더한다")

    # 6. 전체 갱신: 임시 DB의 행들을 갱신하고 인원 문구를 바꾸며 결과와 기록 한 줄을 남긴다
    def add(business_no, name, nd):
        rid = app_db.upsert_company_info(business_no, source="wanted", source_url="u", company_payload=None,
                                         posting_company_payload=None, company_name=name, employee_count="사이트 값")
        app_db.set_nps_data(rid, nd, nps.employee_count_text(nd))
        return rid

    a = add("4418600001", "주식회사마키나락스", make_nps_data("주식회사마키나락스", "441860"))
    b = add("9999990001", "없는회사", make_nps_data("없는회사", "999990"))
    c = add("1111110001", "이미최신", make_nps_data("이미최신", "111112", first_ym=202611))
    plain = app_db.upsert_company_info("7777770001", source="wanted", source_url="u", company_payload=None,
                                       posting_company_payload=None, company_name="국민연금없음", employee_count="51-300명")
    write_csv(csv11, "2026-11", [("주식회사마키나락스", "441860", 190, 5, 1), ("이미최신", "111112", 55, 0, 0)])
    summary = nps_csv.update_all(csv11)
    assert summary == {"month": "202611", "total": 3, "updated": 1, "unchanged": 1, "not_found": 1, "files_updated": 0}, summary
    with app_db.get_connection() as conn:
        rows = {r["id"]: dict(r) for r in conn.execute("SELECT id, employee_count, nps_data FROM company_info")}
    assert rows[a]["employee_count"] == "190명 (국민연금 기준 2026-11)" and rows[b]["employee_count"] == "100명 (국민연금 기준 2026-10)"
    assert rows[plain]["employee_count"] == "51-300명" and rows[plain]["nps_data"] is None
    assert nps.monthly(json.loads(rows[a]["nps_data"]))[0]["ym"] == "202611"
    assert nps_csv.update_all(csv11)["updated"] == 0
    lines = [json.loads(x) for x in (settings.data_dir / nps_csv.LOG_FILE).read_text(encoding="utf-8").splitlines()]
    assert lines[0]["result"] == "ok" and lines[0]["updated"] == 1 and lines[0]["file"] == "nps_202611.csv" and lines[0]["at"] and lines[0]["kind"] == "monthly_update", lines[0]
    print("6. 전체 갱신: 행별로 덧붙이고 인원 문구를 바꾸며 값 없는 행은 그대로, 재실행은 변화 없음, 결과가 기록에 한 줄 남는다")

    # 7. CSV를 못 읽으면 실패로 기록하고 예외를 올린다(재시도는 호출하는 쪽), 컬럼이 없으면 읽기 실패
    try:
        nps_csv.update_all(tmp / "없는파일.csv")
        raise AssertionError("없는 파일이 통과됨")
    except FileNotFoundError:
        pass
    (tmp / "bad.csv").write_text("a,b\n1,2\n", encoding="cp949")
    try:
        nps_csv.update_all(tmp / "bad.csv")
        raise AssertionError("컬럼 없는 파일이 통과됨")
    except ValueError:
        pass
    lines = [json.loads(x) for x in (settings.data_dir / nps_csv.LOG_FILE).read_text(encoding="utf-8").splitlines()]
    assert [(x["result"], x.get("reason")) for x in lines[-2:]] == [("failed", "CSV 파일 없음"), ("failed", "CSV 읽기 실패")], lines[-2:]
    print("7. CSV를 못 읽으면 실패 사유와 함께 기록하고 예외를 올린다")

    # 8. 지점 번호(85): 회사명이 끊겨 이어지는 곳만 합산, 본점과 같은 이름의 지점은 따로 센다
    csv85 = tmp / "branch.csv"
    rows85 = [("가나 주식회사", "111860", 10, 1, 0), ("가나(주)", "222850", 100, 2, 0), ("가나(주) 부산", "333850", 5, 0, 0),
              ("가나다라(주) 대전점", "444850", 7, 0, 0), ("가나 남의회사", "555860", 9, 0, 0), ("(주)가나가나 서울지점", "666850", 3, 0, 0)]
    write_csv(csv85, "2026-11", rows85)
    data = nps_csv.build_from_csv(csv85, ["가나"], "1118600000")
    assert nps.monthly(data)[0]["members"] == 115 and data["query"]["business_no6"] == "111860", data
    assert nps_csv.lookup_by_names(csv85, ["가나"])["status"] == "matched"
    write_csv(tmp / "branch12.csv", "2026-12", rows85 + [("가나(주) 새지점", "777850", 4, 4, 0)])
    month12, index12 = nps_csv.load_index(tmp / "branch12.csv", {"111860", "222850", "333850"}, frozenset({"가나"}))
    assert nps_csv.append_month(data, month12, index12) == "updated" and nps.monthly(data)[0]["members"] == 119, nps.monthly(data)[0]

    api_rows = [r for name, prefix in (("가나 주식회사", "111860"), ("가나(주)", "222850")) for r in rows_for(name, prefix, months=2)]
    got = nps.lookup("가나", "1118600000", call=FakeApi(api_rows, members=lambda r: 10), branches=[("가나(주)", "222850")])
    assert got["status"] == "matched" and nps.monthly(got["nps_data"])[0]["members"] == 20, got
    print("8. 지점 번호 사업장은 회사명이 맞을 때만 합산하고, 월간 갱신·API 조회에서도 이어진다")

with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    main(pathlib.Path(tmp))

print("nps_csv self-check 통과")
