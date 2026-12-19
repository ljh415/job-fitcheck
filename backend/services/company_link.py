"""사업자번호를 받지 못한 공고(전용 스크래퍼가 없는 사이트, etc)를 company_info 행에 이름으로 잇는다.

이름이 겹치는 기존 행이 없으면 사업장을 찾아 행을 만든다. 등록·재분석은 CSV 당월에서 찾고(빠르다),
월간 갱신 때 도는 link_etc_postings는 거기서 못 이은 공고를 국민연금 API(nps.lookup_names)로 다시 찾는다.
국민연금은 사업자번호를 앞 6자리 + `****`로만 줘서, 이렇게 만든 행의 business_no는 마스킹된 값이다.
"""
import logging

import storage
from services import app_db, nps, nps_csv, pension_file, scraper
from services.nps_download import latest_csv

logger = logging.getLogger(__name__)


def _refresh_file(slug: str) -> None:
    """연결한 공고의 파일에 국민연금 값을 치환한다. 실패해도 연결은 유지한다."""
    try:
        pension_file.apply(slug)
    except Exception:
        logger.warning("공고 파일 국민연금 치환 실패 (slug=%s)", slug, exc_info=True)


def _names(frontmatter) -> list[str]:
    """공고에서 나온 이름들(회사명, 표시 이름). 빈 이름과 정규화 후 같은 이름은 뺀다."""
    out: dict[str, str] = {}
    for name in (frontmatter.company_name, frontmatter.display_name):
        key = nps.normalize_name(name)
        if key:
            out.setdefault(key, name.strip())
    return list(out.values())


def _row_names(row: dict) -> set[str]:
    return {nps.normalize_name(n) for n in [row["company_name"], *(row["display_name"] or "").split(app_db.ALIAS_SEP)]} - {""}


def _find_by_names(names: list[str], rows: list[dict]) -> list[int]:
    """공고의 이름 중 하나라도 기존 행의 이름·별칭과 겹치는 행들의 id."""
    keys = {nps.normalize_name(n) for n in names} - {""}
    return [r["id"] for r in rows if keys & _row_names(r)]


def _find_by_workplace(prefix: str, workplace_names: set[str], rows: list[dict]) -> int | None:
    """번호 앞 6자리가 같고 저장된 국민연금 사업장명이 같은 기존 행의 id(번호가 있는 사이트로 이미 들어온 같은 회사)."""
    for r in rows:
        if r["nps_data"] and r["business_no"][:6] == prefix and workplace_names & {nps.normalize_name(n) for n in nps.workplace_names(r["nps_data"])}:
            return r["id"]
    return None


def before_eval(extracted: dict, company_info: dict | None, source_url: str | None, existing_slug: str | None,
                ai_names: list[str | None] | tuple = ()) -> tuple[str | None, dict | None, dict | None, str | None]:
    """본문 생성·적합도 평가에 넣을 국민연금 임직원 문구를 찾는다(저장하지 않는다 — LLM 호출이 실패해도 회사 행이 남으면 안 된다).

    순서는 DB, 없으면 CSV 당월이다. 번호가 있으면 번호로, 없으면(etc) 이름으로 찾는다.
    돌려주는 값은 (문구 또는 None, etc 연결용 조회 결과, 번호로 CSV를 읽은 결과, 연결된 기존 행의 정식 회사명).
    둘째·셋째는 저장 단계에 넘겨 CSV를 두 번 읽지 않는다. etc 결과는 아직 연결 안 된 etc 공고일 때만 있고
    link_posting에 넘긴다. 번호 결과는 CSV를 읽었을 때만 {"nps_data": 값 또는 None}이고 nps_fill.on_registered에
    넘긴다. 정식 회사명은 공고에 법인명이 없어 AI가 브랜드명만 뽑은 etc 공고를 기존 행에 이었을 때만 있고,
    잡플래닛 조회가 브랜드명 대신 쓴다(같은 브랜드명의 다른 회사 페이지를 잡지 않도록)."""
    data, found, by_number, legal_name = None, None, None, None
    business_no = (company_info or {}).get("business_no")
    names = [extracted.get("company_name"), extracted.get("display_name")]
    prior = app_db.latest_raw_version(existing_slug) if existing_slug and not business_no else None
    path = latest_csv()
    if business_no:
        row = app_db.get_company_row(business_no=business_no)
        data = row and row["nps_data"]
        if not data and path:
            # 이 결과가 저장 단계의 조회를 대신하므로, 저장 뒤 행이 갖게 될 이름을 모두 넣는다
            stored = [row["company_name"], *(row["display_name"] or "").split(app_db.ALIAS_SEP)] if row else []
            data = nps_csv.build_from_csv(path, [*stored, company_info.get("company_name"), *names, *ai_names], business_no)
            by_number = {"nps_data": data}
    elif prior and prior["company_info_id"] is not None:
        row = app_db.get_company_row(prior["company_info_id"])
        data = row and row["nps_data"]
        legal_name = row and row["company_name"]
    elif not (source_url and scraper.has_platform_scraper(source_url)):
        found = {"status": "none", "nps_data": None}
        rows = app_db.list_company_rows()
        targets = _find_by_names(names, rows)
        if len(targets) == 1:
            row = next(r for r in rows if r["id"] == targets[0])
            data, legal_name = row["nps_data"], row["company_name"]
        elif not targets and path:
            found = nps_csv.lookup_by_names(path, names)
            data = found["nps_data"]
    return (nps.employee_count_text(data) if data else None), found, by_number, legal_name


