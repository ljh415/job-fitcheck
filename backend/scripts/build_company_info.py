"""교체용 company_info를 네트워크 없이 만드는 일회용 스크립트(1차). 채용 사이트·API·LLM을 부르지 않는다.

운영 데이터의 "사본"(IS_COPY 파일이 있는 폴더)에만 돌린다. 입력은 옛 구조의 app.db, 공고 파일, 국민연금 CSV다.

  1) 기존 회사를 새 구조로 옮긴다. 번호는 저장된 원본에서 읽고(리멤버·점핏), 없으면(원티드) 같은 이름의 옮길 회사,
     그다음 CSV에서 전국에 한 곳일 때 앞 6자리 번호를 쓴다. 그래도 없으면 "미확인-옛id"로 두어 행·공고 연결·사이트
     원본을 남긴다(번호는 2차에서 사이트로 확인).
  2) 연결 없는 공고를 저장된 회사 이름, 그다음 CSV 이름으로 잇는다. 못 이은 공고는 results.jsonl에 unmatched로
     남겨 2차(fill_company_info run --retry unmatched)가 이어받는다.

CSV로 찾은 회사의 인원이 공고에 적힌 인원과 크게 다르면 같은 이름의 다른 회사로 보고 쓰지 않는다.
국민연금 값은 당월 한 달분이다(12개월은 fill_company_info months).

  python3 -m scripts.build_company_info --data-dir 사본
"""
import argparse
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import storage
from config import settings
from scripts import fill_company_info as fill
from scripts import migrate_company_info as migrate
from services import app_db, company_link, nps, nps_csv, pension_file
from services.nps_download import latest_csv

SIZE_RATIO = 3          # 국민연금 인원이 공고 인원의 1/3 미만이거나 3배 초과면 다른 회사로 본다


def size_differs(posted: str | None, members: int | None) -> bool:
    """공고의 임직원 수 문구("51-300명", "1,200명" 등)와 국민연금 인원이 크게 다른가. 비교할 수 없으면 False."""
    numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?=\s*(?:명|[-~]\s*\d))", posted or "")]
    if not numbers or not members:
        return False
    return members * SIZE_RATIO < min(numbers) or members > max(numbers) * SIZE_RATIO


def csv_lookup(names: list[str | None], posted_size: str | None, rejected: list[str]) -> dict:
    """CSV 이름 검색(전국에 한 곳일 때만). 인원이 크게 다르면 버리고 이유를 rejected에 적는다."""
    got = nps_csv.lookup_by_names(latest_csv(), names)
    if got["status"] == "matched":
        members = nps.monthly(got["nps_data"])[0]["members"]
        if size_differs(posted_size, members):
            rejected.append(f"{names[0]}: 공고 {posted_size} / 국민연금 {members}명")
            return {"status": "size_differs", "nps_data": None}
    return got


def load_csv_once(names: set[str], prefixes: set[str]) -> None:
    """CSV(약 59만 행)를 회사마다 다시 읽지 않도록, 필요한 행을 한 번에 읽어 두고 이 실행 동안 그것을 쓴다."""
    month, index = nps_csv.load_index(latest_csv(), prefixes, frozenset(names))
    nps_csv.load_index = lambda *a, **kw: (month, index)


# ── 1) 기존 회사 옮기기 ─────────────────────────────────────────────────────

def old_names(row: dict) -> list[str]:
    return [n for n in [row["company_name"], *(row["display_name"] or "").split("|")] if n]


