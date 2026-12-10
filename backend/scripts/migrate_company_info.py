"""company_info를 (사이트, 사이트 회사번호) 키 구조에서 사업자번호 키 구조로 옮기는 일회용 스크립트.

서버 시작 때 자동 실행되지 않는다. 기본은 미리보기(아무것도 안 바꿈)이고 --apply를 줘야 옮긴다.
번호를 못 얻은 행이 하나라도 있으면 --apply는 거부한다(일부만 옮기면 공고 연결이 끊어진다).

값의 베이스는 국민연금이다: --apply는 번호가 정해진 회사마다 국민연금을 먼저 조회해 nps_data와 임직원 수를
넣고, 사이트 값은 그 위에서 국민연금에 없는 값과 조회가 안 된 회사의 빈 칸만 채운다. 조회 결과는 --nps-cache
파일에 쌓아 두어 중간에 멈춰도 이미 조회한 회사는 다시 호출하지 않는다(호출 한도 절약). 조회 호출이 실패하면
DB를 바꾸기 전에 멈춘다.

실행(backend/에서):
  python3 -m scripts.migrate_company_info [--db 경로] [--companies-dir 경로] [--apply] [--nps-cache 파일] [--wanted-cache 파일]
기본 경로는 설정의 data/app.db, data/companies. 실행 직전 app.db를 옆에 복사해 둔다(--apply 때만).
"""
import argparse
import asyncio
import json
import random
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

import frontmatter
import httpx

from config import settings
from services import nps
from services.app_db import merge_company_aliases
from services.scraper.common import _HEADERS, _safe_get, business_no
from services.scraper.wanted import _parse_wanted

NEW_DDL = """
CREATE TABLE company_info_new (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    business_no      TEXT NOT NULL UNIQUE,
    company_name     TEXT,
    display_name     TEXT,
    employee_count   TEXT,
    revenue_won      INTEGER,
    revenue_as_of    TEXT,
    listing_status   TEXT,
    funding_stage    TEXT,
    funding_total    TEXT,
    source_data      TEXT,
    nps_data         TEXT,
    updated_at       TEXT NOT NULL
)
"""
SITES = ("remember", "wanted", "jumpit")
BLOCK_CODES = {403, 429}          # 사이트가 요청을 막는 신호
DELAY_SECONDS = (4.0, 8.0)        # 요청 사이에 이 범위에서 무작위로 쉰다


class Blocked(Exception):
    """채용 사이트가 차단 신호를 보냈다. 더 요청하면 안 된다."""
VALUE_COLUMNS = ("employee_count", "listing_status", "funding_stage", "funding_total")


def _json(text):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def fetch_wanted_posting_company(url: str) -> dict | None:
    """원티드 공고 페이지를 받아 공고 회사 객체(사업자번호 포함)를 돌려준다. 실패하면 None, 차단 신호면 Blocked."""
    async def run():
        async with httpx.AsyncClient(headers=_HEADERS, timeout=20) as client:
            response = await _safe_get(client, url)
        if response.status_code in BLOCK_CODES:
            raise Blocked(f"{url} 응답 {response.status_code}")
        return _parse_wanted(response.text)[2]
    time.sleep(random.uniform(*DELAY_SECONDS))
    try:
        return asyncio.run(run())
    except Blocked:
        raise
    except Exception:
        return None


def cached_fetch(cache_path: Path, fetch=fetch_wanted_posting_company, limit: int | None = None):
    """받은 회사 객체를 파일에 남겨, 미리보기 뒤 실행하거나 중간에 멈춰도 같은 주소를 다시 요청하지 않는다.
    limit이 있으면 이번 실행의 요청을 그만큼만 하고 나머지는 못 얻은 것으로 둔다(나눠 받기용)."""
    requested = 0

    def get(url: str) -> dict | None:
        cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        if url not in cache:
            nonlocal requested
            if limit is not None and requested >= limit:
                return None
            requested += 1
            company = fetch(url)
            if company is None:
                return None
            cache[url] = company
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        return cache[url]
    return get


