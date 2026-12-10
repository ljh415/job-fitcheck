"""교체용 company_info를 묶음 단위로 만드는 일회용 스크립트. LLM API는 쓰지 않는다.

운영 데이터의 "사본"(IS_COPY 파일이 있는 폴더)에만 돌린다. agy가 설치된 호스트에서 실행한다.

  python3 -m scripts.build_company_info prepare --data-dir 사본            # 한 번: 옛 표를 치워 두고 빈 company_info
  python3 -m scripts.build_company_info run     --data-dir 사본 --group 1  # 묶음 하나(1~5)를 처리하고 멈춘다
  python3 -m scripts.build_company_info run     --data-dir 사본 --group 3 --site          # 남은 곳만 채용 사이트
  python3 -m scripts.build_company_info run     --data-dir 사본 --group 3 --site --accept 공고slug

회사마다 사업자번호 10자리를 이 순서로 정하고, 회사 한 줄을 만든 뒤 공고를 연결한다.
  1) 옛 표의 사이트 원본에 저장된 번호
  2) 이번에 이미 만든 회사와 이름이 같으면 그 회사
  3) agy 웹 검색. 국민연금 이름 매칭으로 아는 앞 6자리와 같고, 그 번호의 사업장이 국민연금에 있어야 받는다.
  4) --site를 줬을 때만, 남은 곳의 공고 페이지(fill_company_info의 간격·차단 중단 규칙)
못 정한 회사는 연결하지 않는다. 검색·접속 결과는 사본/fill_company_info/lookups.json에 남아 다시 돌려도
다시 요청하지 않는다. 국민연금 값은 당월 한 달분이다(12개월은 fill_company_info months).
"""
import argparse
import asyncio
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

import storage
from config import settings
from scripts import fill_company_info as fill
from scripts import migrate_company_info as migrate
from services import app_db, company_link, nps, nps_csv
from services.nps_download import latest_csv

PERIOD2, PERIOD3 = "2026-06-28", "2026-11-16"      # 회사 정보 수집 시작, 스크래퍼 개선 이후
SIZE_RATIO = 3                                     # 공고 인원과 이 배수를 넘게 다르면 보고에 표시한다
AGY_MODEL = "gemini-4-hydrogen-low"
AGY_PROMPT = """반드시 search_web 도구만 사용하세요(run_command·파일 도구 금지).
아래 채용공고를 낸 한국 법인의 사업자등록번호(10자리)를 웹 검색으로 찾아주세요.
검색 결과에서 직접 확인한 번호만 답하고, 확인하지 못하면 번호를 지어내지 말고 null로 답하세요.
설명 없이 JSON 한 줄로만 답하세요: {{"business_no": "...", "matched_name": "...", "note": "법인을 고른 이유 한 문장"}}

회사명: {name}
서비스·표시 이름: {display}
근무지 주소: {addr}
직무명: {job}"""
_load_index = nps_csv.load_index
# 그 번호 회사의 다른 이름으로 남기면 안 되는 별도 법인의 이름. 남으면 그 법인의 공고가 이 회사에 붙는다.
NOT_ALIAS = {"1208801280": {"토스뱅크"}}


class AgyFailed(Exception):
    """agy 호출이 실패했다("못 찾음"이라는 답과 다르다)."""


# ── 판단 규칙 ──────────────────────────────────────────────────────────────

def group_of(created_at, site: str) -> int:
    day = str(created_at or "")[:10]
    if day < PERIOD2 or site not in ("wanted", "remember"):
        return 5
    if day >= PERIOD3:
        return 1 if site == "remember" else 2
    return 3 if site == "wanted" else 4


def valid_number(number: str | None) -> bool:
    """사업자번호 10자리와 마지막 검증 숫자."""
    if not number or not re.fullmatch(r"\d{10}", number) or number in fill.FAKE_NUMBERS or len(set(number)) == 1:
        return False
    d = [int(c) for c in number]
    total = sum(a * w for a, w in zip(d, (1, 3, 7, 1, 3, 7, 1, 3, 5))) + d[8] * 5 // 10
    return (10 - total % 10) % 10 == d[9]


def size_differs(posted: str | None, members: int | None) -> bool:
    """공고의 임직원 수 문구("51-300명", "1,200명" 등)와 국민연금 인원이 크게 다른가. 비교할 수 없으면 False."""
    numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?=\s*(?:명|[-~]\s*\d))", posted or "")]
    if not numbers or not members:
        return False
    return members * SIZE_RATIO < min(numbers) or members > max(numbers) * SIZE_RATIO