def decide_offline(conn) -> tuple[list[dict], Counter, list[str]]:
    """이전 스크립트의 판단에, 번호를 못 얻은 행(원티드)을 접속 없이 채우는 규칙을 더한다."""
    rows = migrate.decide_numbers(conn, settings.companies_dir, fetch_wanted=lambda url: None)
    how, rejected = Counter(), []
    numbered = [i for i in rows if i["action"] in ("keep", "merge")]
    how["저장된 번호"] = len(numbered)
    for info in [i for i in rows if i["action"] == "fail"]:
        row = info["row"]
        keys = {nps.normalize_name(n) for n in old_names(row)} - {""}
        same = [i for i in numbered if keys & {nps.normalize_name(n) for n in old_names(i["row"])}]
        if len({i["number"] for i in same}) == 1:
            number, label = same[0]["number"], "같은 이름의 회사에 합침"
        else:
            got = csv_lookup(old_names(row), row["employee_count"], rejected)
            if got["status"] == "matched":
                masked = str(nps.workplace_parts(got["nps_data"])[0]["workplace_rows"][0]["bzowrRgstNo"])
                taken = any(i["number"] == masked for i in numbered)    # 앞 6자리가 같은 다른 회사
                number, label = (None, "번호 겹침") if taken else (masked, "CSV 이름(앞 6자리)")
            else:
                number, label = None, "못 찾음"
        info["number"], info["action"] = number or f"미확인-{row['id']}", "keep"
        how[label] += 1
        numbered.append(info)
    # 같은 번호는 가장 작은 옛 id 하나로 합친다
    keeper: dict[str, int] = {}
    for info in sorted(numbered, key=lambda i: i["row"]["id"]):
        first = keeper.setdefault(info["number"], info["row"]["id"])
        info["action"] = "keep" if first == info["row"]["id"] else "merge"
    return rows, how, rejected


def csv_values(rows: list[dict]) -> dict[str, dict]:
    """번호가 있는 회사의 국민연금 당월 값(이전 스크립트가 받는 모양)."""
    groups: dict[str, list[dict]] = {}
    for i in rows:
        if i["action"] in ("keep", "merge"):
            groups.setdefault(i["number"], []).append(i)
    out = {}
    for number, infos in groups.items():
        names = list(dict.fromkeys(n for i in infos for n in old_names(i["row"])))
        data = nps_csv.build_from_csv(latest_csv(), names, number)
        out[number] = {"status": "matched" if data else "none", "nps_data": data}
    return out


def move_companies(db: Path) -> tuple[Counter, list[str], int]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows, how, rejected = decide_offline(conn)
    values = csv_values(rows)
    before = {r[0]: r[1] for r in conn.execute("SELECT id, company_info_id FROM posting_raw_versions")}
    migrate.apply(conn, rows, values)
    problems = migrate.verify(conn, rows, before, values)
    conn.close()
    if problems:
        raise SystemExit("옮기기 검증 실패:\n  " + "\n  ".join(problems))
    return how, rejected, sum(1 for v in values.values() if v["status"] == "matched")


# ── 2) 연결 없는 공고 잇기 ──────────────────────────────────────────────────

def link_postings() -> tuple[Counter, list[str]]:
    how, rejected = Counter(), []
    for group in fill.pending_groups(set()):
        known = company_link._find_by_names(fill.names_of(group), app_db.list_company_rows())
        if len(known) == 1:
            fill.link_all(group, known[0], "saved_name")
            how["저장된 회사 이름"] += len(group)
            continue
        for posting in group:
            version = app_db.record_raw_version(posting["slug"], storage.read_raw_text(posting["slug"]) or "")
            seen = []
            status, company_id = company_link.link_posting(
                version, posting["slug"], posting["fm"],
                lambda names: seen.append(csv_lookup(names, posting["fm"].employee_count, rejected)) or seen[0])
            if company_id is None:
                reason = seen[0]["status"] if seen else "저장된 회사 여럿"
                reason = {"ambiguous": "같은 이름 여러 곳", "none": "CSV에 없음", "size_differs": "인원이 크게 다름",
                          "matched": "앞 6자리 겹침"}.get(reason, reason)
                fill.write_record({"slug": posting["slug"], "company": posting["fm"].company_name,
                                   "status": "unmatched", "url": posting["url"], "error": reason})
                how[f"못 이음: {reason}"] += 1
            else:
                fill.finish_link(posting, company_id, "name", None)
                how["CSV 이름" if status == "created" else "저장된 회사 이름"] += 1
    return how, rejected


# ── 실행 ──────────────────────────────────────────────────────────────────

