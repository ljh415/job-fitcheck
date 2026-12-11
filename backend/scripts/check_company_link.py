"""etc 공고 이름 연결(services/company_link.py) 점검 — 가짜 국민연금 응답과 임시 폴더·DB만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_company_link`
"""
import pathlib
import tempfile

import storage
from config import settings
from models import CompanyFrontmatter
from scripts.check_nps import FakeApi, rows_for
from services import app_db, company_link, nps


def post(slug, name, display="", url="https://career.example.com/job/1"):
    """공고 파일과 연결 없는 원문 버전 행을 만든다."""
    storage.write_company(slug, CompanyFrontmatter(company_name=name, display_name=display or name, source_url=url, source_type="url"), "본문")
    return app_db.record_raw_version(slug, "원문 " + slug)


def link_of(raw_version_id):
    with app_db.get_connection() as conn:
        return conn.execute("SELECT company_info_id FROM posting_raw_versions WHERE id = ?", (raw_version_id,)).fetchone()[0]


def row(company_info_id):
    return next(r for r in app_db.list_company_rows() if r["id"] == company_info_id)


def fake_lookup(rows, **kw):
    return lambda names: nps.lookup_names(names, None, call=FakeApi(rows, **kw))


def main():
    # 기존 행: 티맵(번호 있는 사이트로 들어옴, 국민연금 데이터 없음), 에스케이온(번호 있는 사이트, 국민연금 데이터 있음)
    tmap = app_db.upsert_company_info("6408802105", "wanted", "u", None, None, company_name="티맵모빌리티")
    skon_data = nps.lookup("에스케이온", "5206000001", call=FakeApi(rows_for("에스케이온주식회사", "520600")))["nps_data"]
    skon = app_db.upsert_company_info("5206000001", "remember", "u", None, None, company_name="에스케이온(주)")
    app_db.set_nps_data(skon, skon_data, nps.employee_count_text(skon_data))

    # 1. 이름이 겹치는 기존 행에 연결(국민연금 조회 없이), 공고의 다른 이름은 별칭에만 추가
    v1 = post("티맵모빌리티__a", "티맵모빌리티(주)", "TMAP Mobility")
    api = FakeApi([])
    c = company_link.link_etc_postings(lookup=lambda names: nps.lookup_names(names, None, call=api))
    assert c == {"linked": 1, "created": 0, "unmatched": 0, "failed": 0} and api.calls == [], (c, api.calls)
    assert link_of(v1) == tmap and row(tmap)["company_name"] == "티맵모빌리티" and "TMAP Mobility" in row(tmap)["display_name"], row(tmap)
    print("1. 이름이 겹치는 기존 행에 연결(조회 호출 없음), 대표 이름은 그대로, 새 이름은 별칭에만 추가")

    # 2. 겹치는 행이 없으면 국민연금 이름 맞춤으로 새 행: 번호는 마스킹 값, 대표 이름은 국민연금 사업장명, 공고 이름은 별칭
    v2 = post("대상웰라이프__a", "대상웰라이프(주)", "대상웰라이프")
    daesang = rows_for("대상웰라이프주식회사", "431870")
    c = company_link.link_etc_postings(lookup=fake_lookup(daesang))
    assert c == {"linked": 0, "created": 1, "unmatched": 0, "failed": 0}, c
    new = row(link_of(v2))
    assert new["business_no"] == "431870****" and new["company_name"] == "대상웰라이프주식회사", new
    assert "대상웰라이프(주)" in new["display_name"] and new["nps_data"] and nps.employee_count_text(new["nps_data"]).startswith("100명")
    print("2. 이름이 겹치는 행이 없으면 국민연금 이름 맞춤으로 새 행(마스킹 번호, 사업장명이 대표 이름, 공고 이름은 별칭, 국민연금 값 저장)")

    # 3. 같은 회사의 두 번째 공고는 방금 만든 행에 이름으로 연결된다(새 행을 또 만들지 않는다)
    v3 = post("대상웰라이프__b", "대상웰라이프", "대상웰라이프")
    api = FakeApi(daesang)
    c = company_link.link_etc_postings(lookup=lambda names: nps.lookup_names(names, None, call=api))
    assert c["linked"] == 1 and c["created"] == 0 and api.calls == [] and link_of(v3) == link_of(v2), c
    print("3. 같은 회사의 다음 공고는 만들어 둔 행에 이름으로 연결되고 새 행·조회가 없다")

    # 4. 번호가 있는 사이트로 이미 들어온 같은 회사(이름은 달라도 번호 앞 6자리+사업장명이 같음)는 새 행 대신 그 행에 연결
    v4 = post("에스케이온__a", "SK온 주식회사 제조", "SK온")
    before = len(app_db.list_company_rows())
    c = company_link.link_etc_postings(lookup=fake_lookup(rows_for("에스케이온주식회사", "520600")))
    assert c["linked"] == 1 and c["created"] == 0 and link_of(v4) == skon and len(app_db.list_company_rows()) == before, c
    print("4. 번호 있는 사이트로 이미 들어온 같은 회사는 번호 앞 6자리+사업장명으로 찾아 새 행 없이 그 행에 연결")

    # 5. 후보가 여럿이거나 없으면 연결하지 않고, 호출 실패는 failed로 세며 연결하지 않는다
    v5 = post("여럿회사__a", "가나다")
    amb = rows_for("가나다 서울", "111111", months=2) + rows_for("가나다 부산", "222222", months=2, seq0=2000)
    v6 = post("없는회사__a", "없는이름")
    v7 = post("실패회사__a", "실패이름")
    c = company_link.link_etc_postings(lookup=fake_lookup(amb))
    assert c == {"linked": 0, "created": 0, "unmatched": 3, "failed": 0} and link_of(v5) is None and link_of(v6) is None, c
    c = company_link.link_etc_postings(lookup=fake_lookup([], fail_on="getBassInfoSearchV2"))
    assert c == {"linked": 0, "created": 0, "unmatched": 0, "failed": 3} and link_of(v7) is None, c
    print("5. 여럿·없음은 연결 안 함(unmatched), 호출 실패는 failed로 세고 연결 안 함(다음 실행에서 다시 시도)")

    # 6. 번호를 받는 사이트(원티드 등)의 공고는 건드리지 않는다
    v8 = post("원티드회사__a", "가나다라", url="https://www.wanted.co.kr/wd/1")
    c = company_link.link_etc_postings(lookup=fake_lookup(rows_for("가나다라", "333333")))
    assert link_of(v8) is None and c["created"] == 0, c
    print("6. 원티드·리멤버·점핏 공고는 이 함수가 건드리지 않는다")

    # 7. 같은 마스킹 번호를 쓰는 다른 사업장의 행이 이미 있으면 새 행을 만들지 않는다(business_no는 유일)
    app_db.upsert_company_info("444444****", "etc", "u", None, None, company_name="다른사업장")
    v9 = post("충돌회사__a", "충돌이름")
    c = company_link.link_etc_postings(lookup=fake_lookup(rows_for("충돌이름", "444444")))
    assert link_of(v9) is None and c["created"] == 0, c
    print("7. 같은 마스킹 번호를 쓰는 다른 사업장 행이 있으면 새 행을 만들지 않고 연결하지 않는다")

    # 8. 이미 연결된 공고는 다시 처리하지 않는다
    api = FakeApi([])
    before_links = [link_of(v) for v in (v1, v2, v3, v4)]
    company_link.link_etc_postings(lookup=lambda names: nps.lookup_names(names, None, call=api))
    assert [link_of(v) for v in (v1, v2, v3, v4)] == before_links
    print("8. 이미 연결된 공고는 다시 처리하지 않는다")

    # 9. 이름이 겹치는 행이 둘 이상이면 연결하지 않고 조회도 하지 않는다
    app_db.upsert_company_info("7777770001", "wanted", "u", None, None, company_name="겹침회사")
    app_db.upsert_company_info("7777770002", "remember", "u", None, None, company_name="겹침회사")
    v10 = post("겹침회사__a", "겹침회사")
    asked = []
    api = FakeApi([])

    def lookup(names):
        asked.append(names)
        return nps.lookup_names(names, None, call=api)

    company_link.link_etc_postings(lookup=lookup)
    assert link_of(v10) is None and not any("겹침회사" in n for names in asked for n in names), asked
    print("9. 이름이 겹치는 행이 여럿이면 연결하지 않고(unmatched) 조회도 하지 않는다")


with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    settings.companies_dir.mkdir(parents=True, exist_ok=True)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    main()

print("company_link self-check 통과")
