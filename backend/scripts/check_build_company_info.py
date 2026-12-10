"""build_company_info·swap_company_info 점검 — 가짜 agy·사이트·CSV와 임시 폴더만 쓰고 네트워크는 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_build_company_info`
"""
import asyncio
import json
import pathlib
import shutil
import sqlite3
import tempfile

import httpx

import storage
from config import settings
from models import CompanyFrontmatter
from scripts import build_company_info as build
from scripts import fill_company_info as fill
from scripts import swap_company_info as swap
from scripts.check_nps_csv import write_csv
from services import app_db, nps_csv
from services.scraper import common

OLD_DDL = """CREATE TABLE company_info (id INTEGER PRIMARY KEY, source TEXT, source_url TEXT, source_company_id TEXT,
    company_name TEXT, display_name TEXT, employee_count TEXT, revenue_won INTEGER, revenue_as_of TEXT,
    listing_status TEXT, funding_stage TEXT, funding_total TEXT, company_payload TEXT, posting_company_payload TEXT,
    collected_at TEXT)"""
REMEMBER, WANTED = "https://career.rememberapp.co.kr/job/posting/", "https://www.wanted.co.kr/wd/"


def number(nine: str) -> str:
    return next(nine + str(i) for i in range(10) if build.valid_number(nine + str(i)))


def add(slug, company, url, day):
    storage.write_company(slug, CompanyFrontmatter(company_name=company, display_name=company, job_title="직무",
                                                   source_url=url, created_at=day), "| 임직원 수 | 몰라 |")
    storage.write_raw_text(slug, "원문 " + slug)
    app_db.record_raw_version(slug, "원문 " + slug)


def link(slug):
    return app_db.latest_raw_version(slug)["company_info_id"]


def row(slug):
    return app_db.get_company_row(link(slug))


def main(data: pathlib.Path, target: pathlib.Path):
    assert build.group_of("2026-06-27", "wanted") == 5 and build.group_of("2026-06-28T01:00", "wanted") == 3
    assert [build.group_of("2026-11-16", s) for s in ("remember", "wanted", "etc")] == [1, 2, 5]
    assert build.group_of("2026-11-15", "remember") == 4
    assert build.valid_number("1208801280") and not build.valid_number("1208801281")
    print("1. 묶음 나누기와 사업자번호 검증 숫자")

    SAVED, NEW, OTHER, SITE_NO = number("111111111"), number("222222222"), number("333333333"), number("123123123")
    add("a1", "저장회사", REMEMBER + "1", "2026-11-20")
    add("b1", "새회사", WANTED + "2", "2026-11-20")
    add("c1", "틀린답", WANTED + "3", "2026-11-20")
    add("d1", "저장회사", WANTED + "4", "2026-11-20")
    with sqlite3.connect(app_db.DB_PATH) as conn:
        conn.execute("DROP TABLE company_info")
        conn.execute(OLD_DDL)
        conn.execute("INSERT INTO company_info (id, source, source_url, company_name, company_payload, collected_at) "
                     "VALUES (7, 'remember', 'u', '저장회사', ?, '2026-11-20')", (json.dumps({"businessCode": SAVED}),))
        conn.execute("UPDATE posting_raw_versions SET company_info_id = 7 WHERE slug = 'a1'")
    shutil.copytree(data, target)                    # 교체 대상: 사본을 만들 때의 상태
    build.prepare()
    assert link("a1") is None and app_db.list_company_rows() == []

    asked = []
    answers = {"새회사": NEW, "틀린답": OTHER}

    def agy(company):
        asked.append(company["names"][0])
        return {"business_no": answers[company["names"][0]], "matched_name": company["names"][0], "note": ""}

    assert asyncio.run(build.run(1, False, set(), agy)) == 0
    assert row("a1")["business_no"] == SAVED and row("a1")["nps_data"] and asked == []
    assert storage.read_company("a1").frontmatter.pension
    print("2. 저장된 번호가 있으면 검색 없이 행을 만들고 공고·파일에 반영")

    assert asyncio.run(build.run(2, False, set(), agy)) == 0
    assert row("b1")["business_no"] == NEW and link("d1") == link("a1") and sorted(asked) == ["새회사", "틀린답"]
    assert link("c1") is None and app_db.get_company_row(business_no=OTHER) is None
    asked.clear()
    assert asyncio.run(build.run(2, False, set(), agy)) == 0 and asked == [] and link("c1") is None
    print("3. agy 답은 국민연금과 맞을 때만 받고, 이미 만든 회사는 이름으로 잇고, 다시 돌려도 다시 묻지 않는다")

    page = {"props": {"pageProps": {"initialData": {"position": "직무", "company": {
        "company_id": 1, "company_name": "틀린답", "registration_number": SITE_NO}}}}}
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(page, ensure_ascii=False)}</script>'
    fill._TRANSPORT = httpx.MockTransport(lambda request: httpx.Response(200, text=html))
    assert asyncio.run(build.run(2, True, set(), agy)) == 0
    assert row("c1")["business_no"] == SITE_NO and row("c1")["nps_data"]
    print("4. 남은 곳은 --site를 줬을 때만 공고 페이지에서 번호를 받는다")

    build.NOT_ALIAS = {SAVED: {"딴법인"}}
    app_db.link_raw_version(app_db.record_raw_version("a1", "원문 a1"), link("a1"), ["딴법인", "저장서비스"])
    build.drop_aliases(link("a1"))
    names = row("a1")["display_name"].split(app_db.ALIAS_SEP)
    assert "저장서비스" in names and "딴법인" not in names, names

    with sqlite3.connect(target / "app.db") as conn:      # 사본 이후 대상에서 원문이 바뀐 공고
        conn.execute("INSERT INTO posting_raw_versions (slug, collected_at, content_hash, raw_text) "
                     "VALUES ('b1', 'x', 'changed', 'x')")
    before = (target / "app.db").read_bytes()
    assert swap.swap(data, target, False) == 0 and (target / "app.db").read_bytes() == before
    assert swap.swap(data, target, True) == 0
    assert link("a1") and link("b1") is None and row("c1")["business_no"] == SITE_NO
    assert storage.read_company("c1").frontmatter.pension and list(target.glob("app.db.before-swap-*"))
    print("5. 교체: 미리보기는 안 바꾸고, 적용하면 표·연결·파일을 옮기며 원문이 바뀐 공고는 뺀다")


with tempfile.TemporaryDirectory() as tmp:
    data = pathlib.Path(tmp) / "copy"
    (data / "nps").mkdir(parents=True)
    (data / "companies").mkdir()
    (data / "IS_COPY").touch()
    write_csv(data / "nps" / "nps_202611.csv", "2026-11", [
        ("(주)저장회사", "111111", 5, 0, 0), ("(주)새회사", "222222", 42, 1, 0), ("(주)틀린답", "123123", 9, 0, 0)])
    settings.data_dir = data
    app_db.DB_PATH = data / "app.db"
    app_db.init_db()
    fill.DELAY_SECONDS = (0, 0)

    async def public(host):
        return "93.184.216.34"

    common._resolve_public_address = public
    main(data, pathlib.Path(tmp) / "target")
    nps_csv.load_index = build._load_index

print("build_company_info self-check 통과")