# ── 준비 ──────────────────────────────────────────────────────────────────

def prepare() -> None:
    conn = sqlite3.connect(app_db.DB_PATH)
    conn.row_factory = sqlite3.Row
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'build_old'").fetchone():
        raise SystemExit("이미 준비된 사본입니다. 처음부터 하려면 사본을 다시 만드세요.")
    if "business_no" in {r["name"] for r in conn.execute("PRAGMA table_info(company_info)")}:
        raise SystemExit("company_info가 이미 새 구조입니다. 옛 구조의 사본이 필요합니다.")
    backup = app_db.DB_PATH.with_name(f"app.db.before-build-{datetime.now():%Y%m%d-%H%M%S}")
    with sqlite3.connect(backup) as dst:
        conn.backup(dst)
    old = migrate.decide_numbers(conn, settings.companies_dir, fetch_wanted=lambda url: None)
    links = conn.execute("SELECT slug, company_info_id FROM posting_raw_versions WHERE id IN "
                         "(SELECT MAX(id) FROM posting_raw_versions GROUP BY slug)").fetchall()
    with conn:
        conn.execute("CREATE TABLE build_old (id INTEGER PRIMARY KEY, number TEXT, row TEXT, posting TEXT)")
        conn.execute("CREATE TABLE build_old_link (slug TEXT PRIMARY KEY, old_id INTEGER)")
        for i in old:
            conn.execute("INSERT INTO build_old VALUES (?, ?, ?, ?)", (
                i["row"]["id"], i["number"], json.dumps(i["row"], ensure_ascii=False),
                json.dumps(i["posting"], ensure_ascii=False)))
        conn.executemany("INSERT INTO build_old_link VALUES (?, ?)",
                         [tuple(r) for r in links if r["company_info_id"] is not None])
        conn.execute("DROP TABLE company_info")
        conn.execute(migrate.NEW_DDL.replace("company_info_new", "company_info"))
        conn.execute("UPDATE posting_raw_versions SET company_info_id = NULL")
    conn.close()
    print(f"옛 회사 {len(old)}곳(저장된 번호 {sum(bool(i['number']) for i in old)}곳)을 치워 두고 빈 company_info를 만들었습니다.")
    print(f"백업: {backup}")


def old_companies() -> dict[str, dict]:
    """{공고 slug: 옛 회사 {row, posting, number}}."""
    with app_db.get_connection() as conn:
        rows = conn.execute("SELECT l.slug, o.number, o.row, o.posting FROM build_old_link l "
                            "JOIN build_old o ON o.id = l.old_id").fetchall()
    return {r["slug"]: {"number": r["number"], "row": json.loads(r["row"]), "posting": json.loads(r["posting"])}
            for r in rows}


# ── 대상 ──────────────────────────────────────────────────────────────────

def companies_in(group: int) -> tuple[list[dict], int]:
    """묶음의 연결 안 된 공고를 회사별로 모은다(저장된 번호가 있으면 번호, 없으면 이름). 번호 있는 회사가 먼저다."""
    old, found, total = old_companies(), {}, 0
    for path in sorted(settings.companies_dir.glob("*.md")):
        slug = path.stem
        record = storage.read_company(slug)
        if record is None:
            continue
        fm = record.frontmatter
        url = fm.source_url or ""
        if group_of(fm.created_at, fill.site_of(url)) != group:
            continue
        total += 1
        linked = app_db.latest_raw_version(slug)
        if linked and linked["company_info_id"] is not None:
            continue
        before = old.get(slug)
        number = before and before["number"]
        key = number or nps.normalize_name(fm.company_name) or nps.normalize_name(fm.display_name) or slug
        company = found.setdefault(key, {"number": number, "postings": [], "old": {}})
        company["postings"].append({"slug": slug, "fm": fm, "url": url, "site": fill.site_of(url)})
        if before:
            company["old"][before["row"]["id"]] = before
    for c in found.values():
        olds = [n for o in c["old"].values()
                for n in [o["row"]["company_name"], *(o["row"]["display_name"] or "").split(app_db.ALIAS_SEP)] if n]
        c["names"] = list(dict.fromkeys(fill.names_of(c["postings"]) + olds))
    return sorted(found.values(), key=lambda c: not c["number"]), total


