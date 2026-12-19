"""평가 전에 국민연금 값 넣기와 등록 때 etc 연결 점검 — 가짜 LLM·CSV와 임시 폴더·DB만 쓰고 네트워크는 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_pension_before_eval`
"""
import asyncio
import pathlib
import tempfile

import storage
from config import settings
from routers import companies
from scripts.check_nps_csv import write_csv
from services import app_db, company_link, nps_csv, nps_fill

CSV_ROWS = [("주식회사마키나락스", "441860", 190, 5, 1), ("주식회사새회사", "123456", 42, 2, 0),
            ("가나다", "111111", 3, 0, 0), ("(주)가나다", "222222", 4, 0, 0)]
seen = {}
registered = []


class FakeLLM:
    def __init__(self, name):
        self.name = name

    async def extract_structured(self, **kw):
        return {"company_name": self.name, "display_name": self.name, "job_title": "엔지니어", "employee_count": "AI 추정"}

    async def complete(self, system, user, **kw):
        seen["body_input"] = user
        return "## 1. 회사\n| 임직원 수 | 몰라 |"


async def fake_eval(snap, profile, company_data, raw, **kw):
    seen["eval"] = company_data.get("employee_count")
    return {}, ""


async def register(name, url="https://career.example.com/1", **kw):
    llm = FakeLLM(name)
    companies.high_from_snapshot = companies.light_from_snapshot = lambda snap: (llm, "m")
    seen.clear()
    registered.clear()
    return await companies._process_company("원문 " + name + str(kw), "url", url, **kw)


def link_of(slug):
    return app_db.latest_raw_version(slug)["company_info_id"]