def build(data_dir: Path) -> None:
    if not (data_dir / "IS_COPY").exists():
        raise SystemExit(f"{data_dir}에 IS_COPY 파일이 없습니다. 운영 데이터의 사본에만 실행하세요.")
    settings.data_dir = data_dir
    app_db.DB_PATH = data_dir / "app.db"
    if latest_csv() is None:
        raise SystemExit(f"{data_dir / 'nps'}에 국민연금 CSV가 없습니다.")
    with app_db.get_connection() as conn:
        if "business_no" in {r["name"] for r in conn.execute("PRAGMA table_info(company_info)")}:
            raise SystemExit("이미 새 구조입니다. 처음부터 하려면 사본을 다시 만드세요.")
        backup = data_dir / f"app.db.before-build-{datetime.now():%Y%m%d-%H%M%S}"
        with sqlite3.connect(backup) as dst:
            conn.backup(dst)
        old = list(map(dict, conn.execute("SELECT * FROM company_info")))

    names, prefixes = set(), set()
    for row in old:
        names |= {nps.normalize_name(n) for n in old_names(row)}
        for payload in (row.get("company_payload"), row.get("posting_company_payload")):
            for found in re.findall(r'"(?:businessCode|serialNumber|registration_number)":\s*"?([\d-]{10,})', payload or ""):
                prefixes.add(re.sub(r"\D", "", found)[:6])
    for path in settings.companies_dir.glob("*.md"):
        record = storage.read_company(path.stem)
        if record:
            names |= {nps.normalize_name(n) for n in (record.frontmatter.company_name, record.frontmatter.display_name)}
    load_csv_once(names - {""}, prefixes)

    moved, rejected_old, with_nps = move_companies(app_db.DB_PATH)
    linked, rejected_new = link_postings()
    for row in app_db.list_company_rows():      # 원래 연결돼 있던 공고의 파일에도 값을 넣는다
        pension_file.apply_company(row["id"])
    report(len(old), moved, with_nps, linked, rejected_old + rejected_new, backup)


def report(old_count: int, moved: Counter, with_nps: int, linked: Counter, rejected: list[str], backup: Path) -> None:
    rows = app_db.list_company_rows()
    with app_db.get_connection() as conn:
        connected = conn.execute(
            "SELECT COUNT(*) FROM posting_raw_versions WHERE company_info_id IS NOT NULL AND id IN "
            "(SELECT MAX(id) FROM posting_raw_versions GROUP BY slug)").fetchone()[0]
    total = len(list(settings.companies_dir.glob("*.md")))
    print(f"\n=== 1) 기존 회사 {old_count}곳 옮기기 ===")
    for label, n in moved.items():
        print(f"  {label}: {n}")
    print(f"  국민연금 당월 값이 들어간 회사: {with_nps}")
    print(f"\n=== 2) 연결 없던 공고 {sum(linked.values())}개 ===")
    for label, n in linked.most_common():
        print(f"  {label}: {n}")
    print("\n=== 결과 ===")
    print(f"  company_info {len(rows)}행 (전체 번호 {sum(r['business_no'].isdigit() for r in rows)}, "
          f"앞 6자리 {sum(r['business_no'].endswith('****') for r in rows)}, "
          f"미확인 {sum(r['business_no'].startswith('미확인') for r in rows)}), 국민연금 값 {sum(bool(r['nps_data']) for r in rows)}")
    filled = sum(bool((r := storage.read_company(p.stem)) and r.frontmatter.pension) for p in settings.companies_dir.glob("*.md"))
    print(f"  공고 {total}개 중 회사 연결 {connected}개, 파일에 국민연금 값 {filled}개")
    unknown = [r["company_name"] for r in rows if r["business_no"].startswith("미확인")]
    if unknown:
        print(f"\n번호 미확인 회사: {', '.join(unknown)}")
    if rejected:
        print("\n인원이 크게 달라 쓰지 않은 것:")
        for line in rejected:
            print(f"  {line}")
    print(f"\n옮기기 전 백업: {backup}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, required=True)
    build(p.parse_args().data_dir)
    sys.exit(0)