def preload(names: set[str], prefixes: set[str]) -> None:
    """CSV(약 59만 행)를 회사마다 다시 읽지 않도록, 필요한 행을 한 번에 읽어 두고 그것을 쓴다."""
    month, index = _load_index(latest_csv(), prefixes, frozenset(nps.normalize_name(n) for n in names) - {""})
    nps_csv.load_index = lambda *a, **kw: (month, index)


# ── 번호 찾기 ──────────────────────────────────────────────────────────────

def run_agy(company: dict) -> dict:
    """agy에게 번호를 묻는다. 돌려주는 값은 {business_no(숫자만 또는 None), matched_name, note}."""
    fm = company["postings"][0]["fm"]
    prompt = AGY_PROMPT.format(name=fm.company_name or fm.display_name, display=fm.display_name or "",
                               addr=getattr(fm, "location", None) or "모름", job=fm.job_title or "")
    with tempfile.TemporaryDirectory() as empty:
        try:
            p = subprocess.run(["agy", "--mode", "plan", "--model", AGY_MODEL, "-p=" + prompt], cwd=empty,
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240)
            found = re.search(r"\{.*\}", p.stdout, re.S)
            answer = json.loads(found.group(0)) if p.returncode == 0 and found else None
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            raise AgyFailed(type(e).__name__) from e
    if not isinstance(answer, dict):
        raise AgyFailed(f"답을 읽지 못함(종료 코드 {p.returncode})")
    return {"business_no": re.sub(r"\D", "", str(answer.get("business_no") or "")) or None,
            "matched_name": answer.get("matched_name"), "note": answer.get("note")}


def load_lookups() -> dict:
    path = fill.work_dir() / "lookups.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"agy": {}, "site": {}}


def save_lookups(lookups: dict) -> None:
    (fill.work_dir() / "lookups.json").write_text(json.dumps(lookups, ensure_ascii=False, indent=1), encoding="utf-8")


def agy_key(company: dict) -> str:
    return nps.normalize_name(company["names"][0]) if company["names"] else company["postings"][0]["slug"]


def ask_all(companies: list[dict], lookups: dict, agy) -> None:
    """번호를 모르는 회사를 agy에게 묻고 답을 남긴다. 연달아 실패하면 그만 묻는다."""
    rows = app_db.list_company_rows()
    todo = [c for c in companies if not c["number"] and agy_key(c) not in lookups["agy"]
            and len(company_link._find_by_names(c["names"], rows)) != 1]
    failures = 0
    for i, c in enumerate(todo, 1):
        print(f"agy {i}/{len(todo)} {c['names'][0] if c['names'] else ''}", flush=True)
        try:
            lookups["agy"][agy_key(c)] = agy(c)
        except AgyFailed as e:
            print(f"  실패: {e}", flush=True)
            failures += 1
            if failures >= fill.MAX_CONSECUTIVE_FAILURES:
                print(f"!! agy가 {failures}번 연속 실패해 검색을 멈춥니다.")
                return
            continue
        failures = 0
        save_lookups(lookups)


def check_answer(company: dict, answer: dict | None) -> tuple[str | None, str]:
    """agy 답을 국민연금과 대조한다. 돌려주는 값은 (받은 번호 또는 None, 못 받은 이유)."""
    if answer is None:
        return None, "agy 검색 실패"
    number = answer["business_no"]
    if not number:
        return None, "agy가 번호를 못 찾음"
    if not valid_number(number):
        return None, f"agy 번호 {number}: 검증 숫자가 틀림"
    by_name = nps_csv.lookup_by_names(latest_csv(), company["names"])
    if by_name["status"] == "matched":
        prefix = by_name["nps_data"]["query"]["business_no6"]
        if number[:6] != prefix:
            return None, f"agy 번호 {number}: 국민연금 이름 매칭({prefix})과 앞 6자리가 다름"
    if nps_csv.build_from_csv(latest_csv(), [answer["matched_name"], *company["names"]], number) is None:
        return None, f"agy 번호 {number}({answer['matched_name']}): 국민연금에 그 번호의 사업장이 없음"
    return number, ""


