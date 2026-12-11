"""build_company_info로 만든 company_info를 다른 데이터 폴더(운영·dev)에 옮기는 일회용 스크립트.

  python3 -m scripts.swap_company_info --from 사본 --to 대상data            # 미리보기(아무것도 안 바꿈)
  python3 -m scripts.swap_company_info --from 사본 --to 대상data --apply

바꾸는 것: company_info 표(통째 교체), posting_raw_versions의 회사 연결, 공고 파일의 임직원 수·국민연금 값.
--apply는 먼저 대상의 app.db와 companies 폴더를 백업한다. 대상 서버를 멈추고 실행하고, 대상의 코드는 새
company_info 구조를 쓰는 버전이어야 한다. 컨테이너가 만든 파일은 소유자가 root라, 서버 데이터에는 컨테이너 안에서 돌린다.

사본을 만든 뒤 대상에서 원문이 달라진 공고는 연결하지 않고 목록으로 알린다.
"""
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from config import settings
from scripts import migrate_company_info as migrate
from services import app_db, pension_file

LATEST = "SELECT slug, id, content_hash, collected_at, raw_text, company_info_id FROM posting_raw_versions " \
         "WHERE id IN (SELECT MAX(id) FROM posting_raw_versions GROUP BY slug)"


def plan(source: sqlite3.Connection, target: sqlite3.Connection) -> dict:
    """대상에서 할 일: update[(대상 줄 id, 회사 id)], insert[사본의 줄], changed[slug], missing[slug]."""
    mine = {r["slug"]: r for r in target.execute(LATEST)}
    out = {"update": [], "insert": [], "changed": [], "missing": []}
    for r in source.execute(LATEST):
        if r["company_info_id"] is None:
            continue
        now = mine.get(r["slug"])
        if now is None:
            out["missing"].append(r["slug"])        # 대상에 원문 버전이 없는 공고(파일이 있으면 아래에서 넣는다)
        elif now["content_hash"] == r["content_hash"]:
            out["update"].append((now["id"], r["company_info_id"]))
        elif source.execute("SELECT 1 FROM posting_raw_versions WHERE slug = ? AND content_hash = ?",
                            (r["slug"], now["content_hash"])).fetchone():
            out["insert"].append(r)                 # 사본을 만들 때 새로 남긴 원문 버전
        else:
            out["changed"].append(r["slug"])
    return out


def swap(source_dir: Path, target_dir: Path, do_apply: bool) -> int:
    for d in (source_dir, target_dir):
        if not (d / "app.db").exists() or not (d / "companies").is_dir():
            raise SystemExit(f"{d}에 app.db와 companies 폴더가 있어야 합니다.")
    if source_dir.resolve() == target_dir.resolve():
        raise SystemExit("--from과 --to가 같습니다.")
    source = sqlite3.connect(f"file:{source_dir / 'app.db'}?mode=ro", uri=True)
    target = sqlite3.connect(target_dir / "app.db", isolation_level=None)
    source.row_factory = target.row_factory = sqlite3.Row
    columns = [r["name"] for r in source.execute("PRAGMA table_info(company_info)")]
    if "business_no" not in columns:
        raise SystemExit("--from의 company_info가 새 구조가 아닙니다.")
    companies = source.execute("SELECT * FROM company_info ORDER BY id").fetchall()
    todo = plan(source, target)
    files = {p.stem for p in (target_dir / "companies").glob("*.md")}
    for slug in list(todo["missing"]):
        if slug in files:
            todo["insert"].append(source.execute(LATEST + " AND slug = ?", (slug,)).fetchone())
            todo["missing"].remove(slug)
    print(f"회사 {len(companies)}곳 · 공고 연결 {len(todo['update']) + len(todo['insert'])}개"
          f"(원문 버전 추가 {len(todo['insert'])}개)")
    known = {r["slug"] for r in source.execute(LATEST)}
    todo["new"] = sorted(r["slug"] for r in target.execute(LATEST) if r["slug"] not in known)
    for key, label in (("changed", "사본 이후 원문이 달라져 연결하지 않는 공고"), ("missing", "대상에 없는 공고"),
                       ("new", "사본에 없는 공고(회사 연결이 비게 됨)")):
        if todo[key]:
            print(f"{label} {len(todo[key])}개:", *todo[key], sep="\n  ")
    if not do_apply:
        print("미리보기입니다. 옮기려면 --apply.")
        return 0

    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    backup_db = target_dir / f"app.db.before-swap-{stamp}"
    with sqlite3.connect(backup_db) as dst:
        target.backup(dst)
    shutil.copytree(target_dir / "companies", target_dir / f"companies.before-swap-{stamp}")
    target.execute("BEGIN")
    try:
        target.execute("DROP TABLE IF EXISTS company_info")
        target.execute(migrate.NEW_DDL.replace("company_info_new", "company_info"))
        target.executemany(
            f"INSERT INTO company_info ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            [tuple(c) for c in companies])
        target.execute("UPDATE posting_raw_versions SET company_info_id = NULL")
        target.executemany("UPDATE posting_raw_versions SET company_info_id = ? WHERE id = ?",
                           [(company, version) for version, company in todo["update"]])
        target.executemany(
            "INSERT INTO posting_raw_versions (slug, collected_at, content_hash, raw_text, company_info_id) "
            "VALUES (?, ?, ?, ?, ?)",
            [(r["slug"], r["collected_at"], r["content_hash"], r["raw_text"], r["company_info_id"])
             for r in todo["insert"]])
        target.execute("COMMIT")
    except Exception:
        target.execute("ROLLBACK")
        raise
    target.close()

    settings.data_dir = target_dir
    app_db.DB_PATH = target_dir / "app.db"
    changed = sum(pension_file.apply_company(c["id"]) for c in companies)
    print(f"완료: 공고 파일 {changed}개에 국민연금 값을 넣었습니다.\n백업: {backup_db}, companies.before-swap-{stamp}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--from", dest="source", type=Path, required=True)
    p.add_argument("--to", dest="target", type=Path, required=True)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    sys.exit(swap(a.source, a.target, a.apply))
