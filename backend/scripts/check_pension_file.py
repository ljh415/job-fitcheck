"""공고 파일 국민연금 치환(services/pension_file.py) 점검 — 가짜 국민연금 값과 임시 폴더·DB만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_pension_file`
"""
import asyncio
import csv
import os
import pathlib
import tempfile

import storage
from config import settings
from models import CompanyFrontmatter
from scripts.check_nps import FakeApi, rows_for
from routers import companies as companies_router
from services import app_db, company_link, nps, nps_csv, nps_fill, pension_file

BODY = """# 회사

## 2. 회사 규모 / 안정성

| 항목 | 내용 |
|------|------|
| 임직원 수 | 60명 (2026.09 기준) |
| 투자 단계 | 시리즈A |

> 📝 임직원은 60명입니다.

## 3. 공고 내용
- 임직원 할인 제도
"""


def post(slug, name, bno=None, employee="60명 (2026.09 기준)", body=BODY):
    """공고 파일을 만들고, bno가 있으면 그 번호의 회사 행에 연결한 원문 버전을 기록한다."""
    storage.write_company(slug, CompanyFrontmatter(company_name=name, employee_count=employee, status="지원", source_url="https://x/1", fit_score=70), body)
    ci = app_db.upsert_company_info(bno, "wanted", "u", None, None, company_name=name) if bno else None
    app_db.record_raw_version(slug, "원문 " + slug, ci)
    return ci


def with_pension(ci, name, prefix, members=68, months=14, first_ym=202610):
    data = nps.lookup(name, prefix + "0000", call=FakeApi(rows_for(name, prefix, first_ym=first_ym, months=months), members=lambda r: members))["nps_data"]
    app_db.set_nps_data(ci, data, nps.employee_count_text(data))
    return data


