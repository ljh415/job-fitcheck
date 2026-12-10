"""회사 연결이 없는 옛 공고에 company_info 행을 만들어 잇는 일회용 스크립트. LLM은 쓰지 않는다.

운영 데이터의 "사본"에만 돌린다(폴더에 IS_COPY 파일이 있어야 실행된다). 회사 표 이전(migrate_company_info)을 먼저
끝내야 한다. 공고 원문·분석·점수는 그대로이고, 바뀌는 것은 company_info, 공고의 회사 연결(posting_raw_versions),
공고 파일의 임직원 수·국민연금 값이다.

채용 사이트에 차단되면 평소 공고 등록까지 막히므로(운영과 같은 IP) 요청마다 무작위로 쉬고, 403·429가 오면
즉시 끝낸다. 한 번 실행하면 회사 --limit곳만 처리하고 끝난다.

  python3 -m scripts.fill_company_info plan   --data-dir 사본        # 접속 없이 대상과 예상 요청 수만 본다
  python3 -m scripts.fill_company_info run    --data-dir 사본 --only local --limit 999   # 접속 없는 회사 먼저
  python3 -m scripts.fill_company_info run    --data-dir 사본 --only site --limit 5
  python3 -m scripts.fill_company_info run    --data-dir 사본 --limit 20 --retry retry,unmatched
  python3 -m scripts.fill_company_info months --data-dir 사본 --limit 20   # 국민연금 12개월치(채용 사이트 접속 없음)

기록: 사본/fill_company_info/results.jsonl(공고마다 한 줄, 마지막 줄이 현재 상태), pages/(번호를 못 읽은 페이지 원본).
상태: linked(연결) | unmatched(못 찾음) | mismatch(페이지의 회사 이름이 달라 보류) | retry(일시 오류) | blocked(차단).
"""
import argparse
import asyncio
import json
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

import storage
from config import settings
from scripts.migrate_company_info import BLOCK_CODES, DELAY_SECONDS, Blocked
from services import app_db, company_link, nps, nps_csv, nps_fill, pension_file
from services.nps_download import latest_csv
from services.scraper import jumpit, remember, wanted
from services.scraper.common import _HEADERS, _safe_get, business_no

MAX_CONSECUTIVE_FAILURES = 3          # 이만큼 연달아 실패하면 사이트 구조 변경이나 장애로 보고 끝낸다
URLS_PER_COMPANY = 2                  # 한 회사에서 첫 공고가 안 되면 다른 공고 주소로 한 번 더 시도
FAKE_NUMBERS = {"1234567890"}         # 사이트가 번호 자리에 넣는 자리표시 값(그대로 쓰면 다른 회사끼리 합쳐진다)
_TRANSPORT = None                     # 점검 스크립트가 가짜 응답을 끼워 넣는 자리


class Stop(Exception):
    """이번 실행을 여기서 끝내야 한다."""


# ── 대상 고르기 ────────────────────────────────────────────────────────────

def site_of(url: str) -> str:
    if wanted.is_wanted_host(url):
        return "wanted"
    if "rememberapp.co.kr" in url:
        return "remember"
    if jumpit.is_jumpit_host(url):
        return "jumpit"
    return "etc" if url else "none"


def work_dir() -> Path:
    path = settings.data_dir / "fill_company_info"
    (path / "pages").mkdir(parents=True, exist_ok=True)
    return path


