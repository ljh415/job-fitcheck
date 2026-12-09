"""company_info 이전 스크립트 점검 — 가짜 옛 DB를 임시로 만들어 쓰고 네트워크는 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_migrate_company_info`
"""
import json
import sqlite3
import tempfile
from pathlib import Path

from scripts import migrate_company_info as m
from services import nps

OLD_DDL = """
CREATE TABLE company_info (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, source_company_id TEXT NOT NULL,
    company_name TEXT, display_name TEXT, source_url TEXT NOT NULL, collected_at TEXT NOT NULL,
    company_payload TEXT, posting_company_payload TEXT, employee_count TEXT, revenue_won INTEGER,
    revenue_as_of TEXT, listing_status TEXT, funding_stage TEXT, funding_total TEXT,
    UNIQUE (source, source_company_id));
CREATE TABLE posting_raw_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, collected_at TEXT NOT NULL,
    content_hash TEXT NOT NULL, raw_text TEXT NOT NULL, company_info_id INTEGER);
"""


def fake_nps_data(members: int) -> dict:
    return {"workplace_rows": [{"wkplNm": "주식회사에이"}], "detail": {"202610": {"jnngpCnt": members}},
            "period": {"202610": {"nwAcqzrCnt": 3, "lssJnngpCnt": 1}}}


calls = []


def fake_lookup(names, number):
    """가짜 국민연금 조회: 1111111111만 확정(54명), 나머지는 없음. 호출 기록을 남긴다."""
    calls.append(number)
    if number == "1111111111":
        return {"status": "matched", "nps_data": fake_nps_data(54)}
    return {"status": "none", "nps_data": None}


def make_db(path: Path, companies: Path):
    conn = sqlite3.connect(path)
    conn.executescript(OLD_DDL)

    def ci(source, cid, name, alias, collected, payload, posting, **vals):
        cols = ["source", "source_company_id", "company_name", "display_name", "source_url", "collected_at",
                "company_payload", "posting_company_payload", *vals]
        conn.execute(f"INSERT INTO company_info ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     (source, cid, name, alias, f"https://{source}/{cid}", collected,
                      json.dumps(payload), json.dumps(posting) if posting else None, *vals.values()))

    # 1·2: 같은 번호의 리멤버 행 둘(합침 대상), 3: 원티드(번호 없음, 다시 받아야 함), 4: 점핏, 5: 옛 etc 행
    ci("remember", "1", "에이", "A사", "2026-01-01", {"businessCode": "111-11-11111"}, None,
       employee_count="10명", revenue_won=100, revenue_as_of="2025")
    ci("remember", "2", "에이2", "A2", "2026-02-01", {"businessCode": "1111111111"}, None, employee_count="20명")
    ci("wanted", "3", "비", None, "2026-01-05", {"w": 1}, None, listing_status="비상장")
    ci("jumpit", "4", "씨", None, "2026-01-06", {"j": 1}, {"serialNumber": "3333333333"})
    ci("etc", "5", "디", None, "2026-01-07", {}, None)
    for slug, cid in (("a-1", 1), ("a-2", 2), ("b-1", 3), ("c-1", 4), ("d-1", 5), ("e-1", None)):
        conn.execute("INSERT INTO posting_raw_versions (slug, collected_at, content_hash, raw_text, company_info_id)"
                     " VALUES (?, 't', 'h', 'r', ?)", (slug, cid))
    conn.commit()
    conn.close()
    (companies / "b-1.md").write_text("---\nsource_url: https://wanted/wd/1\n---\n본문", encoding="utf-8")