def main():
    # 1. 치환: 머리말 employee_count·pension, 본문 임직원 줄만 바뀌고 나머지는 그대로
    ci = post("가__a", "가나다", "1111111111")
    with_pension(ci, "가나다", "111111")
    before = storage.read_company("가__a")
    assert pension_file.apply("가__a") == "updated"
    after = storage.read_company("가__a")
    assert after.frontmatter.employee_count == "68명 (국민연금 기준 2026-10)"
    p = after.frontmatter.pension
    assert p["source"] == "국민연금" and p["base_month"] == "202610" and len(p["months"]) == 12 and p["months"][0] == {"ym": "202610", "members": 68, "acquired": 3, "lost": 1}, p
    assert "months_status" not in p and p["workplace"] == "가나다" and p["workplace_count"] == 1, p
    assert "| 임직원 수 | 68명 (국민연금 기준 2026-10) |" in after.body and "60명 (2026.09 기준)" not in after.body
    assert after.body.replace("68명 (국민연금 기준 2026-10)", "60명 (2026.09 기준)") == before.body, "임직원 줄 밖의 본문이 바뀜"
    assert "> 📝 임직원은 60명입니다." in after.body and "- 임직원 할인 제도" in after.body
    other = after.frontmatter.model_dump(exclude={"employee_count", "pension"})
    assert other == before.frontmatter.model_dump(exclude={"employee_count", "pension"})
    print("1. 머리말 employee_count·pension과 본문 임직원 표 줄만 바뀌고, 다른 머리말·본문(분석 문장 포함)은 그대로")

    # 2. updated_at 유지, 다시 돌리면 파일을 쓰지 않는다(수정 시각·내용 동일)
    assert after.frontmatter.updated_at == before.frontmatter.updated_at and after.frontmatter.created_at == before.frontmatter.created_at
    path = settings.companies_dir / "가__a.md"
    mtime = os.stat(path).st_mtime_ns
    assert pension_file.apply("가__a") == "unchanged" and os.stat(path).st_mtime_ns == mtime
    print("2. updated_at·created_at은 그대로이고, 같은 값이면 다시 쓰지 않는다")

    # 3. 값이 바뀌면(새 달) 다시 치환, 마커는 머리말에 들어간다
    data = app_db.get_company_row(ci)["nps_data"]
    data["months_status"] = nps_fill.API_LIMITED
    app_db.set_nps_data(ci, data, None)
    assert pension_file.apply("가__a") == "updated"
    assert storage.read_company("가__a").frontmatter.pension["months_status"] == "api_limited"
    print("3. 값이 달라지면 다시 치환하고 마커(months_status)도 머리말에 들어간다")

    # 3-1. DB에 12개월보다 많이 쌓여도 파일에는 최근 12개월만
    data["detail"]["202401"], data["period"]["202401"] = data["detail"]["202610"], data["period"]["202610"]
    app_db.set_nps_data(ci, data, None)
    assert len(nps.monthly(app_db.get_company_row(ci)["nps_data"])) == 13
    assert pension_file.apply("가__a") == "unchanged"
    p = storage.read_company("가__a").frontmatter.pension
    assert len(p["months"]) == 12 and p["base_month"] == "202610" and p["months"][-1]["ym"] != "202401"
    print("3-1. DB에 13개월이 쌓여도 파일에는 최근 12개월만 들어간다")

    # 4. 연결 없음·국민연금 값 없음·파일 없음은 건드리지 않는다
    post("나__a", "나나", None)
    post("다__a", "다다", "2222222222")
    for slug in ("나__a", "다__a"):
        raw = (settings.companies_dir / f"{slug}.md").read_bytes()
        assert pension_file.apply(slug) == "no_pension" and (settings.companies_dir / f"{slug}.md").read_bytes() == raw
    assert pension_file.apply("없는공고") == "no_file"
    print("4. 연결 없음·국민연금 값 없음은 파일 그대로(no_pension), 파일 없음은 no_file")

    # 5. 본문에 임직원 표 줄이 없으면 머리말만 바뀐다
    ci5 = post("라__a", "라라", "5555555555", body="# 본문\n임직원 이야기\n")
    with_pension(ci5, "라라", "555555", members=30)
    assert pension_file.apply("라__a") == "updated"
    r5 = storage.read_company("라__a")
    assert r5.body.strip() == "# 본문\n임직원 이야기" and r5.frontmatter.employee_count.startswith("30명")
    print("5. 본문에 임직원 표 줄이 없으면 본문은 그대로, 머리말만 바뀐다")

    # 5-1. 라벨이 굵은 표 줄·목록 줄도 숫자를 바꾸고, 목록 줄 뒤의 설명은 둔다
    old = "| **임직원 수** | 1,001-10,000명 |\n- **임직원 수**: 1,001명 ~ 10,000명 (중견 기업)\n- **임직원 수** : 40명\n- **임직원 수**: 162명 (국민연금 기준)\n| 임직원 수 | **9명** | ❌ 10명 이하 |\n"
    new = "68명 (국민연금 기준 2026-10)"
    ci51 = post("라__b", "라라라", "5151515151", body=old)
    with_pension(ci51, "라라라", "515151")
    assert pension_file.apply("라__b") == "updated" and pension_file.apply("라__b") == "unchanged"
    got = storage.read_company("라__b").body.strip().splitlines()
    assert got == [f"| **임직원 수** | {new} |", f"- **임직원 수**: {new} (중견 기업)", f"- **임직원 수** : {new}", f"- **임직원 수**: {new}", f"| 임직원 수 | {new} | ❌ 10명 이하 |"], got
    print("5-1. 굵은 라벨의 표 줄·목록 줄도 숫자를 바꾼다")

    # 5-2. 적합도 리포트(소제목 포함) 안의 임직원 수는 바꾸지 않는다
    report = "## 4. 적합도 리포트 — 62 / 100\n\n## 3. 회사 안정성 평가\n| 임직원 수 | 9명 | ❌ 미달 |\n- **임직원 수**: 9명\n"
    ci52 = post("라__c", "라리루", "5252525252", body="## 2. 회사 규모\n| 임직원 수 | 9명 |\n\n" + report)
    with_pension(ci52, "라리루", "525252")
    assert pension_file.apply("라__c") == "updated"
    body = storage.read_company("라__c").body
    assert f"| 임직원 수 | {new} |" in body and body.strip().endswith(report.strip()), body
    print("5-2. 적합도 리포트 안의 숫자는 그대로")

    # 6. 지원 상태·점수 같은 사용자·평가 값은 그대로, 목록 캐시가 새 값을 반영한다
    meta = next(c for c in storage.list_companies() if c.slug == "가__a")
    assert meta.frontmatter.status == "지원" and meta.frontmatter.fit_score == 70 and meta.frontmatter.employee_count.startswith("68명")
    print("6. 지원 상태·점수는 그대로이고 목록(캐시)에 새 값이 보인다")

    # 7. 회사 행에 연결된 공고 찾기: 공고마다 최신 원문 버전의 연결만 본다
    ci7 = post("마__a", "마마마", "7777777777")
    post("마__b", "마마마", "7777777777")
    post("마__c", "마마마", "7777777777")
    other = app_db.upsert_company_info("9999999999", "wanted", "u", None, None, company_name="다른회사")
    app_db.record_raw_version("마__c", "재분석", other)
    assert app_db.list_slugs_for_company(ci7) == ["마__a", "마__b"]
    print("7. 회사 행에 연결된 공고는 공고마다 최신 원문 버전 기준으로 찾는다(다른 행으로 옮겨진 공고는 제외)")

    # 8. 회사 단위 치환: 연결된 모든 공고 파일이 바뀌고, 다시 하면 0
    with_pension(ci7, "마마마", "777777", members=40)
    assert pension_file.apply_company(ci7) == 2 and pension_file.apply_company(ci7) == 0
    assert all(storage.read_company(x).frontmatter.employee_count.startswith("40명") for x in ("마__a", "마__b"))
    assert storage.read_company("마__c").frontmatter.employee_count == "60명 (2026.09 기준)"
    print("8. 회사 단위 치환: 연결된 공고 파일을 모두 바꾸고 다시 돌리면 바뀐 게 없다")

    # 9. 월간 갱신: 값이 바뀐 회사의 연결된 공고 파일도 같이 치환된다
    csv_path = settings.data_dir / "nps_202611.csv"
    with open(csv_path, "w", encoding="cp949", newline="") as f:
        w = csv.writer(f)
        w.writerow(["자료생성년월", "사업장명", "사업자등록번호", "사업장가입상태코드 1 등록 2 탈퇴", "가입자수", "신규취득자수", "상실가입자수"])
        w.writerow(["2026-11", "마마마", "777777", "1", 45, 6, 1])
    summary = nps_csv.update_all(csv_path)
    assert summary["files_updated"] == 2, summary
    a9 = storage.read_company("마__a").frontmatter
    assert a9.employee_count == "45명 (국민연금 기준 2026-11)" and a9.pension["base_month"] == "202611", a9.pension
    print("9. 월간 갱신이 값이 바뀐 회사의 연결된 공고 파일을 치환하고 결과에 files_updated가 남는다")

    # 10. etc 이름 연결: 연결·새 행 생성 직후 그 공고 파일이 치환된다
    post("사__a", "사사사")
    got = company_link.link_etc_postings(lookup=lambda names: nps.lookup_names(names, None, call=FakeApi(rows_for("사사사", "444444", months=14), members=lambda r: 21)))
    assert got["created"] == 1, got
    assert storage.read_company("사__a").frontmatter.employee_count == "21명 (국민연금 기준 2026-10)"
    print("10. etc 공고를 이름으로 연결하면 그 공고 파일이 바로 치환된다")

    # 11. 12개월 백그라운드 채우기가 끝나면 공고 파일이 12개월로 치환된다(표시가 있던 상태에서)
    ci11 = post("아__a", "아아아", "8888888888")
    data = with_pension(ci11, "아아아", "888888", months=3)
    data["months_status"] = nps_fill.FAILED
    app_db.set_nps_data(ci11, data, None)
    pension_file.apply_company(ci11)
    assert len(storage.read_company("아__a").frontmatter.pension["months"]) == 3 and storage.read_company("아__a").frontmatter.pension["months_status"] == "failed"
    original = nps_fill.fill_months
    nps_fill.fill_months = lambda row, **kw: with_pension(ci11, "아아아", "888888", members=50)
    try:
        asyncio.run(nps_fill._fill_months_task(app_db.get_company_row(ci11)))
    finally:
        nps_fill.fill_months = original
    p11 = storage.read_company("아__a").frontmatter.pension
    assert len(p11["months"]) == 12 and "months_status" not in p11
    print("11. 12개월 채우기가 끝나면 공고 파일이 12개월로 바뀌고 '못 받음' 표시가 사라진다")

    # 12. 등록 흐름 도우미: 치환되면 파일을 다시 읽어 돌려주고, 연결 없음·파일 없음은 받은 값을 그대로 돌려준다
    rec = storage.read_company("가__a")
    out = asyncio.run(companies_router._refresh_pension("나__a", storage.read_company("나__a")))
    assert out.frontmatter.employee_count == "60명 (2026.09 기준)"
    ci12 = post("자__a", "자자자", "1212121212")
    with_pension(ci12, "자자자", "121212", members=77)
    out = asyncio.run(companies_router._refresh_pension("자__a", storage.read_company("자__a")))
    assert out.frontmatter.employee_count == "77명 (국민연금 기준 2026-10)" and out.frontmatter.pension["base_month"] == "202610"
    assert asyncio.run(companies_router._refresh_pension("없는공고", rec)) is rec
    print("12. 등록 흐름 도우미: 치환된 파일을 다시 읽어 돌려주고, 연결 없음·파일 없음은 받은 값 그대로")


with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    settings.companies_dir.mkdir(parents=True, exist_ok=True)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    main()

print("pension_file self-check 통과")
