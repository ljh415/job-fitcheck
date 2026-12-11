"""새 company_info 표(사업자번호 키)와 저장 함수 점검 — 임시 DB만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_company_info_table`
"""
import json
import pathlib
import tempfile

from config import settings
from services import app_db
from services.app_db import get_connection, init_db


def _row(business_no):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM company_info WHERE business_no = ?", (business_no,)).fetchone()
    return dict(row) if row else None


def _count():
    with get_connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM company_info").fetchone()[0]


def main():
    wanted = dict(source="wanted", source_url="https://www.wanted.co.kr/company/5252",
                  company_payload={"w": 1}, posting_company_payload={"registration_number": "8808801247"})
    remember = dict(source="remember", source_url="https://career.rememberapp.co.kr/job/company/1",
                    company_payload={"r": 1}, posting_company_payload={"chips": []})
    bn = "8808801247"

    # 1. 새 행: 값·원본·별칭이 들어가고 id가 생긴다
    id1 = app_db.upsert_company_info(
        bn, **wanted, company_name="더스윙", employee_count="103명 (국민연금 기준)",
        revenue_won=58601611000, revenue_as_of="2024-12-31", listing_status="비상장", aliases=["SWING", "더스윙"],
    )
    row = _row(bn)
    assert row["id"] == id1 and row["company_name"] == "더스윙" and row["display_name"] == "SWING", row
    assert row["employee_count"] == "103명 (국민연금 기준)" and row["revenue_won"] == 58601611000
    assert row["nps_data"] is None and row["updated_at"]
    sd = json.loads(row["source_data"])
    assert list(sd) == ["wanted"] and sd["wanted"]["url"] == wanted["source_url"] and sd["wanted"]["collected_at"], sd
    assert sd["wanted"]["company_payload"] == {"w": 1} and sd["wanted"]["posting_company_payload"]["registration_number"] == bn
    print("1. 새 행: 값·사이트 원본(url·collected_at·두 payload)·별칭이 저장되고 같은 이름은 별칭에서 빠진다")

    # 2. 같은 번호의 다른 사이트: 행은 하나, 사이트 키가 추가되고 기존 사이트 원본은 그대로,
    #    받은 값만 덮어쓰고 빈 값은 기존 값을 지우지 않으며, 대표 이름은 그대로고 새 이름은 별칭으로
    id2 = app_db.upsert_company_info(
        bn, **remember, company_name="(주)더스윙", employee_count="160명 (2026.09 기준)",
        funding_stage="시리즈B", aliases=["SWING"],
    )
    row = _row(bn)
    assert id2 == id1 and _count() == 1, (id1, id2, _count())
    sd = json.loads(row["source_data"])
    assert set(sd) == {"wanted", "remember"} and sd["wanted"]["company_payload"] == {"w": 1}, sd
    assert row["employee_count"] == "160명 (2026.09 기준)"  # 나중에 받은 값이 이긴다
    assert row["revenue_won"] == 58601611000 and row["revenue_as_of"] == "2024-12-31" and row["listing_status"] == "비상장"  # 빈 값은 안 덮는다
    assert row["funding_stage"] == "시리즈B"
    assert row["company_name"] == "더스윙" and row["display_name"] == "SWING|(주)더스윙", row
    print("2. 같은 번호의 다른 사이트: 행 1개 유지(id 같음), 사이트 키 추가, 받은 값만 덮어쓰고 빈 값은 유지, 대표 이름 유지·새 이름은 별칭")

    # 3. 같은 사이트 재수집: 그 키만 덮어쓰고 별칭은 누적
    app_db.upsert_company_info(bn, **dict(wanted, company_payload={"w": 2}), company_name="더스윙", aliases=["더스윙코리아"])
    row = _row(bn)
    sd = json.loads(row["source_data"])
    assert sd["wanted"]["company_payload"] == {"w": 2} and sd["remember"]["company_payload"] == {"r": 1}, sd
    assert row["display_name"] == "SWING|(주)더스윙|더스윙코리아", row["display_name"]
    assert app_db.get_company_aliases(bn) == ["SWING", "(주)더스윙", "더스윙코리아"]
    assert app_db.get_company_aliases("0000000000") == []
    print("3. 같은 사이트 재수집: 그 사이트 키만 덮어쓰고 다른 키·별칭은 유지·누적, 없는 번호의 별칭은 빈 목록")

    assert app_db.merge_company_aliases("롯데그룹|LOTTE", ["에스케이그룹", "SK"], "롯데이노베이트") == "LOTTE|SK"
    assert app_db.merge_company_aliases("토스", ["토스뱅크", "(주)토스 뱅크", "토스뱅크 주식회사"], "비바리퍼블리카") == "토스"

    # 4. 매출은 금액·기준일이 한 쌍으로 바뀐다(금액이 있을 때만)
    app_db.upsert_company_info(bn, **wanted, revenue_won=70000000000, revenue_as_of="2025-12-31")
    row = _row(bn)
    assert row["revenue_won"] == 70000000000 and row["revenue_as_of"] == "2025-12-31"
    app_db.upsert_company_info(bn, **wanted, revenue_won=None, revenue_as_of="1999-01-01")
    row = _row(bn)
    assert row["revenue_won"] == 70000000000 and row["revenue_as_of"] == "2025-12-31", row
    print("4. 매출: 금액이 있으면 금액·기준일이 함께 바뀌고, 금액이 없으면 기준일만 따로 바뀌지 않음")

    # 5. 다른 번호는 다른 행, 같은 번호 중복 삽입은 막힌다, 번호 없이는 못 만든다
    id3 = app_db.upsert_company_info("1138645836", **remember, company_name="번개장터(주)")
    assert id3 != id1 and _count() == 2
    with get_connection() as conn:
        try:
            conn.execute("INSERT INTO company_info (business_no, updated_at) VALUES (?, 'x')", (bn,))
            raise AssertionError("같은 번호가 두 번 들어감")
        except app_db.sqlite3.IntegrityError:
            pass
        try:
            conn.execute("INSERT INTO company_info (business_no, updated_at) VALUES (NULL, 'x')")
            raise AssertionError("번호 없는 행이 들어감")
        except app_db.sqlite3.IntegrityError:
            pass
    print("5. 다른 번호는 다른 행, 같은 번호 중복·번호 없는 행은 DB가 거부")

    # 6. 원문 버전·삭제 정리: 마지막 공고가 지워질 때만 회사 행이 지워진다
    app_db.record_raw_version("a", "원문 A", id1)
    app_db.record_raw_version("b", "원문 B", id1)
    assert app_db.latest_raw_version("a") == {"company_info_id": id1}
    assert app_db.latest_raw_version("없음") is None
    assert app_db.delete_raw_versions_for_slug("a") == (1, 0) and _row(bn) is not None  # b가 아직 가리킨다
    assert app_db.delete_raw_versions_for_slug("b") == (1, 1) and _row(bn) is None
    print("6. 원문 버전·삭제: 마지막 공고가 지워질 때만 회사 행도 지워지고 최신 원문 버전은 회사 행 id만 돌려준다")

    # 7. 국민연금 데이터가 있는 행은 사이트를 다시 수집해도 임직원 수가 유지되고 다른 값은 그대로 갱신된다
    id7 = app_db.upsert_company_info("1112233334", **wanted, company_name="가나다", employee_count="50명 (사이트)")
    app_db.set_nps_data(id7, {"x": 1}, "54명 (국민연금 기준 2026-10)", "주식회사가나다")
    row = _row("1112233334")
    assert row["employee_count"] == "54명 (국민연금 기준 2026-10)" and row["nps_data"] and "주식회사가나다" in row["display_name"], row
    app_db.upsert_company_info("1112233334", **remember, employee_count="99명", funding_stage="시리즈 A")
    row = _row("1112233334")
    assert row["employee_count"] == "54명 (국민연금 기준 2026-10)" and row["funding_stage"] == "시리즈 A", row
    app_db.upsert_company_info("5556677778", **wanted, company_name="라마바", employee_count="10명")
    app_db.upsert_company_info("5556677778", **remember, employee_count="20명")  # 국민연금 데이터 없음 → 사이트 값 갱신
    assert _row("5556677778")["employee_count"] == "20명"
    print("7. 국민연금 데이터가 있는 행의 임직원 수는 사이트 재수집이 덮어쓰지 않고, 없는 행은 사이트 값으로 갱신된다")

    # 8. 가려진 번호 행(etc)이 있는 회사를 전체 번호로 저장하면 그 행이 이어지고, 이름이 다르면 새 행이다
    etc = {"source": "etc", "source_url": "u", "company_payload": None, "posting_company_payload": None}
    masked = app_db.upsert_company_info("669860****", **etc, company_name="네이버웹툰 유한회사", aliases=["NAVER WEBTOON"])
    app_db.set_nps_data(masked, {"x": 1}, "970명 (국민연금 기준 2026-10)")
    app_db.record_raw_version("c", "원문 C", masked)
    other = app_db.upsert_company_info("6698601111", **wanted, company_name="전혀다른회사")
    assert other != masked and _row("669860****") is not None
    same = app_db.upsert_company_info("6698602222", **wanted, company_name="네이버웹툰(주)", employee_count="51-300명")
    row = _row("6698602222")
    assert same == masked and _row("669860****") is None and row["company_name"] == "네이버웹툰 유한회사", row
    assert row["nps_data"] and row["employee_count"] == "970명 (국민연금 기준 2026-10)" and app_db.latest_raw_version("c") == {"company_info_id": masked}
    assert set(json.loads(row["source_data"])) == {"etc", "wanted"}
    assert app_db.upsert_company_info("6698602222", **remember, company_name="네이버웹툰") == masked
    print("8. 가려진 번호 행이 있는 회사는 전체 번호로 저장할 때 그 행을 잇고(id·국민연금 값·공고 연결 유지), 이름이 다르면 새 행")


    # 9. 같은 원문을 다시 남길 때: 비어 있던 회사 연결은 채우고, 이미 있는 연결은 바꾸거나 지우지 않는다
    first = app_db.record_raw_version("d", "원문 D")
    assert app_db.record_raw_version("d", "원문 D", masked) == first and app_db.latest_raw_version("d") == {"company_info_id": masked}
    assert app_db.record_raw_version("d", "원문 D", other) == first and app_db.latest_raw_version("d") == {"company_info_id": masked}
    assert app_db.record_raw_version("d", "원문 D") == first and app_db.latest_raw_version("d") == {"company_info_id": masked}
    print("9. 같은 원문이면 행은 그대로이고 비어 있던 회사 연결만 채운다(있는 연결은 유지)")

    # 10. 마지막 공고를 지워도 국민연금 값이 있는 회사 행은 남고, 같은 번호로 다시 등록하면 그 행에 이어진다
    assert app_db.delete_raw_versions_for_slug("c")[1] == 0  # "d"가 아직 가리킨다
    assert app_db.delete_raw_versions_for_slug("d") == (1, 0)
    row = _row("6698602222")
    assert row and row["nps_data"] and row["id"] == masked, row
    assert app_db.upsert_company_info("6698602222", **wanted, company_name="네이버웹툰") == masked
    print("10. 국민연금 값이 있는 회사 행은 마지막 공고를 지워도 남고, 다시 등록하면 이어 쓴다")

with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    app_db.DB_PATH = settings.data_dir / "app.db"
    init_db()
    main()

print("company_info 표 self-check 통과")