def _posting_urls(conn, companies_dir: Path, old_id: int) -> list[str]:
    """이 행에 연결된 공고(최근 것 먼저)의 원래 주소들. 공고 문서가 없으면 건너뛴다."""
    slugs = [r[0] for r in conn.execute(
        "SELECT slug FROM posting_raw_versions WHERE company_info_id = ? GROUP BY slug ORDER BY MAX(id) DESC",
        (old_id,))]
    urls = []
    for slug in slugs:
        path = companies_dir / f"{slug}.md"
        if path.exists():
            url = frontmatter.load(str(path)).metadata.get("source_url")
            if url:
                urls.append(url)
    return urls


def decide_numbers(conn, companies_dir: Path, fetch_wanted=fetch_wanted_posting_company) -> list[dict]:
    """옛 행마다 사업자번호와 처리(keep/drop/fail)를 정한다. 원티드는 posting_company_payload를 채워
    돌려준다(DB 값은 바꾸지 않고 source_data에 넣을 용도)."""
    rows = []
    for r in conn.execute("SELECT * FROM company_info ORDER BY id"):
        r = dict(r)
        info = {"row": r, "site": r["source"], "number": None, "posting": _json(r["posting_company_payload"]),
                "action": "keep", "note": ""}
        company, posting = _json(r["company_payload"]) or {}, info["posting"] or {}
        if r["source"] == "remember":
            info["number"] = business_no(company.get("businessCode"))
        elif r["source"] == "jumpit":
            info["number"] = business_no(posting.get("serialNumber") or company.get("serialNumber"))
        elif r["source"] == "wanted":
            info["number"] = business_no(posting.get("registration_number"))
            if not info["number"]:
                for url in _posting_urls(conn, companies_dir, r["id"]):
                    fetched = fetch_wanted(url)
                    if fetched and business_no(fetched.get("registration_number")):
                        info["posting"], info["number"] = fetched, business_no(fetched["registration_number"])
                        break
        else:
            info["action"], info["note"] = "drop", "사이트 번호 없음(옮기지 않고 연결을 비움)"
        if info["action"] == "keep" and not info["number"]:
            info["action"], info["note"] = "fail", "번호를 얻지 못함"
        rows.append(info)
    # 같은 번호는 가장 작은 id 하나로 합친다
    keeper: dict[str, int] = {}
    for info in rows:
        if info["action"] == "keep":
            keeper.setdefault(info["number"], info["row"]["id"])
            if keeper[info["number"]] != info["row"]["id"]:
                info["action"], info["note"] = "merge", f"id {keeper[info['number']]}에 합침"
    return rows


def _merged_row(infos: list[dict], nps_result: dict | None = None) -> dict:
    """같은 번호의 옛 행들(수집 시각 순)을 새 행 하나로 만든다. 사이트 값끼리는 나중에 수집한 것 우선, 빈 값은
    유지. 국민연금 조회가 확정된 회사는 nps_data와 임직원 수를 국민연금 값으로 두고(사이트 인원은 버림),
    국민연금 사업장명을 별칭에 더한다."""
    infos = sorted(infos, key=lambda i: (i["row"]["collected_at"], i["row"]["id"]))
    keeper_row = min(infos, key=lambda i: i["row"]["id"])["row"]
    out = {"id": keeper_row["id"], "business_no": infos[0]["number"], "company_name": keeper_row["company_name"],
           "revenue_won": None, "revenue_as_of": None, "source_data": {}}
    out.update({c: None for c in VALUE_COLUMNS})
    aliases = []
    for i in infos:
        r = i["row"]
        aliases += (r["display_name"] or "").split("|") + [r["company_name"]]
        for c in VALUE_COLUMNS:
            if r[c] is not None:
                out[c] = r[c]
        if r["revenue_won"] is not None:
            out["revenue_won"], out["revenue_as_of"] = r["revenue_won"], r["revenue_as_of"]
        out["source_data"][r["source"]] = {
            "url": r["source_url"], "collected_at": r["collected_at"],
            "company_payload": _json(r["company_payload"]), "posting_company_payload": i["posting"],
        }
    out["nps_data"] = None
    if nps_result and nps_result["status"] == "matched":
        data = nps_result["nps_data"]
        out["nps_data"] = json.dumps(data, ensure_ascii=False)
        out["employee_count"] = nps.employee_count_text(data) or out["employee_count"]
        aliases.extend(nps.workplace_names(data))
    out["display_name"] = merge_company_aliases(None, aliases, out["company_name"])
    out["source_data"] = json.dumps(out["source_data"], ensure_ascii=False)
    out["updated_at"] = infos[-1]["row"]["collected_at"]
    return out


