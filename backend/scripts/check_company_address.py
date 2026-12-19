"""회사 주소 고르기(services/company_address.py)와 저장·공고 파일 치환 점검 — 임시 폴더·DB만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_company_address`
"""
import pathlib
import tempfile

import storage
from config import settings
from models import CompanyFrontmatter
from services import app_db, company_address as ca, pension_file


def site(name, **payload):
    return {name: {"company_payload": payload}}


def nps_of(address):
    return {"workplace_rows": [{"wkplRoadNmDtlAddr": address}]}


def main():
    # 1. 시·도 표기: 첫 단어가 정확히 긴 이름일 때만 바꾼다
    assert ca.normalize("서울특별시 성동구 아차산로") == "서울 성동구 아차산로"
    assert ca.normalize("경기도 성남시 분당구") == "경기 성남시 분당구" and ca.normalize("전북특별자치도 전주시") == "전북 전주시"
    assert ca.normalize("서울 강남구") == "서울 강남구" and ca.normalize("광주시 오포로") == "광주시 오포로"
    assert ca.normalize("경기 광주시 오포로 서울특별시 빌딩") == "경기 광주시 오포로 서울특별시 빌딩" and ca.normalize("  ") is None
    print("1. 시·도 표기")

    # 2. 고르기 규칙
    assert ca.pick(None, None) is None and ca.pick({}, {"workplace_rows": []}) is None
    assert ca.pick(None, nps_of("서울특별시 성동구 아차산로")) == "서울 성동구 아차산로"            # 국민연금만
    assert ca.pick(site("wanted", companyInfo={"location": "서울 강남구"}), None) == "서울 강남구"   # 사이트만
    old = nps_of("제주특별자치도 제주시 첨단로")
    assert ca.pick(site("remember", address="서울 성동구 아차산로 38"), old) == "서울 성동구 아차산로 38"  # 구가 다르면 사이트
    long_site = site("remember", address="서울 성동구 아차산로 38, 4층 401호")
    assert ca.pick(long_site, nps_of("서울특별시 성동구 아차산로")) == "서울 성동구 아차산로 38, 4층 401호"   # 같은 구, 사이트가 더 김
    assert ca.pick(site("wanted", companyInfo={"location": "서울 성동구"}), nps_of("서울특별시 성동구 아차산로")) == "서울 성동구 아차산로"  # 같은 구, 국민연금이 더 김
    both = {**site("wanted", companyInfo={"location": "서울 강남구"}), **site("remember", address="서울 성동구 아차산로 38")}
    assert ca.pick(both, nps_of("서울 성동구 아차산로")) == "서울 성동구 아차산로 38"             # 사이트끼리는 리멤버가 앞
    assert ca.pick({**site("wanted", companyInfo={"location": "서울 강남구"}), **site("jumpit", companyAddress="서울 구로구 디지털로 1")}, None) == "서울 구로구 디지털로 1"
    assert ca.pick(site("wanted", companyInfo={"location": "경기 성남시 수정구"}), nps_of("경기도 성남시 분당구 판교로")) == "경기 성남시 수정구"  # 시 아래 구까지 비교
    assert ca.pick(site("wanted", companyInfo={"location": "경기 성남시"}), nps_of("경기도 성남시 분당구 판교역로")) == "경기 성남시 분당구 판교역로"  # 시까지만 적은 사이트 주소는 구 비교에서 같은 곳
    assert ca.pick({"remember": {"company_payload": None}, "etc": {}}, None) is None
    print("2. 고르기 규칙")

    # 3. 본문 치환: 표 맨 윗줄, 목록 줄, 이미 있는 줄 갱신, 절 없음, 적합도 리포트 앞까지만
    table = "# 회사\n\n## 2. 회사 규모 / 안정성\n\n| 항목 | 내용 |\n|------|------|\n| 임직원 수 | 5명 |\n\n## 3. 공고\n"
    out = ca.apply_to_body(table, "서울 강남구 테헤란로 1")
    assert "|------|------|\n| 회사 주소 | 서울 강남구 테헤란로 1 |\n| 임직원 수 | 5명 |" in out
    assert ca.apply_to_body(out, "서울 강남구 테헤란로 1, 3층") .count("회사 주소") == 1 and "3층 |" in ca.apply_to_body(out, "서울 강남구 테헤란로 1, 3층")
    items = "# 회사\n\n## 2. 회사 규모 / 안정성\n\n### 규모\n- **임직원 수**: 5명\n"
    assert ca.apply_to_body(items, "서울 강남구").split("\n")[4] == "- **회사 주소**: 서울 강남구"
    assert ca.apply_to_body("## 3. 공고\n내용\n", "서울 강남구") == "## 3. 공고\n내용\n"
    print("3. 본문 치환")

    # 4. 저장: 사이트 값 저장·국민연금 값 저장 어느 쪽이든 company_address가 따라온다
    ci = app_db.upsert_company_info("1234567890", "wanted", "u", {"companyInfo": {"location": "서울 강남구"}}, None, company_name="가나다")
    assert app_db.get_company_row(ci)["company_address"] == "서울 강남구"
    app_db.upsert_company_info("1234567890", "remember", "u", {"address": "서울 강남구 테헤란로 142, 4층"}, None, company_name="가나다")
    assert app_db.get_company_row(ci)["company_address"] == "서울 강남구 테헤란로 142, 4층"
    app_db.set_nps_data(ci, nps_of("서울특별시 서초구 강남대로"), None)
    assert app_db.get_company_row(ci)["company_address"] == "서울 강남구 테헤란로 142, 4층"   # 구가 다르면 사이트
    c2 = app_db.upsert_company_info("2222222222", "etc", "u", None, None, company_name="라마바")
    assert app_db.get_company_row(c2)["company_address"] is None
    app_db.set_nps_data(c2, nps_of("경기도 성남시 분당구 판교로"), None)
    assert app_db.get_company_row(c2)["company_address"] == "경기 성남시 분당구 판교로"
    print("4. DB 저장")

    # 5. 공고 파일: 머리말·본문에 들어가고, 한 번 더 하면 그대로, 적합도 리포트·근무지는 그대로
    body = table + "\n## 적합도 리포트\n\n## 2. 회사 규모\n| 항목 | 내용 |\n|---|---|\n| 임직원 수 | 5명 |\n"
    storage.write_company("가__a", CompanyFrontmatter(company_name="가나다", location="판교", status="지원", source_url="https://x/1"), body)
    ci5 = app_db.upsert_company_info("4444444444", "remember", "u", {"address": "서울 강남구 테헤란로 142, 4층"}, None, company_name="가나다")  # 사이트 주소만 있는 행
    app_db.record_raw_version("가__a", "원문", ci5)
    assert pension_file.apply("가__a") == "updated"
    rec = storage.read_company("가__a")
    assert rec.frontmatter.company_address == "서울 강남구 테헤란로 142, 4층" and rec.frontmatter.location == "판교"
    assert rec.body.count("회사 주소") == 1 and "| 회사 주소 | 서울 강남구 테헤란로 142, 4층 |\n| 임직원 수 | 5명 |" in rec.body
    assert rec.body.rstrip().endswith("## 2. 회사 규모\n| 항목 | 내용 |\n|---|---|\n| 임직원 수 | 5명 |")
    assert pension_file.apply("가__a") == "unchanged"
    storage.write_company("나__a", CompanyFrontmatter(company_name="나", status="지원", source_url="https://x/2"), table)
    app_db.record_raw_version("나__a", "원문2", app_db.upsert_company_info("3333333333", "etc", "u", None, None, company_name="나"))
    assert pension_file.apply("나__a") == "no_pension"   # 주소도 국민연금도 없으면 손대지 않는다
    print("5. 공고 파일")


with tempfile.TemporaryDirectory() as tmp:
    settings.data_dir = pathlib.Path(tmp)
    settings.companies_dir.mkdir(parents=True, exist_ok=True)
    app_db.DB_PATH = settings.data_dir / "app.db"
    app_db.init_db()
    main()

print("company_address self-check 통과")