async def main():
    nps_dir = settings.data_dir / "nps"
    nps_dir.mkdir(parents=True)
    write_csv(nps_dir / "nps_202611.csv", "2026-11", CSV_ROWS)
    settings.candidate_profile_path.write_text("---\n---\n프로필", encoding="utf-8")

    # 1. 이름 검색: 한 곳이면 matched, 여러 곳이면 ambiguous, 없으면 none
    path = nps_dir / "nps_202611.csv"
    assert nps_csv.lookup_by_names(path, ["새회사"])["status"] == "matched"
    assert nps_csv.lookup_by_names(path, ["가나다"])["status"] == "ambiguous"
    assert nps_csv.lookup_by_names(path, ["없는곳", None])["status"] == "none"
    assert nps_csv.lookup_by_names(path, ["가나다", "새회사"])["status"] == "matched"
    print("1. CSV 이름 검색: 한 곳만 확정, 여러 곳·없음은 확정 안 함")

    # 2. etc 새 회사: 평가·본문 입력에 CSV 값, 저장 때 행 생성·연결, 12개월 채우기 호출, 파일·응답 치환
    record = await register("새회사")
    assert seen["eval"] == "42명 (국민연금 기준 2026-11)" and "42명" in seen["body_input"], seen
    cid = link_of(record.slug)
    assert app_db.get_company_row(cid)["business_no"] == "123456****" and registered == [cid], registered
    assert record.frontmatter.pension and "| 임직원 수 | 42명" in record.body, record
    assert seen["jp"] == "새회사", seen  # 이을 기존 행이 없으면 공고 이름으로 조회
    print("2. etc 새 회사: 평가·본문에 CSV 값, 행 생성·연결, 12개월 채우기 호출, 파일 치환")

    # 3. etc 같은 회사의 다음 공고: DB 값, 새 행 없음
    before = len(app_db.list_company_rows())
    record = await register("(주)새회사", url="https://career.example.com/2", job_title_override="다른직무")
    assert seen["eval"].startswith("42명") and link_of(record.slug) == cid and registered == [cid], (seen, registered)
    assert len(app_db.list_company_rows()) == before and record.frontmatter.pension
    assert seen["jp"] == "주식회사새회사", seen  # 이어진 행의 정식명으로 잡플래닛 조회
    assert record.frontmatter.company_name == "주식회사새회사" and record.frontmatter.display_name == "(주)새회사", record.frontmatter
    print("3. etc 기존 회사: DB 값을 쓰고 그 행에 연결, 잡플래닛 조회·저장 회사명은 정식명")

    # 4. etc 재분석: 전에 연결된 행의 값(이름이 달라져도)
    record = await register("영문이름", existing_slug=record.slug)
    assert seen["eval"].startswith("42명") and link_of(record.slug) == cid and seen["jp"] == "주식회사새회사", seen
    print("4. etc 재분석: 전에 연결된 행의 값을 쓰고 연결 유지")

    # 5. etc에서 여러 곳이면 넣지도 잇지도 않는다
    record = await register("가나다")
    assert seen["eval"] == "AI 추정" and link_of(record.slug) is None and not registered and seen["jp"] == "가나다", (seen, registered)
    print("5. 같은 이름이 여러 곳이면 원래 값 그대로, 연결 안 함")

    # 6. 번호 있는 새 회사: CSV 값이 평가에 들어가고, LLM이 실패하면 회사 행이 남지 않는다
    info = {"business_no": "4418601234", "source": "wanted", "source_url": "u", "company_payload": None,
            "posting_company_payload": None, "company_name": "마키나락스"}

    async def boom(*a, **kw):
        raise RuntimeError("LLM 실패")

    companies.company_analysis.evaluate_fit_structured = boom
    try:
        await register("마키나락스", url="https://www.wanted.co.kr/wd/1", company_info=info)
    except RuntimeError:
        pass
    assert "190명" in seen["body_input"] and app_db.get_company_row(business_no="4418601234") is None, seen
    companies.company_analysis.evaluate_fit_structured = fake_eval
    record = await register("마키나락스", url="https://www.wanted.co.kr/wd/1", company_info=info)
    assert seen["eval"].startswith("190명") and registered == [link_of(record.slug)], (seen, registered)
    print("6. 번호 있는 새 회사: CSV 값이 평가에 들어가고, 평가 실패 때는 회사 행이 남지 않는다")

    # 7. 번호 있는 새 회사는 CSV를 평가 전에 한 번만 읽고, 그 결과를 저장한다(못 찾은 경우도 다시 읽지 않는다)
    reads, original = [], nps_csv.load_index
    nps_csv.load_index = lambda *a, **kw: reads.append(a) or original(*a, **kw)
    nps_fill.on_registered, nps_fill.fill_months = real_registered, lambda row, **kw: None
    try:
        for name, number, found in (("새회사", "1234565555", True), ("없는회사", "7777775555", False)):
            reads.clear()
            record = await register(name, url="https://www.wanted.co.kr/wd/2", company_info={**info, "business_no": number, "company_name": name})
            await asyncio.gather(*list(nps_fill._tasks))
            row = app_db.get_company_row(link_of(record.slug))
            assert len(reads) == 1 and bool(row["nps_data"]) == found, (name, len(reads), row["nps_data"])
    finally:
        nps_csv.load_index, nps_fill.on_registered = original, fake_registered
    print("7. 번호 있는 새 회사는 CSV를 한 번만 읽고 그 결과를 저장한다")


async def fake_registered(company_info_id, csv_result=None):
    registered.append(company_info_id)


async def fake_jobplanet(*a, **kw):
    seen["jp"] = a[0]
    return type("J", (), {"score": None, "review_count": None, "source": "가짜"})()


async def fake_notify(*a, **kw):
    return None


with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    settings.companies_dir.mkdir(parents=True, exist_ok=True)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    real_registered = nps_fill.on_registered
    nps_fill.on_registered = fake_registered
    companies.company_analysis.evaluate_fit_structured = fake_eval
    companies.fetch_jobplanet_score = fake_jobplanet
    companies.send_notification = fake_notify
    companies.trigger_reindex_background = lambda: None
    companies.capture_snapshot = lambda: type("S", (), {"provider_name": "claude", "reasoning_effort": None})()
    asyncio.run(main())

print("pension_before_eval self-check 통과")