def link_posting(version_id: int, slug: str, fm, lookup) -> tuple[str, int | None]:
    """연결 없는 etc 공고 하나를 company_info 행에 잇고 파일을 치환한다. lookup(names)은 nps.lookup_names와 같은 모양.
    돌려주는 값은 (상태, 행 id). 상태: "linked"(기존 행) | "created"(새 행) | "unmatched" | "failed"."""
    names = _names(fm)
    if not names:
        return "unmatched", None
    rows = app_db.list_company_rows()
    targets = _find_by_names(names, rows)
    if len(targets) > 1:
        return "unmatched", None  # 어느 행인지 알 수 없어 연결하지 않는다
    if targets:
        app_db.link_raw_version(version_id, targets[0], names)
        _refresh_file(slug)
        return "linked", targets[0]
    try:
        got = lookup(names)
    except nps.NpsError as e:
        logger.warning("국민연금 조회 실패 (slug=%s): %s", slug, e)
        return "failed", None
    if got["status"] != "matched":
        return "unmatched", None
    data = got["nps_data"]
    workplace = nps.workplace_names(data)[0]
    masked = str(nps.workplace_parts(data)[0]["workplace_rows"][0]["bzowrRgstNo"])
    target = _find_by_workplace(masked[:6], {nps.normalize_name(workplace)}, rows)
    if target is not None:
        app_db.link_raw_version(version_id, target, [*names, workplace])
        _refresh_file(slug)
        return "linked", target
    if any(r["business_no"] == masked for r in rows):
        # 같은 앞 6자리를 쓰는 다른 사업장의 행이 이미 그 마스킹 번호를 쓰고 있다(business_no는 유일해야 한다)
        logger.warning("마스킹 번호 %s가 다른 회사 행과 겹쳐 새 행을 만들지 못함 (slug=%s)", masked, slug)
        return "unmatched", None
    company_info_id = app_db.upsert_company_info(
        masked, "etc", fm.source_url or "", None, None, company_name=workplace, aliases=names)
    app_db.set_nps_data(company_info_id, data, nps.employee_count_text(data))
    app_db.link_raw_version(version_id, company_info_id)
    _refresh_file(slug)
    return "created", company_info_id


def link_etc_postings(lookup=nps.lookup_names) -> dict:
    """연결 없는 etc 공고를 하나씩 처리하고 {linked, created, unmatched, failed}를 돌려준다.
    linked: 이름이 겹치는 기존 행(또는 같은 사업장의 행)에 연결, created: 국민연금 이름 맞춤으로 새 행을 만들어 연결,
    unmatched: 사업장이 여럿이거나 없어서 연결하지 않음, failed: 국민연금 호출 실패(다음 실행에서 다시 시도된다)."""
    counts = {"linked": 0, "created": 0, "unmatched": 0, "failed": 0}
    for version in app_db.list_unlinked_raw_versions():
        record = storage.read_company(version["slug"])
        if record is None:
            continue
        fm = record.frontmatter
        if fm.source_url and scraper.has_platform_scraper(fm.source_url):
            continue  # 번호를 받는 사이트의 공고는 등록·재분석 때 연결된다
        counts[link_posting(version["id"], version["slug"], fm, lookup)[0]] += 1
    logger.info("etc 공고 연결: %s", counts)
    return counts