def tables_of(db):
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    return c.execute("PRAGMA table_info(company_info)").fetchall()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        db, companies = tmp / "app.db", tmp / "companies"
        companies.mkdir()
        make_db(db, companies)

        def tables():
            c = sqlite3.connect(db)
            c.row_factory = sqlite3.Row
            return c

        # 1. 원티드 번호를 못 얻으면 미리보기도 실패 코드, --apply는 거부하고 DB를 바꾸지 않는다
        assert m.run(db, companies, False, lambda url: None, fake_lookup) == 1
        assert m.run(db, companies, True, lambda url: None, fake_lookup) == 1 and not calls  # 번호 실패면 국민연금 조회도 안 한다
        assert "business_no" not in {r["name"] for r in tables().execute("PRAGMA table_info(company_info)")}
        assert not list(tmp.glob("app.db.before-*"))

        # 2. 번호를 얻으면 실행된다
        fetch = lambda url: {"registration_number": "222-22-22222"} if url == "https://wanted/wd/1" else None
        rows = m.decide_numbers(tables(), companies, fetch)
        assert [i["action"] for i in rows] == ["keep", "merge", "keep", "keep", "drop"], rows
        cache = tmp / "nps-cache.json"
        assert m.run(db, companies, True, fetch, fake_lookup, cache) == 0
        assert len(list(tmp.glob("app.db.before-*"))) == 1 and sorted(calls) == ["1111111111", "2222222222", "3333333333"], calls

        conn = tables()
        got = {r["business_no"]: dict(r) for r in conn.execute("SELECT * FROM company_info")}
        assert set(got) == {"1111111111", "2222222222", "3333333333"}, set(got)
        a = got["1111111111"]
        assert a["id"] == 1 and a["company_name"] == "에이"
        # 국민연금이 베이스: 사이트 인원(10명·20명)이 아니라 국민연금 54명, 사업장명은 별칭에 추가, 원본이 nps_data에 있다
        assert a["employee_count"] == "54명 (국민연금 기준 2026-10)" and json.loads(a["nps_data"])["detail"]["202610"]["jnngpCnt"] == 54, a
        assert a["revenue_won"] == 100 and a["display_name"] == "A사|A2|에이2|주식회사에이", a  # 국민연금에 없는 값은 사이트 값 유지, 별칭 합침
        assert list(json.loads(a["source_data"])) == ["remember"]
        w = json.loads(got["2222222222"]["source_data"])["wanted"]
        assert w["posting_company_payload"]["registration_number"] == "222-22-22222" and w["company_payload"] == {"w": 1}
        assert got["2222222222"]["listing_status"] == "비상장" and got["2222222222"]["nps_data"] is None  # 조회 안 된 회사는 사이트 값
        links = {r["slug"]: r["company_info_id"] for r in conn.execute("SELECT slug, company_info_id FROM posting_raw_versions")}
        assert links == {"a-1": 1, "a-2": 1, "b-1": 3, "c-1": 4, "d-1": None, "e-1": None}, links

        # 3. 새 구조가 된 DB엔 아무것도 안 한다
        assert m.run(db, companies, True, fetch, fake_lookup) == 0
        assert len(list(tmp.glob("app.db.before-*"))) == 1
    # 4. 국민연금 조회가 호출 실패(NpsError)하면 DB를 바꾸지 않고 멈추고, 캐시가 있으면 이미 조회한 회사는 다시 호출하지 않는다
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        db, companies = tmp / "app.db", tmp / "companies"
        companies.mkdir()
        make_db(db, companies)
        fetch = lambda url: {"registration_number": "222-22-22222"}

        def failing(names, number):
            if number != "1111111111":
                raise nps.NpsError("가짜 호출 실패")
            return fake_lookup(names, number)

        cache = tmp / "nps-cache.json"
        calls.clear()
        assert m.run(db, companies, True, fetch, failing, cache) == 1
        assert "business_no" not in {r["name"] for r in tables_of(db)} and not list(tmp.glob("app.db.before-*"))
        assert list(json.loads(cache.read_text(encoding="utf-8"))) == ["1111111111"]  # 성공한 것만 캐시에
        calls.clear()
        assert m.run(db, companies, True, fetch, fake_lookup, cache) == 0 and "1111111111" not in calls, calls
    print("check_migrate_company_info: 모두 통과")


if __name__ == "__main__":
    main()