def lookup_nps(rows: list[dict], lookup=nps.lookup_names, cache_path: Path | None = None) -> dict[str, dict]:
    """번호가 정해진 회사마다 국민연금을 조회한다(번호당 한 번). 이름은 대표 이름 → 별칭 순으로 시도한다.
    캐시 파일이 있으면 이미 조회한 번호는 건너뛰고, 새 결과는 바로 파일에 쌓는다."""
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path and cache_path.exists() else {}
    groups: dict[str, list[dict]] = {}
    for i in rows:
        if i["action"] in ("keep", "merge"):
            groups.setdefault(i["number"], []).append(i)
    for number, infos in groups.items():
        if number in cache:
            continue
        main = min(infos, key=lambda i: i["row"]["id"])["row"]
        names = [main["company_name"]] + (main["display_name"] or "").split("|")
        names += [i["row"]["company_name"] for i in infos] + [a for i in infos for a in (i["row"]["display_name"] or "").split("|")]
        cache[number] = lookup(names, number)
        if cache_path:
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return {n: cache[n] for n in groups}  # 캐시에 다른 실행에서 쌓인 번호가 있어도 이번 대상만 돌려준다


def apply(conn, rows: list[dict], nps_results: dict[str, dict] | None = None) -> None:
    """새 표를 만들어 옮기고 공고 연결을 고친다. 한 트랜잭션이라 실패하면 전부 되돌아간다."""
    by_number: dict[str, list[dict]] = {}
    for i in rows:
        if i["action"] in ("keep", "merge"):
            by_number.setdefault(i["number"], []).append(i)
    new_id = {i["row"]["id"]: min(x["row"]["id"] for x in g) for g in by_number.values() for i in g}
    conn.isolation_level = None
    conn.execute("BEGIN")
    try:
        conn.execute("DROP TABLE IF EXISTS company_info_new")
        conn.execute(NEW_DDL)
        for group in by_number.values():
            row = _merged_row(group, (nps_results or {}).get(group[0]["number"]))
            conn.execute(
                "INSERT INTO company_info_new (" + ", ".join(row) + ") VALUES (" + ", ".join("?" for _ in row) + ")",
                tuple(row.values()))
        for old, new in new_id.items():
            conn.execute("UPDATE posting_raw_versions SET company_info_id = ? WHERE company_info_id = ?", (-new, old))
        conn.execute("UPDATE posting_raw_versions SET company_info_id = -company_info_id WHERE company_info_id < 0")
        # 옮기지 않는 행(drop)에 연결된 공고는 연결을 비운다
        conn.execute("UPDATE posting_raw_versions SET company_info_id = NULL WHERE company_info_id IS NOT NULL "
                     "AND company_info_id NOT IN (SELECT id FROM company_info_new)")
        conn.execute("DROP TABLE company_info")
        conn.execute("ALTER TABLE company_info_new RENAME TO company_info")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def verify(conn, rows: list[dict], before_links: dict[int, int | None], nps_results: dict[str, dict] | None = None) -> list[str]:
    """이전 결과 검증. 문제 목록을 돌려준다(비면 통과)."""
    problems = []
    numbers = {i["number"] for i in rows if i["action"] in ("keep", "merge")}
    new = {r["id"]: r["business_no"] for r in conn.execute("SELECT id, business_no FROM company_info")}
    if len(new) != len(numbers) or set(new.values()) != numbers:
        problems.append(f"행 수/번호 불일치: 새 {len(new)}행, 기대 {len(numbers)}개 번호")
    expected = {i["row"]["id"]: i["number"] for i in rows if i["action"] in ("keep", "merge")}
    for pid, old in before_links.items():
        now = conn.execute("SELECT company_info_id FROM posting_raw_versions WHERE id = ?", (pid,)).fetchone()[0]
        if old is None or old not in expected:
            if now is not None:
                problems.append(f"원문 버전 {pid}: 연결이 없어야 하는데 {now}")
        elif now not in new or new[now] != expected[old]:
            problems.append(f"원문 버전 {pid}: 번호가 예상({expected[old]})과 다름")
    for number, result in (nps_results or {}).items():
        row = conn.execute("SELECT employee_count, nps_data FROM company_info WHERE business_no = ?", (number,)).fetchone()
        if row is None:
            continue
        if result["status"] == "matched":
            if row["nps_data"] is None or row["employee_count"] != nps.employee_count_text(result["nps_data"]):
                problems.append(f"{number}: 국민연금 값이 베이스로 들어가지 않음")
        elif row["nps_data"] is not None:
            problems.append(f"{number}: 조회가 안 된 회사에 nps_data가 있음")
    if conn.execute("SELECT COUNT(*) FROM company_info WHERE business_no IS NULL OR business_no = ''").fetchone()[0]:
        problems.append("번호가 빈 행이 있음")
    return problems