def last_status() -> dict[str, str]:
    """공고별 마지막 기록의 상태."""
    path = work_dir() / "results.jsonl"
    if not path.exists():
        return {}
    return {r["slug"]: r["status"] for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def write_record(record: dict) -> None:
    # 중간에 끊겨도 이어서 돌릴 수 있게 한 건마다 바로 남긴다
    with open(work_dir() / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"), **record}, ensure_ascii=False) + "\n")


def pending_groups(retry: set[str]) -> list[list[dict]]:
    """처리할 공고를 회사(이름)별로 묶는다. 같은 회사는 사이트에 한 번만 접속하면 된다.
    이미 연결된 공고는 빠지고, 기록이 있는 공고는 상태가 retry에 있을 때만(차단으로 끊긴 것은 항상) 다시 한다."""
    done = last_status()
    groups: dict[str, list[dict]] = {}
    for path in sorted(settings.companies_dir.glob("*.md")):
        slug = path.stem
        link = app_db.latest_raw_version(slug)
        if link and link["company_info_id"] is not None:
            continue
        if slug in done and done[slug] != "blocked" and done[slug] not in retry:
            continue
        record = storage.read_company(slug)
        if record is None:
            continue
        fm = record.frontmatter
        key = nps.normalize_name(fm.company_name) or nps.normalize_name(fm.display_name) or slug
        url = fm.source_url or ""
        groups.setdefault(key, []).append({"slug": slug, "fm": fm, "url": url, "site": site_of(url)})
    return list(groups.values())


def names_of(group: list[dict]) -> list[str]:
    return list(dict.fromkeys(n.strip() for p in group for n in (p["fm"].company_name, p["fm"].display_name) if n and n.strip()))


def site_postings(group: list[dict]) -> list[dict]:
    """사업자번호를 받을 수 있는 공고. 원티드는 요청 한 번이면 돼서 먼저 쓴다."""
    order = {"wanted": 0, "jumpit": 1, "remember": 2}
    return sorted((p for p in group if p["site"] in order), key=lambda p: order[p["site"]])


def same_company(a: list[str | None], b: list[str | None]) -> bool:
    """두 이름 묶음에 같거나 서로 포함하는 이름이 하나라도 있는가."""
    xs, ys = ({nps.normalize_name(n) for n in names} - {""} for names in (a, b))
    return any(x in y or y in x for x in xs for y in ys)


def needs_site(group: list[dict], rows: list[dict]) -> bool:
    """채용 사이트에 접속해야 하는 회사인가. 저장된 회사와 이름이 맞거나 번호를 받을 주소가 없으면 접속하지 않는다."""
    return len(company_link._find_by_names(names_of(group), rows)) != 1 and bool(site_postings(group))


def select(groups: list[list[dict]], only: str) -> list[list[dict]]:
    """only: ""(전부) | "local"(접속 없이 끝나는 회사) | "site"(접속하는 회사)."""
    if not only:
        return groups
    rows = app_db.list_company_rows()
    return [g for g in groups if needs_site(g, rows) == (only == "site")]


# ── 채용 사이트 접속 ────────────────────────────────────────────────────────

class Site:
    """요청 앞에서 쉬고, 모든 응답 코드를 지켜본다.
    사이트별 수집 함수는 기업 페이지 오류를 삼키기 때문에, 차단 여부는 함수 결과가 아니라 응답 코드로 판단해야 한다."""

    def __init__(self):
        self.requests = 0
        self.codes: list[int] = []
        self.client = httpx.AsyncClient(
            headers=_HEADERS, timeout=20, transport=_TRANSPORT,
            event_hooks={"request": [self._pause], "response": [self._watch]})

    async def _pause(self, request):
        self.requests += 1
        await asyncio.sleep(random.uniform(*DELAY_SECONDS))

    async def _watch(self, response):
        self.codes.append(response.status_code)

    async def company(self, posting: dict) -> dict:
        """공고 주소 하나에서 회사를 읽는다. 돌려주는 result:
        number(번호 받음) | gone(공고 없음) | no_number(읽었지만 번호 없음) | unreadable(내용을 못 읽음) | error(응답 오류)."""
        self.codes.clear()
        html, out = "", {"url": posting["url"], "result": "error", "info": None, "name": None, "error": ""}
        try:
            response = await _safe_get(self.client, posting["url"])
            html = response.text
            if response.status_code in (404, 410):
                out["result"] = "gone"
            elif response.status_code < 400:
                await self._parse(posting, html, out)
        except ValueError as e:      # 수집 함수가 "공고 정보를 찾을 수 없음"으로 거부
            out["result"], out["error"] = "unreadable", str(e)[:200]
        except Exception as e:       # 시간 초과·연결 오류 등
            out["error"] = f"{type(e).__name__}: {e}"[:200]
        out["http"] = list(self.codes)
        if BLOCK_CODES & set(self.codes):
            raise Blocked(f"{posting['url']} 응답 {self.codes}")
        if out["result"] in ("unreadable", "no_number") and html:
            # 원인을 볼 때 사이트에 다시 접속하지 않도록 원본을 남긴다
            (work_dir() / "pages" / f"{posting['slug']}.html").write_text(html, encoding="utf-8")
        return out

    async def _parse(self, posting: dict, html: str, out: dict) -> None:
        if posting["site"] == "wanted":
            # 번호가 공고 페이지에 있어 기업 페이지는 받지 않는다
            _, company_id, company = wanted._parse_wanted(html)
            if not company:
                out["result"] = "unreadable"
                return
            out["name"] = company.get("company_name")
            number = business_no(company.get("registration_number"))
            info = {"business_no": number, "source": "wanted",
                    "source_url": f"https://www.wanted.co.kr/company/{company_id}",
                    "company_payload": None, "posting_company_payload": company}
        else:
            module = remember if posting["site"] == "remember" else jumpit
            text, info = await module.fetch(self.client, posting["url"], html)
            if info is None:
                out["result"], out["error"] = "unreadable", "기업 페이지를 읽지 못함"
                return
            found = re.search(r"^회사명: *(.+)$", text, re.MULTILINE)
            out["name"] = found.group(1).strip() if found else None
            number = info.get("business_no")
        if not number or number in FAKE_NUMBERS or len(set(number)) == 1:
            out["result"] = "no_number"
        else:
            out["result"], out["info"] = "number", info


# ── 저장 ──────────────────────────────────────────────────────────────────

def finish_link(posting: dict, company_id: int, how: str, site: dict | None) -> None:
    """연결이 실제로 저장됐는지 확인하고, 국민연금 당월 값과 공고 파일을 채운 뒤 기록한다."""
    slug = posting["slug"]
    link = app_db.latest_raw_version(slug)
    if not link or link["company_info_id"] != company_id:
        raise Stop(f"연결이 저장되지 않았습니다: {slug} (기대 {company_id}, 실제 {link})")
    row = app_db.get_company_row(company_id)
    if not row["nps_data"] and nps_fill.fill_current_month(row):
        row = app_db.get_company_row(company_id)
    pension_file.apply(slug)
    data = row["nps_data"]
    write_record({
        "slug": slug, "company": posting["fm"].company_name, "status": "linked", "how": how, "company_id": company_id,
        "business_no": row["business_no"], "saved_name": row["company_name"],
        "workplace": nps.workplace_names(data)[0] if data else None,
        "employees": nps.employee_count_text(data) if data else None,
        "url": posting["url"], "http": site and site.get("http"),
    })


def link_all(group: list[dict], company_id: int, how: str, site: dict | None = None) -> None:
    for posting in group:
        app_db.record_raw_version(posting["slug"], storage.read_raw_text(posting["slug"]) or "", company_id)
        finish_link(posting, company_id, how, site)


def link_by_name(group: list[dict], site: dict | None) -> None:
    """번호가 없는 공고: 지금 etc 공고 등록과 같은 규칙(저장된 회사 이름, 없으면 CSV에서 전국에 한 곳)."""
    csv_path = latest_csv()
    for posting in group:
        version = app_db.record_raw_version(posting["slug"], storage.read_raw_text(posting["slug"]) or "")
        status, company_id = company_link.link_posting(
            version, posting["slug"], posting["fm"], lambda names: nps_csv.lookup_by_names(csv_path, names))
        if company_id is None:
            write_record({"slug": posting["slug"], "company": posting["fm"].company_name, "status": "unmatched",
                          "url": posting["url"], "site_result": site and site["result"], "error": status})
        else:
            finish_link(posting, company_id, "name", site)


def record_group(group: list[dict], status: str, site: dict) -> None:
    for posting in group:
        write_record({"slug": posting["slug"], "company": posting["fm"].company_name, "status": status,
                      "url": site["url"], "site_result": site["result"], "page_name": site["name"],
                      "business_no": (site["info"] or {}).get("business_no"), "http": site.get("http"), "error": site["error"]})


async def handle(group: list[dict], site: Site, accept: set[str]) -> str:
    """회사 하나(공고 묶음)를 처리한다. 돌려주는 값은 연속 실패를 세기 위한 결과: ok | fail | skip."""
    names = names_of(group)
    rows = app_db.list_company_rows()
    known = company_link._find_by_names(names, rows)
    if len(known) == 1:                        # 이미 저장된 회사 — 접속할 필요가 없다
        link_all(group, known[0], "saved_name")
        return "skip"
    candidates = site_postings(group)[:URLS_PER_COMPANY]
    if not candidates:                         # 그 밖의 사이트, 주소 없음
        link_by_name(group, None)
        return "skip"

    result = None
    for posting in candidates:
        try:
            result = await site.company(posting)
        except Blocked as e:
            record_group(group, "blocked", {"url": posting["url"], "result": "blocked", "name": None,
                                            "info": None, "http": list(site.codes), "error": str(e)})
            raise
        if result["result"] == "number":
            break

    if result["result"] in ("gone", "no_number"):
        link_by_name(group, result)
        return "ok" if result["result"] == "no_number" else "skip"
    if result["result"] != "number":
        record_group(group, "retry", result)
        return "fail"

    info, page_name = result["info"], result["name"]
    existing = app_db.get_company_row(business_no=info["business_no"])
    expected = names + ([existing["company_name"], *(existing["display_name"] or "").split(app_db.ALIAS_SEP)] if existing else [])
    if page_name and not same_company([page_name], expected) and not accept & {p["slug"] for p in group}:
        record_group(group, "mismatch", result)
        return "ok"
    if existing:                               # 저장해 둔 사이트 원본을 덮어쓰지 않고 연결만 한다
        company_id = existing["id"]
    else:
        company_id = app_db.upsert_company_info(**{**info, "company_name": page_name or names[0]}, aliases=names)
    link_all(group, company_id, "number", result)
    return "ok"


# ── 명령 ──────────────────────────────────────────────────────────────────

def plan(retry: set[str]) -> None:
    rows = app_db.list_company_rows()
    saved = by_site = by_name = postings = requests = 0
    for group in pending_groups(retry):
        postings += len(group)
        if len(company_link._find_by_names(names_of(group), rows)) == 1:
            saved += 1
        elif site_postings(group):
            by_site += 1
            requests += 2 if site_postings(group)[0]["site"] != "wanted" else 1
        else:
            by_name += 1
    total = saved + by_site + by_name
    print(f"남은 공고 {postings}개 / 회사 {total}곳")
    print(f"  저장된 회사에 바로 연결 {saved}곳 · 사이트 접속 {by_site}곳(예상 요청 {requests}번) · 이름으로 {by_name}곳")


async def run(limit: int, retry: set[str], accept: set[str], only: str = "") -> int:
    groups = select(pending_groups(retry), only)
    batch = groups[:limit]
    before = len(app_db.list_company_rows())
    site, failures, stopped = Site(), 0, ""
    start = len((work_dir() / "results.jsonl").read_text(encoding="utf-8").splitlines()) if last_status() else 0
    try:
        for i, group in enumerate(batch, 1):
            bar = "#" * (20 * i // len(batch))
            print(f"[{bar:<20}] {i}/{len(batch)} {names_of(group)[:1]}", flush=True)
            outcome = await handle(group, site, accept)
            failures = failures + 1 if outcome == "fail" else (0 if outcome == "ok" else failures)
            if failures >= MAX_CONSECUTIVE_FAILURES:
                raise Stop(f"{failures}곳 연속 실패")
    except Blocked as e:
        stopped = f"차단 신호: {e}"
    except Stop as e:
        stopped = str(e)
    finally:
        await site.client.aclose()
    report(start, len(app_db.list_company_rows()) - before, site.requests, len(select(pending_groups(retry), only)), stopped)
    return 1 if stopped else 0


def report(start: int, new_companies: int, requests: int, remaining: int, stopped: str) -> None:
    path = work_dir() / "results.jsonl"
    records = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()[start:]] if path.exists() else []
    print(f"\n=== 이번 묶음: 공고 {len(records)}개 · 새 회사 {new_companies}곳 · 사이트 요청 {requests}번 ===")
    if stopped:
        print(f"!! 중단: {stopped}")
    for status in ("linked", "unmatched", "mismatch", "retry", "blocked"):
        chosen = [r for r in records if r["status"] == status]
        if not chosen:
            continue
        print(f"\n[{status}] {len(chosen)}개")
        for r in chosen:
            if status == "linked":
                differs = "" if same_company([r["company"]], [r["workplace"] or r["saved_name"]]) else "  ← 이름 다름, 확인"
                print(f"  {r['company']} → {r['saved_name']} ({r['business_no']}, {r['employees'] or '국민연금 없음'}, {r['how']}){differs}")
            else:
                print(f"  {r['company']} | {r.get('site_result')} {r.get('http') or ''} {r.get('page_name') or ''} {r.get('error') or ''}")
    print(f"\n남은 회사 {remaining}곳")


def months(limit: int, lookup=nps.lookup_names, wait=time.sleep) -> int:
    """국민연금 값이 12개월이 안 되는 회사를 API로 채운다. 채용 사이트에는 접속하지 않는다.
    국민연금에서 못 찾은 회사는 months_not_found.json에 남겨 다음 실행에서 건너뛴다. API 호출 실패는 남기지 않고
    다시 시도하며, 연달아 나면 멈춘다."""
    if not settings.data_go_kr_api_key:
        print("DATA_GO_KR_API_KEY가 없습니다.")
        return 1
    path = work_dir() / "months_not_found.json"
    not_found = set(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else set()
    rows = [r for r in app_db.list_company_rows() if r["id"] not in not_found and nps_fill._needs_months(r["nps_data"])]
    failures = 0
    for i, row in enumerate(rows[:limit], 1):
        answered = []

        def counted(names, number, **extra):
            got = lookup(names, number, **extra)    # 호출 실패(NpsError)면 아래 줄에 오지 않는다
            answered.append(got)
            return got

        status = nps_fill.fill_months(row, lookup=counted, wait=wait)
        pension_file.apply_company(row["id"])
        print(f"{i}/{min(limit, len(rows))} {row['company_name']}: {status}", flush=True)
        if status == nps_fill.FAILED and answered:      # API는 답했는데 사업장을 못 정함
            not_found.add(row["id"])
            path.write_text(json.dumps(sorted(not_found)), encoding="utf-8")
        failures = failures + 1 if status == nps_fill.FAILED and not answered else 0
        if failures >= MAX_CONSECUTIVE_FAILURES:
            print(f"!! 중단: API 호출 {failures}곳 연속 실패")
            return 1
    print(f"남은 회사 {max(len(rows) - limit, 0)}곳 · 지금까지 국민연금에서 못 찾은 회사 {len(not_found)}곳")
    return 0


def use_data_dir(path: Path) -> None:
    """사본 폴더를 쓰도록 설정한다. 실수로 원본을 고치지 않게 표시 파일이 있어야 한다."""
    if not (path / "IS_COPY").exists():
        raise SystemExit(f"{path}에 IS_COPY 파일이 없습니다. 운영 데이터의 사본에만 실행하세요.")
    settings.data_dir = path
    app_db.DB_PATH = path / "app.db"
    with app_db.get_connection() as conn:
        if "business_no" not in {r["name"] for r in conn.execute("PRAGMA table_info(company_info)")}:
            raise SystemExit("company_info가 옛 구조입니다. migrate_company_info를 먼저 실행하세요.")
    if latest_csv() is None:
        raise SystemExit(f"{path / 'nps'}에 국민연금 CSV가 없습니다.")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["plan", "run", "months"])
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--limit", type=int, default=5, help="이번에 처리할 회사 수")
    p.add_argument("--only", choices=["local", "site"], default="", help="local: 접속 없는 회사만, site: 접속하는 회사만")
    p.add_argument("--retry", default="", help="다시 처리할 상태(쉼표 구분): retry,unmatched,mismatch")
    p.add_argument("--accept", action="append", default=[], help="이름이 달라도 연결할 공고 slug(확인한 것만)")
    a = p.parse_args()
    use_data_dir(a.data_dir)
    retry = {s for s in a.retry.split(",") if s}
    if a.command == "plan":
        plan(retry)
        return 0
    if a.command == "months":
        return months(a.limit)
    return asyncio.run(run(a.limit, retry, set(a.accept), a.only))


if __name__ == "__main__":
    sys.exit(main())