async def ask_site(company: dict, site: fill.Site, lookups: dict, accept: set[str]) -> tuple[dict | None, str]:
    """공고 페이지에서 번호를 읽는다. 돌려주는 값은 (사이트 결과 또는 None, 못 받은 이유). 차단이면 Blocked."""
    result = None
    for posting in fill.site_postings(company["postings"])[:fill.URLS_PER_COMPANY]:
        result = lookups["site"].get(posting["url"])
        if result is None:
            result = await site.company(posting)
            if result["result"] != "error":        # 일시 오류는 남기지 않고 다음에 다시 요청한다
                lookups["site"][posting["url"]] = result
                save_lookups(lookups)
        if result["result"] == "number":
            break
    if result is None:
        return None, "번호를 받을 수 있는 공고 주소가 없음"
    if result["result"] != "number":
        return None, f"사이트에서 번호를 못 받음({result['result']})"
    accepted = accept & {p["slug"] for p in company["postings"]}
    if result["name"] and not fill.same_company([result["name"]], company["names"]) and not accepted:
        return None, (f"사이트의 회사 이름이 다름({result['name']}, {result['info']['business_no']}) "
                      f"— 맞으면 --accept {company['postings'][0]['slug']}")
    return result, ""


# ── 저장 ──────────────────────────────────────────────────────────────────

def create_row(company: dict, number: str, legal_name: str | None, info: dict | None) -> int:
    """번호의 회사 행을 만들거나 찾는다. 옛 행들의 사이트 원본·기업 정보는 그대로 옮긴다."""
    moved = migrate._merged_row([{**o, "number": number} for o in company["old"].values()]) if company["old"] else None
    row = app_db.get_company_row(business_no=number)
    if row:
        if moved:        # 다른 이름으로 먼저 만든 같은 회사 — 이쪽 옛 사이트 원본을 보탠다
            with app_db.get_connection() as conn:
                saved = conn.execute("SELECT source_data FROM company_info WHERE id = ?", (row["id"],)).fetchone()[0]
                merged = {**json.loads(moved["source_data"]), **json.loads(saved or "{}")}
                conn.execute("UPDATE company_info SET source_data = ? WHERE id = ?",
                             (json.dumps(merged, ensure_ascii=False), row["id"]))
                conn.commit()
        return row["id"]
    if moved:
        new = moved
        del new["id"]
        new["display_name"] = app_db.merge_company_aliases(
            new["display_name"], [legal_name, *company["names"]], new["company_name"])
    elif info:
        return app_db.upsert_company_info(**{**info, "company_name": legal_name or company["names"][0]},
                                          aliases=company["names"])
    else:
        main = legal_name or company["names"][0]
        new = {"business_no": number, "company_name": main,
               "display_name": app_db.merge_company_aliases(None, company["names"], main),
               "updated_at": datetime.now().isoformat(timespec="seconds")}
    with app_db.get_connection() as conn:
        row_id = conn.execute(f"INSERT INTO company_info ({', '.join(new)}) VALUES ({', '.join('?' * len(new))})",
                              tuple(new.values())).lastrowid
        conn.commit()
    return row_id


def drop_aliases(company_id: int) -> None:
    row = app_db.get_company_row(company_id)
    wrong = {nps.normalize_name(n) for n in NOT_ALIAS.get(row["business_no"], ())}
    names = (row["display_name"] or "").split(app_db.ALIAS_SEP)
    kept = [n for n in names if nps.normalize_name(n) not in wrong]
    if kept != names:
        with app_db.get_connection() as conn:
            conn.execute("UPDATE company_info SET display_name = ? WHERE id = ?",
                         (app_db.ALIAS_SEP.join(kept) or None, company_id))
            conn.commit()


def link(company: dict, company_id: int, how: str, done: list[dict]) -> None:
    for posting in company["postings"]:
        version = app_db.record_raw_version(posting["slug"], storage.read_raw_text(posting["slug"]) or "")
        app_db.link_raw_version(version, company_id, fill.names_of([posting]))
        fill.finish_link(posting, company_id, how, None)
    drop_aliases(company_id)
    done.append({"company": company, "id": company_id, "how": how})


# ── 실행 ──────────────────────────────────────────────────────────────────

