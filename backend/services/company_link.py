"""사업자번호를 받지 못한 공고(전용 스크래퍼가 없는 사이트, etc)를 company_info 행에 이름으로 잇는다.

호출하면 도는 일반 함수이고(실행 시점은 스케줄러가 정한다), 등록·재분석 흐름에서는 부르지 않는다.
이름이 겹치는 기존 행이 없으면 국민연금 이름 맞춤(nps.lookup_names)으로 사업장을 찾아 행을 만든다.
국민연금은 사업자번호를 앞 6자리 + `****`로만 줘서, 이렇게 만든 행의 business_no는 마스킹된 값이다.
"""
import logging

import storage
from services import app_db, nps, pension_file, scraper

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
    keys = {nps.normalize_name(n) for n in names}
    return [r["id"] for r in rows if keys & _row_names(r)]


def _find_by_workplace(prefix: str, workplace_names: set[str], rows: list[dict]) -> int | None:
    """번호 앞 6자리가 같고 저장된 국민연금 사업장명이 같은 기존 행의 id(번호가 있는 사이트로 이미 들어온 같은 회사)."""
    for r in rows:
        if r["nps_data"] and r["business_no"][:6] == prefix and workplace_names & {nps.normalize_name(n) for n in nps.workplace_names(r["nps_data"])}:
            return r["id"]
    return None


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
        names = _names(fm)
        if not names:
            counts["unmatched"] += 1
            continue
        rows = app_db.list_company_rows()
        targets = _find_by_names(names, rows)
        if len(targets) > 1:
            counts["unmatched"] += 1  # 어느 행인지 알 수 없어 연결하지 않는다
            continue
        if targets:
            app_db.link_raw_version(version["id"], targets[0], names)
            _refresh_file(version["slug"])
            counts["linked"] += 1
            continue
        try:
            got = lookup(names)
        except nps.NpsError as e:
            logger.warning("국민연금 조회 실패 (slug=%s): %s", version["slug"], e)
            counts["failed"] += 1
            continue
        if got["status"] != "matched":
            counts["unmatched"] += 1
            continue
        data = got["nps_data"]
        workplace = nps.workplace_names(data)[0]
        masked = str(nps.workplace_parts(data)[0]["workplace_rows"][0]["bzowrRgstNo"])
        target = _find_by_workplace(masked[:6], {nps.normalize_name(workplace)}, rows)
        if target is not None:
            app_db.link_raw_version(version["id"], target, [*names, workplace])
            _refresh_file(version["slug"])
            counts["linked"] += 1
            continue
        if any(r["business_no"] == masked for r in rows):
            # 같은 앞 6자리를 쓰는 다른 사업장의 행이 이미 그 마스킹 번호를 쓰고 있다(business_no는 유일해야 한다)
            logger.warning("마스킹 번호 %s가 다른 회사 행과 겹쳐 새 행을 만들지 못함 (slug=%s)", masked, version["slug"])
            counts["unmatched"] += 1
            continue
        company_info_id = app_db.upsert_company_info(
            masked, "etc", fm.source_url or "", None, None, company_name=workplace, aliases=names)
        app_db.set_nps_data(company_info_id, data, nps.employee_count_text(data))
        app_db.link_raw_version(version["id"], company_info_id)
        _refresh_file(version["slug"])
        counts["created"] += 1
    logger.info("etc 공고 연결: %s", counts)
    return counts