def run(db: Path, companies_dir: Path, do_apply: bool, fetch_wanted=fetch_wanted_posting_company,
        lookup=nps.lookup_names, cache_path: Path | None = None) -> int:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(company_info)")}
    if "business_no" in cols:
        print("이미 사업자번호 구조입니다. 할 일 없음.")
        return 0
    rows = decide_numbers(conn, companies_dir, fetch_wanted)
    print(f"{'옛id':>5} {'사이트':<9} {'번호':<11} {'처리':<6} 이름 / 비고")
    for i in rows:
        print(f"{i['row']['id']:>5} {i['site']:<9} {i['number'] or '-':<11} {i['action']:<6} "
              f"{i['row']['company_name']} {i['note']}")
    count = {a: sum(1 for i in rows if i["action"] == a) for a in ("keep", "merge", "drop", "fail")}
    print(f"\n유지 {count['keep']} / 합침 {count['merge']} / 옮기지 않음 {count['drop']} / 실패 {count['fail']}")
    if not do_apply:
        print("미리보기입니다(국민연금 조회는 --apply 때 실행). 옮기려면 --apply.")
        return 1 if count["fail"] else 0
    if count["fail"]:
        print("번호를 못 얻은 행이 있어 실행을 거부합니다.")
        return 1
    try:
        nps_results = lookup_nps(rows, lookup, cache_path)
    except nps.NpsError as e:
        print(f"국민연금 조회 실패, DB는 바꾸지 않았습니다: {e}")
        return 1
    counts = {s: sum(1 for r in nps_results.values() if r["status"] == s) for s in ("matched", "ambiguous", "none")}
    print(f"국민연금 조회: 확정 {counts['matched']} / 여럿 {counts['ambiguous']} / 없음 {counts['none']}")
    backup = db.with_name(f"{db.name}.before-company-info-{datetime.now():%Y%m%d-%H%M%S}")
    with sqlite3.connect(backup) as dst:
        conn.backup(dst)
    print(f"백업: {backup}")
    before = {r[0]: r[1] for r in conn.execute("SELECT id, company_info_id FROM posting_raw_versions")}
    apply(conn, rows, nps_results)
    problems = verify(conn, rows, before, nps_results)
    if problems:
        print("검증 실패:", *problems, sep="\n  ")
        print(f"되돌리려면 백업 파일로 app.db를 교체하세요: {backup}")
        return 1
    print(f"완료: company_info {len(conn.execute('SELECT 1 FROM company_info').fetchall())}행, 검증 통과.")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--db", type=Path, default=settings.data_dir / "app.db")
    p.add_argument("--companies-dir", type=Path, default=settings.companies_dir)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--nps-cache", type=Path, default=None)
    p.add_argument("--wanted-cache", type=Path, default=None)
    p.add_argument("--wanted-limit", type=int, default=None)
    a = p.parse_args()
    if a.wanted_limit is not None and (a.wanted_cache is None or a.apply):
        p.error("--wanted-limit은 --wanted-cache와 함께 미리보기에서만 씁니다.")
    fetch = cached_fetch(a.wanted_cache, limit=a.wanted_limit) if a.wanted_cache else fetch_wanted_posting_company
    sys.exit(run(a.db, a.companies_dir, a.apply, fetch_wanted=fetch, cache_path=a.nps_cache))