async def run(group: int, use_site: bool, accept: set[str], agy=run_agy) -> int:
    companies, total = companies_in(group)
    if not companies:
        print(f"묶음 {group}: 공고 {total}개, 남은 것이 없습니다.")
        return 0
    lookups = load_lookups()
    names = {n for c in companies for n in c["names"]}
    prefixes = {c["number"][:6] for c in companies if c["number"]}
    ask_all(companies, lookups, agy)
    for answer in (a for c in companies if (a := lookups["agy"].get(agy_key(c)))):
        names |= {answer["matched_name"]} - {None}
        prefixes |= {answer["business_no"][:6]} if answer["business_no"] else set()
    prefixes |= {r["info"]["business_no"][:6] for r in lookups["site"].values() if r.get("info")}
    preload(names, prefixes)

    done, failed, site, stopped = [], [], fill.Site() if use_site else None, ""
    for c in companies:
        number, legal, info, how, reason = c["number"], None, None, "저장된 번호", ""
        if not number:
            known = company_link._find_by_names(c["names"], app_db.list_company_rows())
            if len(known) == 1:
                link(c, known[0], "이미 만든 회사", done)
                continue
            answer = lookups["agy"].get(agy_key(c))
            number, reason = check_answer(c, answer)
            legal, how = answer["matched_name"] if number else None, "agy"
        if not number and site and not stopped:
            try:
                result, reason = await ask_site(c, site, lookups, accept)
            except fill.Blocked as e:
                result, stopped = None, f"차단 신호: {e}"
                reason = stopped
            if result:
                number, info, legal, how = result["info"]["business_no"], result["info"], result["name"], "채용 사이트"
                if number[:6] not in prefixes:
                    prefixes.add(number[:6])
                    preload(names, prefixes)
        if not number:
            failed.append((c, reason))
            for p in c["postings"]:
                fill.write_record({"slug": p["slug"], "company": p["fm"].company_name, "status": "unmatched",
                                   "url": p["url"], "error": reason})
            continue
        link(c, create_row(c, number, legal, info), how, done)
    if site:
        await site.client.aclose()
    report(group, total, done, failed, site, stopped)
    return 1 if stopped else 0


def report(group: int, total: int, done: list[dict], failed: list[tuple], site, stopped: str) -> None:
    def count(companies):
        return sum(len(c["postings"]) for c in companies)

    print(f"\n=== 묶음 {group}: 공고 {total}개 ===")
    print(f"이번에 연결: 공고 {count(d['company'] for d in done)}개 / 회사 {len(done)}곳 {dict(Counter(d['how'] for d in done))}")
    print(f"못 정함: 공고 {count(c for c, _ in failed)}개 / 회사 {len(failed)}곳"
          + (f" · 사이트 요청 {site.requests}번" if site else ""))
    differ, size, no_nps = [], [], []
    for d in done:
        row = app_db.get_company_row(d["id"])
        posting = d["company"]["postings"][0]["fm"]
        names = [row["company_name"], *(nps.workplace_names(row["nps_data"])[:1] if row["nps_data"] else [])]
        if not fill.same_company([posting.company_name], names):
            differ.append(f"{posting.company_name} → {row['company_name']} ({row['business_no']}, {d['how']})")
        if not row["nps_data"]:
            no_nps.append(f"{posting.company_name} ({row['business_no']}, {d['how']})")
            continue
        members = nps.monthly(row["nps_data"])[0]["members"]
        posted = next((o["row"]["employee_count"] for o in d["company"]["old"].values() if o["row"]["employee_count"]),
                      posting.employee_count)
        if size_differs(posted, members):
            size.append(f"{posting.company_name} ({row['business_no']}): 공고 {posted} / 국민연금 {members}명")
    for title, lines in (("공고의 회사명과 다른 이름", differ), ("인원이 크게 다름", size),
                         ("연결했지만 국민연금 값 없음", no_nps),
                         ("못 정함", [f"{c['names'][0]} (공고 {len(c['postings'])}): {r}" for c, r in failed])):
        if lines:
            print(f"\n[{title}] {len(lines)}")
            print("\n".join("  " + line for line in lines))
    if stopped:
        print(f"\n!! 중단: {stopped}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["prepare", "run"])
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--group", type=int, choices=range(1, 6))
    p.add_argument("--site", action="store_true", help="번호를 못 정한 회사만 채용 사이트에 접속한다")
    p.add_argument("--accept", action="append", default=[], help="사이트의 회사 이름이 달라도 받을 공고 slug")
    a = p.parse_args()
    if not (a.data_dir / "IS_COPY").exists():
        raise SystemExit(f"{a.data_dir}에 IS_COPY 파일이 없습니다. 운영 데이터의 사본에만 실행하세요.")
    if a.command == "prepare":
        settings.data_dir = a.data_dir
        app_db.DB_PATH = a.data_dir / "app.db"
        prepare()
        return 0
    if a.group is None:
        p.error("run에는 --group이 필요합니다.")
    fill.use_data_dir(a.data_dir)
    return asyncio.run(run(a.group, a.site, set(a.accept)))


if __name__ == "__main__":
    sys.exit(main())
