"""fill_company_info 점검 — 가짜 사이트 응답·가짜 CSV와 임시 폴더·DB만 쓰고 네트워크는 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_fill_company_info`
"""
import asyncio
import json
import pathlib
import tempfile

import httpx

import storage
from config import settings
from models import CompanyFrontmatter
from scripts import fill_company_info as fill
from scripts.check_nps_csv import write_csv
from services import app_db, nps
from services.scraper import common

seen: list[str] = []
SITE: dict[str, tuple[int, str]] = {}


def wanted_page(name, number):
    data = {"props": {"pageProps": {"initialData": {"position": "직무", "company": {
        "company_id": 1, "company_name": name, "registration_number": number}}}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data, ensure_ascii=False)}</script>'


def handler(request):
    url = f"https://{request.headers['host']}{request.url.path}"
    seen.append(url)
    code, body = SITE.get(url, (404, ""))
    return httpx.Response(code, text=body)


def add(slug, company, url, status=200, body=""):
    storage.write_company(slug, CompanyFrontmatter(company_name=company, display_name=company, job_title="직무", source_url=url),
                          "| 임직원 수 | 몰라 |")
    storage.write_raw_text(slug, "원문 " + slug)
    if url:
        SITE[url] = (status, body)


def status(slug):
    return fill.last_status().get(slug)


def link(slug):
    row = app_db.latest_raw_version(slug)
    return row and row["company_info_id"]


def run(limit=50, retry=(), accept=()):
    seen.clear()
    return asyncio.run(fill.run(limit, set(retry), set(accept)))


def main():
    W = "https://www.wanted.co.kr/wd/"
    saved = app_db.upsert_company_info("1111111112", "wanted", "u", None, None, company_name="저장회사")
    add("a1", "저장회사", W + "1")
    add("b1", "새회사", W + "2", body=wanted_page("주식회사 새회사", "223-45-67890"))
    add("b2", "새회사", W + "3")
    add("c1", "딴이름", W + "4", body=wanted_page("전혀다른곳", "5555566666"))
    add("d1", "없어진곳", W + "5", status=404)
    add("e1", "자리표시", W + "6", body=wanted_page("자리표시", "1234567890"))
    add("f1", "사내채용", "https://careers.example.com/1")

    assert asyncio.run(fill.run(50, set(), set(), "local")) == 0 and seen == [] and link("a1") == saved and status("f1") == "unmatched" and status("b1") is None, seen
    assert run() == 0
    assert link("a1") == saved and not any(u.endswith("/wd/1") for u in seen), seen
    print("1. 저장된 회사의 공고는 접속 없이 연결")
    assert link("b1") and link("b1") == link("b2") and sum(u.endswith(("/wd/2", "/wd/3")) for u in seen) == 1, seen
    assert storage.read_company("b1").frontmatter.pension and "42명" in storage.read_company("b1").body
    print("2. 새 회사는 한 번만 접속해 번호로 저장하고 같은 회사 공고를 함께 연결, 공고 파일에 국민연금 값")
    assert status("c1") == "mismatch" and link("c1") is None and (fill.work_dir() / "pages").exists()
    assert app_db.get_company_row(business_no="5555566666") is None
    print("3. 페이지의 회사 이름이 다르면 저장·연결하지 않고 보류")
    assert status("d1") == "linked" and app_db.get_company_row(link("d1"))["business_no"] == "999999****"
    assert app_db.get_company_row(business_no="1234567890") is None and status("e1") == "unmatched"
    assert status("f1") == "unmatched"
    print("4. 404는 이름으로 찾고, 자리표시 번호는 쓰지 않으며, 못 찾으면 목록에 남긴다")

    run(retry={"mismatch"}, accept={"c1"})
    assert link("c1") and app_db.get_company_row(business_no="5555566666")
    assert run() == 0 and seen == []
    print("5. 확인한 것만 --accept로 연결하고, 끝난 공고는 다시 요청하지 않는다")

    for i in range(4):
        add(f"g{i}", f"장애회사{i}", W + f"7{i}", status=500)
    assert run() == 1 and len(seen) == 3 and status("g0") == "retry" and status("g3") is None, seen
    print("6. 3곳 연속 실패하면 멈춘다")

    for i in range(4):
        SITE[W + f"7{i}"] = (429, "") if i == 1 else (200, wanted_page(f"장애회사{i}", f"700000000{i}"))
    assert run(retry={"retry"}) == 1 and len(seen) == 2, seen
    assert link("g0") and status("g1") == "blocked" and status("g2") == "retry"
    SITE[W + "71"] = (200, wanted_page("장애회사1", "7000000001"))
    assert run(retry={"retry"}) == 0 and all(link(f"g{i}") for i in range(4))
    print("7. 429가 오면 즉시 멈추고, 이어서 돌리면 남은 것만 처리한다")

    # 리멤버는 기업 페이지 오류를 수집 함수가 삼키므로 응답 코드로 차단을 알아야 한다
    posting = {"props": {"pageProps": {"dehydratedState": {"queries": [{"state": {"data": {"data": {
        "title": "직무", "organization": {"name": "막힌곳", "companyId": 77}}}}}]}}}}
    original = fill.remember._remember_company_id
    fill.remember._remember_company_id = lambda html: 77
    add("h1", "막힌곳", "https://career.rememberapp.co.kr/job/posting/1",
        body=f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(posting, ensure_ascii=False)}</script>')
    SITE["https://career.rememberapp.co.kr/job/company/77"] = (403, "")
    assert run() == 1 and status("h1") == "blocked", (seen, status("h1"))
    fill.remember._remember_company_id = original
    print("8. 리멤버 기업 페이지의 403도 차단으로 보고 멈춘다")

    key, settings.data_go_kr_api_key = settings.data_go_kr_api_key, "fake"
    calls = []

    def nothing(names, number):
        calls.append(number)
        return {"status": "none", "nps_data": None}

    def broken(names, number):
        raise nps.NpsError("가짜 호출 실패")

    total = len([r for r in app_db.list_company_rows()])
    assert fill.months(100, lookup=broken, wait=lambda s: None) == 1
    assert fill.months(100, lookup=nothing, wait=lambda s: None) == 0 and len(calls) == total, (len(calls), total)
    calls.clear()
    assert fill.months(100, lookup=nothing, wait=lambda s: None) == 0 and calls == []
    settings.data_go_kr_api_key = key
    print("9. 12개월: API 호출 실패는 3곳에서 멈추고, 못 찾은 회사는 멈추지 않으며 다음에 다시 부르지 않는다")


with tempfile.TemporaryDirectory() as tmp:
    data = pathlib.Path(tmp)
    try:
        fill.use_data_dir(data)
        raise AssertionError("IS_COPY 없이 실행됨")
    except SystemExit:
        pass
    (data / "IS_COPY").touch()
    (data / "nps").mkdir()
    (data / "companies").mkdir()
    write_csv(data / "nps" / "nps_202611.csv", "2026-11", [
        ("주식회사새회사", "223456", 42, 1, 0), ("(주)없어진곳", "999999", 7, 0, 0), ("(주)저장회사", "111111", 5, 0, 0)])
    settings.data_dir = data
    app_db.DB_PATH = data / "app.db"
    app_db.init_db()
    fill.use_data_dir(data)
    fill.DELAY_SECONDS = (0, 0)
    fill._TRANSPORT = httpx.MockTransport(handler)

    async def public(host):
        return "93.184.216.34"

    common._resolve_public_address = public
    main()

print("fill_company_info self-check 통과")
