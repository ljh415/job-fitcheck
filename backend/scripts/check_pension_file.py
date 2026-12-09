"""공고 파일 국민연금 치환(services/pension_file.py) 점검 — 가짜 국민연금 값과 임시 폴더·DB만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_pension_file`
"""
import os
import pathlib
import tempfile

import storage
from config import settings
from models import CompanyFrontmatter
from scripts.check_nps import FakeApi, rows_for
from services import app_db, nps, nps_fill, pension_file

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
    assert "months_status" not in p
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

    # 6. 지원 상태·점수 같은 사용자·평가 값은 그대로, 목록 캐시가 새 값을 반영한다
    meta = next(c for c in storage.list_companies() if c.slug == "가__a")
    assert meta.frontmatter.status == "지원" and meta.frontmatter.fit_score == 70 and meta.frontmatter.employee_count.startswith("68명")
    print("6. 지원 상태·점수는 그대로이고 목록(캐시)에 새 값이 보인다")


with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    settings.companies_dir.mkdir(parents=True, exist_ok=True)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    main()

print("pension_file self-check 통과")
