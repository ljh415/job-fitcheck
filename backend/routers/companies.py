"""회사 CRUD, 목록/타임라인/비교/CSV export, 주간 요약,
그리고 회사 추가 파이프라인(URL/텍스트/이미지 → 구조화 추출 → 잡플래닛 → 본문 → 적합도 평가 → 저장).

회사 추가 흐름(_process_company)은 다음 순서로 진행된다:
  1. High — 공고 텍스트 구조화 추출
  2. 잡플래닛 평점 수집 (네이버 검색 스크래핑, 실패 시 무시)
  3. Lightweight — 마크다운 본문 생성
  4. High — 후보자 프로필 대비 적합도 평가 (프로필이 없으면 생략)
  5. 마크다운 파일 저장
"""
import asyncio
import base64
import csv
import functools
import io
import json
import logging
import re
from datetime import date, datetime, timedelta

import frontmatter
import httpx
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

import prompts
from services import company_analysis, company_link, nps_fill, pension_file, scraper
import storage
from config import get_notify_pref, get_weekly_summary_schedule, settings
from export import save_backup_zip
from rag.reindex_service import trigger_background as trigger_reindex_background
from services.app_db import (
    create_fit_history_entry,
    delete_fit_history_for_slug,
    delete_qa_history_for_slug,
    delete_raw_versions_for_slug,
    get_company_aliases,
    get_fit_history_entry,
    get_profile_version,
    is_healthy,
    latest_profile_version_id,
    latest_raw_version,
    list_fit_history,
    record_raw_version,
    upsert_company_info,
)
from services.jobplanet import fetch_jobplanet_score
from llm.base import LLMAPIError
from llm.router import LLMSnapshot, capture_snapshot, high_from_snapshot, light_from_snapshot
from models import (
    CompanyFrontmatter,
    CompanyMeta,
    CompanyRecord,
    CompanyUpdateRequest,
    FromTextRequest,
    FromUrlRequest,
    ManualCompanyRequest,
)
from notify import send_notification

logger = logging.getLogger(__name__)
router = APIRouter()

# ── 이미지 유틸 (from-image 전용) ──────────────────────────────────────────────

_MAX_IMAGE_SIDE = 1568  # Anthropic 권장 최대 크기 (이 이상은 서버에서 강제 리사이즈되며 토큰 낭비)
_ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}

# 업로드 개수/크기 상한 — 정상 사용 범위를 정밀하게 맞춘 값이 아니라,
# 정상 사용에서는 절대 걸리지 않을 만큼 넉넉하되 실수·이상 입력만 걸러내는 안전판.
_MAX_UPLOAD_FILES = 10  # 공고 스크린샷 여러 장 정도는 통과
_MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 스크린샷/사진 1장 기준 (리사이즈 전 원본)
_MAX_IMAGE_PIXELS = 16_000_000  # 압축률이 높은 이미지의 압축폭탄 방지 — 폰 스크린샷(~460만 픽셀)의 3배 이상 여유


def _resize_image(data: bytes) -> tuple[bytes, str]:
    """이미지를 최대 1568px로 다운샘플링하고 (bytes, media_type) 반환.
    비용 절감 목적 — Anthropic이 이 크기 이상을 강제 리사이즈하기 전에 미리 처리."""
    from PIL import Image as PilImage

    img = PilImage.open(io.BytesIO(data))
    if img.width * img.height > _MAX_IMAGE_PIXELS:
        raise ValueError(f"이미지 해상도가 너무 큽니다 ({img.width}x{img.height}).")
    if img.mode in ("RGBA", "P", "LA"):
        img = img.convert("RGB")

    w, h = img.size
    long_side = max(w, h)
    if long_side > _MAX_IMAGE_SIDE:
        scale = _MAX_IMAGE_SIDE / long_side
        img = img.resize((int(w * scale), int(h * scale)), PilImage.LANCZOS)
        logger.info("이미지 리사이즈: %dx%d → %dx%d", w, h, int(w * scale), int(h * scale))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue(), "image/jpeg"


# ── 진행 중 표시 ──────────────────────────────────────────────────────────────

def resolve_profile_version_id_for_eval() -> int | None:
    """평가 직전 후보자 프로필의 스냅샷 id를 안전하게 구한다.
    - DB 조회 자체가 실패해도(히스토리 DB 장애) 예외를 밖으로 내보내지 않는다 — 이
      함수가 실패한다고 회사 등록/재분석(핵심 기능)까지 막히면 안 된다.
    - 최신 스냅샷의 저장된 내용이 지금 파일과 다르면(스냅샷 insert가 조용히 실패한
      경우 등, non-fatal 처리라 있을 수 있음) id를 반환하지 않는다 — 확신 없이 엉뚱한
      버전과 연결하는 것보다 "이전 버전 불명"(None)으로 남기는 게 낫다.
    """
    try:
        version_id = latest_profile_version_id()
        if version_id is None:
            return None
        version = get_profile_version(version_id)
        current_raw = settings.candidate_profile_path.read_text(encoding="utf-8")
        if version is None or version["content"] != current_raw:
            return None
        return version_id
    except Exception as e:
        logger.warning("평가용 프로필 스냅샷 조회 실패 (이력엔 '이전 버전 불명'으로 기록됨): %s", e)
        return None


def snapshot_fit_history(
    slug: str, fit_score, fit_label, profile_version_id: int | None, raw_version_id: int | None = None,
) -> None:
    """방금 저장된 회사 평가 결과를 이력(SQLite)에 추가한다 — 덮어쓰기 아니라 누적.
    mcp_server.py의 create_company도 재사용한다.
    profile_version_id는 평가에 실제로 사용한 프로필을 읽은 시점에 고정해서 전달받는다
    (평가 완료 시점에 다시 조회하면, 평가 대기 중 프로필이 바뀐 경우 엉뚱한 버전과
    연결될 수 있다). raw_version_id는 평가에 쓴 공고 원문의 버전(posting_raw_versions.id).
    실제 평가가 있었을 때만(fit_score가 있을 때만) 기록하고, 실패해도 회사 저장 자체에는
    영향 주지 않는다."""
    if fit_score is None:
        return
    try:
        content = (settings.companies_dir / f"{slug}.md").read_text(encoding="utf-8")
        create_fit_history_entry(slug, profile_version_id, fit_score, fit_label, content, raw_version_id)
    except Exception as e:
        logger.warning("평가 이력 저장 실패: %s", e)


def build_fit_notification_materials(fm: CompanyFrontmatter) -> dict:
    """분석 완료 알림 재료를 사용자 알림 설정에 따라 조립한다. mcp_server.py의
    create_company도 재사용한다."""
    materials = {
        "company": fm.company_name,
        "job_title": fm.job_title or "",
        "score": fm.fit_score if fm.fit_score is not None else "",
        "label": fm.fit_label or "",
    }
    if get_notify_pref("notify_strengths") and fm.strengths:
        materials["strengths"] = [item.split(" - ", 1)[0].strip() for item in fm.strengths[:2]]
    if get_notify_pref("notify_gaps") and fm.gaps:
        materials["gaps"] = [item.split(" - ", 1)[0].strip() for item in fm.gaps[:2]]
    if get_notify_pref("notify_jobplanet_rating") and fm.jobplanet_score:
        materials["jobplanet"] = fm.jobplanet_score
    if get_notify_pref("notify_employee_count") and fm.employee_count:
        materials["employee_count"] = fm.employee_count
    return materials


_in_progress_count = 0

# 분석 중인 공고 URL. 저장 전에는 source_url 중복 검사에 걸리지 않아서, 같은 URL 요청이 분석 도중에
# 또 오면(모바일 브라우저가 끊긴 요청을 다시 보내는 경우 등) 같은 공고가 -1이 붙어 한 번 더 저장된다.
# uvicorn 단일 프로세스·단일 이벤트 루프라 검사와 추가 사이에 await가 없으면 이 집합 하나로 막힌다.
_in_flight_urls: set[str] = set()


def _track_in_progress(fn):
    """분석 요청 전체(URL 스크래핑·이미지 OCR 같은 선행 구간 포함) 실행 중 건수를 추적한다.
    페이지를 나갔다가 돌아와도(프론트가 리셋돼도) 진행 상태를 조회할 수 있도록 서버에 건수를 남겨둔다.
    FastAPI 라우트 핸들러에 직접 씌우므로 functools.wraps로 원래 시그니처를 보존해야
    FastAPI가 파라미터(요청 바디 등)를 정상적으로 인식한다."""
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        global _in_progress_count
        _in_progress_count += 1
        try:
            return await fn(*args, **kwargs)
        finally:
            _in_progress_count -= 1
    return wrapper


@router.get("/api/analysis-in-progress")
async def get_analysis_in_progress():
    """진행 중인 회사 분석 건수 — 페이지 이동 후에도 프론트가 배너로 표시할 수 있도록 제공."""
    return {"count": _in_progress_count}


# ── 회사 목록 / 상세 ──────────────────────────────────────────────────────────

@router.get("/api/companies", response_model=list[CompanyMeta])
async def list_companies():
    return storage.list_companies()


_CSV_SCALAR_COLS = [
    "slug", "company_name", "display_name", "job_title", "status",
    "fit_score", "fit_label",
    "location", "employee_count", "stability", "investment_stage",
    "jobplanet_score", "salary_min", "salary_max", "salary_note",
    "experience_required", "employment_type",
    "salary_check", "stability_check", "location_check",
    "source_url", "created_at",
]
_CSV_LIST_COLS = ["tech_stack", "tags", "strengths", "gaps", "required_skills"]


@router.get("/api/companies/export/csv")
async def export_companies_csv():
    """모든 회사 데이터를 CSV 파일로 내보낸다. Excel 호환을 위해 UTF-8 BOM 포함."""
    companies = storage.list_companies()
    all_cols = _CSV_SCALAR_COLS + _CSV_LIST_COLS

    buf = io.StringIO()
    buf.write("﻿")  # UTF-8 BOM — Excel이 한글을 깨지 않고 여는 데 필요
    writer = csv.DictWriter(buf, fieldnames=all_cols)
    writer.writeheader()

    for company in companies:
        fm = company.frontmatter
        row: dict = {"slug": company.slug}
        for col in _CSV_SCALAR_COLS[1:]:
            val = getattr(fm, col, None)
            row[col] = "" if val is None else str(val)
        for col in _CSV_LIST_COLS:
            val = getattr(fm, col, [])
            row[col] = " | ".join(val) if isinstance(val, list) else str(val or "")
        writer.writerow(row)

    filename = f"companies_{date.today().isoformat()}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.get("/api/companies/compare")
async def compare_companies(slugs: list[str] = Query(...)):
    """slug 목록(반복 query parameter)을 받아 여러 회사 데이터를 반환."""
    slug_list = [s.strip() for s in slugs if s.strip()]
    if len(slug_list) > 5:
        raise HTTPException(status_code=422, detail="한 번에 최대 5개 회사까지 비교할 수 있습니다.")
    results = []
    for slug in slug_list:
        record = storage.read_company(slug)
        if record:
            results.append(record)
    return results


def _parse_status_log(body: str, slug: str = "") -> list[dict]:
    """마크다운 본문의 '지원 상태 로그' 섹션에서 날짜·레이블 항목을 파싱한다."""
    if not body:
        logger.warning("_parse_status_log: body가 비어 있습니다 (slug=%s)", slug)
        return []
    entries: list[dict] = []
    in_log = False
    for line in body.split('\n'):
        if re.match(r'##\s*\d*\.?\s*지원 상태 로그', line):
            in_log = True
            continue
        if in_log:
            if line.startswith('## '):
                break
            m = re.match(r'-\s*(\d{4}-\d{2}-\d{2}):\s*(.+)', line.strip())
            if m:
                entries.append({"date": m.group(1), "label": m.group(2).strip()})
    return entries


# ── 주간 지원 현황 요약 알림 ───────────────────────────────────────────────────

_NEGLECTED_DAYS = 7  # 이 기간 동안 상태 변경 없으면 "방치된 항목"으로 콜아웃
_ACTIVE_STATUSES = {"지원", "서류통과", "인터뷰", "최종", "보류"}  # 미지원/탈락/지원마감은 방치 대상 아님


def _build_weekly_summary_materials() -> dict:
    """주간 지원 현황 요약 알림 재료를 조립한다: 신규 등록/상태별 개수/방치된 항목."""
    metas = storage.list_companies()
    today = date.today()
    week_start = today - timedelta(days=today.weekday())

    new_count = 0
    status_counts: dict[str, int] = {}
    neglected = []

    for meta in metas:
        fm = meta.frontmatter
        status_counts[fm.status] = status_counts.get(fm.status, 0) + 1

        if fm.created_at:
            try:
                if datetime.fromisoformat(fm.created_at).date() >= week_start:
                    new_count += 1
            except ValueError:
                pass

        if fm.status in _ACTIVE_STATUSES:
            record = storage.read_company(meta.slug)
            if not record:
                continue
            log_entries = _parse_status_log(record.body, slug=meta.slug)
            if not log_entries:
                continue
            last_date = date.fromisoformat(log_entries[-1]["date"])
            days_elapsed = (today - last_date).days
            if days_elapsed >= _NEGLECTED_DAYS:
                neglected.append({
                    "name": fm.company_name,
                    "status": fm.status,
                    "days": days_elapsed,
                })

    return {
        "kind": "weekly_summary",
        "period": f"{week_start.isoformat()} ~ {today.isoformat()}",
        "new_count": new_count,
        "status_counts": status_counts,
        "neglected": neglected,
    }


async def weekly_summary_loop():
    """설정된 요일·시각(기본 월요일 09:00)에 지원 현황 요약 알림을 발송한다.
    main.py의 lifespan에서 백그라운드 태스크로 시작한다."""
    while True:
        now = datetime.now()
        schedule = get_weekly_summary_schedule()
        days_ahead = (schedule["weekday"] - now.weekday()) % 7
        next_run = (now + timedelta(days=days_ahead)).replace(
            hour=schedule["hour"], minute=schedule["minute"], second=0, microsecond=0
        )
        if next_run <= now:
            next_run += timedelta(days=7)
        await asyncio.sleep((next_run - now).total_seconds())
        if get_notify_pref("notify_weekly_summary"):
            try:
                await send_notification(_build_weekly_summary_materials())
            except Exception as e:
                logger.warning("주간 요약 알림 전송 실패: %s", e)


@router.get("/api/companies/timeline")
async def get_companies_timeline():
    """모든 회사의 상태 로그를 파싱해 타임라인 데이터를 반환한다."""
    metas = storage.list_companies()
    results = []
    for meta in metas:
        try:
            record = storage.read_company(meta.slug)
        except Exception as e:
            logger.warning("타임라인 조회 중 파일 읽기 실패 (slug=%s): %s", meta.slug, e)
            continue
        if not record:
            continue
        fm = record.frontmatter
        log_entries = _parse_status_log(record.body, slug=meta.slug)
        if not log_entries:
            continue
        results.append({
            "slug": meta.slug,
            "company_name": fm.company_name,
            "job_title": fm.job_title or "",
            "status": fm.status or "미지원",
            "fit_score": fm.fit_score,
            "fit_label": fm.fit_label,
            "log_entries": log_entries,
        })
    return results


@router.get("/api/companies/{slug}", response_model=CompanyRecord)
async def get_company(slug: str):
    record = storage.read_company(slug)
    if not record:
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    return record


_DB_UNAVAILABLE_DETAIL = "프로필 히스토리 기능을 일시적으로 사용할 수 없습니다."


@router.get("/api/companies/{slug}/fit-history")
async def get_company_fit_history(slug: str):
    """적합도 평가 이력(최신순) — 표시용 요약만, 무거운 원문(content)은 제외.
    DB 장애 시 빈 목록 대신 503 — 그래야 "이력 없음"과 구분된다."""
    if not storage.read_company(slug):
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    if not is_healthy():
        raise HTTPException(status_code=503, detail=_DB_UNAVAILABLE_DETAIL)
    history = list_fit_history(slug)
    return [
        {
            "id": h["id"],
            "created_at": h["created_at"],
            "profile_version_id": h["profile_version_id"],
            "profile_version_created_at": h["profile_version_created_at"],
            "fit_score": h["fit_score"],
            "fit_label": h["fit_label"],
        }
        for h in history
    ]


@router.get("/api/fit-history/{entry_id}")
async def get_fit_history_detail(entry_id: int):
    """평가 이력 1건 전체(그 시점 회사 정보+적합도 리포트 원문). id 하나로 조회 —
    entry 자체에 company_slug가 있어 부모 경로 없이도 유일하게 식별 가능(프로필 버전
    상세 조회와 같은 패턴)."""
    if not is_healthy():
        raise HTTPException(status_code=503, detail=_DB_UNAVAILABLE_DETAIL)
    entry = get_fit_history_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="해당 이력을 찾을 수 없습니다.")
    post = frontmatter.loads(entry["content"])
    fm = CompanyFrontmatter(**post.metadata)
    record = CompanyRecord(slug=entry["company_slug"], frontmatter=fm, body=post.content)
    return {**record.model_dump(), "history_created_at": entry["created_at"]}


_EDIT_FORM_FIELDS = {
    "company_name", "job_title", "source_url",
    "location", "employee_count", "stability", "investment_stage",
    "jobplanet_score", "status",
    "tech_stack", "tags",
}


@router.put("/api/companies/{slug}")
async def update_company(slug: str, req: CompanyUpdateRequest):
    existing = storage.read_company(slug)
    if not existing:
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    # 편집 폼 필드만 덮어쓰고, LLM 분석 데이터(strengths/gaps/required_skills 등)는 보존
    fm = existing.frontmatter.model_copy(
        update={k: v for k, v in req.frontmatter.model_dump().items() if k in _EDIT_FORM_FIELDS}
    )
    record = storage.write_company(slug, fm, req.body)
    logger.info("공고 수동 편집: %s", slug)
    # 원문(.raw.txt)은 안 바뀌지만 RAG의 posting 테이블이 tech_stack/stability/employee_count
    # 등 frontmatter 필드를 그대로 복제해 비교 도구에 노출한다 — 훅이 없으면 수동 재색인 전까지
    # 옛 값이 계속 반환된다. RAG 꺼져 있으면 no-op.
    trigger_reindex_background()
    return record


@router.delete("/api/companies/{slug}")
async def delete_company(slug: str):
    try:
        deleted = storage.delete_company(slug, pre_delete_hook=save_backup_zip)
    except Exception as e:
        logger.error("삭제 전 백업 실패로 삭제 중단 (slug=%s): %s", slug, e)
        raise HTTPException(status_code=500, detail="삭제 전 백업에 실패해 삭제가 취소되었습니다. 잠시 후 다시 시도해주세요.")
    if not deleted:
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    logger.info("공고 삭제: %s", slug)
    try:
        # slug는 회사명+직무명으로 결정적 생성되므로, 이력을 안 지우면 같은 이름으로
        # 재등록했을 때 예전(별개) 지원의 평가 이력이 새 회사에 다시 붙는다.
        delete_fit_history_for_slug(slug)
    except Exception as e:
        logger.warning("삭제된 회사의 평가 이력 정리 실패 (slug=%s): %s", slug, e)
    try:
        # QnA 대화 기록도 fit_history와 같은 이유로 회사 삭제 때 함께 정리한다.
        delete_qa_history_for_slug(slug)
    except Exception as e:
        logger.warning("삭제된 회사의 QnA 대화 기록 정리 실패 (slug=%s): %s", slug, e)
    try:
        # 원문 버전 행과, 그 행들만 가리키던 회사 정보 행(같은 회사의 다른 공고가 쓰면 남김).
        delete_raw_versions_for_slug(slug)
    except Exception as e:
        logger.warning("삭제된 공고의 원문 버전 정리 실패 (slug=%s): %s", slug, e)
    # RAG(opt-in) 자동 재색인 — 삭제된 공고의 고아 임베딩을 prune_deleted_postings()가 정리하도록.
    trigger_reindex_background()
    return {"status": "deleted"}


# ── 본문 섹션 유틸 ───────────────────────────────────────────────────────────

def _replace_fit_section(body: str, new_section: str) -> str:
    """\n## 기준으로 섹션을 분리해 적합도 리포트 섹션을 교체한다.
    기존 섹션이 여러 개 쌓여있으면 모두 제거하고 하나로 교체한다.
    없으면 지원 상태 로그 앞에 삽입하고, 그것도 없으면 끝에 추가한다."""
    parts = body.split("\n## ")
    section_content = new_section.removeprefix("## ")

    # 1. 기존 적합도 리포트 + 종합 의견 섹션 모두 제거 후 첫 위치에 교체
    fit_indices = [
        i for i in range(1, len(parts))
        if parts[i].startswith("4. 적합도 리포트") or parts[i].startswith("5. 종합 의견")
    ]
    if fit_indices:
        first = fit_indices[0]
        parts[first] = section_content
        for i in reversed(fit_indices[1:]):
            del parts[i]
        return "\n## ".join(parts)

    # 2. 없으면 지원 상태 로그 앞에 삽입
    for i in range(1, len(parts)):
        if re.match(r"\d*\.?\s*지원 상태 로그", parts[i]):
            parts.insert(i, section_content)
            return "\n## ".join(parts)

    # 3. 둘 다 없으면 맨 끝에 추가
    return body.rstrip() + f"\n\n{new_section}"


def append_status_log(body: str, label: str) -> str:
    """'지원 상태 로그' 섹션 끝에 오늘 날짜로 새 항목을 추가한다. 섹션이 없으면 새로 만든다.

    refit_company()뿐 아니라 mcp_server.py의 update_company 도구도 재사용한다 — 수동 상태
    변경(PUT /api/companies/{slug})은 지금도 프론트 JS가 body를 직접 조립해서 보내므로 이
    함수를 거치지 않는다(웹 UI 동작은 그대로 둠, MCP 클라이언트를 위한 서버 쪽 대응만 추가)."""
    new_line = f"- {date.today().isoformat()}: {label}"
    lines = body.split("\n")
    log_header_idx = next(
        (i for i, line in enumerate(lines) if re.match(r"##\s*\d*\.?\s*지원 상태 로그", line)), None,
    )
    if log_header_idx is None:
        return body.rstrip() + f"\n\n## 지원 상태 로그\n{new_line}"

    insert_idx = len(lines)
    for i in range(log_header_idx + 1, len(lines)):
        if lines[i].startswith("## "):
            insert_idx = i
            break
    while insert_idx > log_header_idx + 1 and lines[insert_idx - 1].strip() == "":
        insert_idx -= 1
    lines.insert(insert_idx, new_line)
    return "\n".join(lines)


# ── 회사 추가 ─────────────────────────────────────────────────────────────────

async def _process_company(
    raw_text: str,
    source_type: str,
    source_url: str | None,
    existing_slug: str | None = None,
    company_name_override: str = "",
    job_title_override: str = "",
    preserve_fm: CompanyFrontmatter | None = None,
    preserved_log_entries: list[dict] | None = None,
    snapshot: LLMSnapshot | None = None,
    company_info: dict | None = None,
) -> CompanyRecord:
    """텍스트 → 추출 → 잡플래닛 조회 → 본문 생성 → 적합도 평가 → 저장.

    preserve_fm/preserved_log_entries가 주어지면(refill 시) 사용자가 직접 관리하는
    상태·핀·태그·지원경로·생성일과 지원 상태 로그 이력을 새 분석 결과에 덮어써 보존한다.
    snapshot이 주어지면(이미지 OCR 등 이 함수 호출 전에 이미 다른 LLM 호출을 한 경우) 그 스냅샷을
    그대로 사용해, 호출 전후 단계가 모두 같은 provider로 처리되도록 한다.
    """
    # storage에는 원본 raw_text를 그대로 저장해야 하므로, 프롬프트 삽입용 이스케이프 사본을 별도로 둔다.
    safe_raw_text = prompts.escape_tag_chars(raw_text)

    # 파이프라인 시작 시점에 provider/모델을 스냅샷 떠서 이후 실행 도중 설정이 바뀌어도 섞이지 않게 한다.
    snap = snapshot or capture_snapshot()

    # 1. High: 공고 텍스트에서 구조화 데이터 추출. Light(Haiku)는 원문 줄을 키워드로 쪼개거나 빠뜨리고 같은 공고도
    # 매번 항목 수가 달랐다 — 그래서 추출만 High를 쓴다.
    extract_llm, extract_model = high_from_snapshot(snap)
    light, light_model = light_from_snapshot(snap)
    logger.info("[1/4] 구조화 추출 시작 (model=%s, 텍스트 %d자)", extract_model, len(raw_text))
    user_extract = prompts.EXTRACT_COMPANY_USER_TEMPLATE.format(raw_text=safe_raw_text)
    extracted = await extract_llm.extract_structured(
        system=prompts.EXTRACT_COMPANY_SYSTEMS[snap.provider_name],
        user=user_extract,
        tool_name=prompts.EXTRACT_COMPANY_TOOL_NAME,
        tool_description=prompts.EXTRACT_COMPANY_TOOL_DESCRIPTION,
        tool_schema=prompts.EXTRACT_COMPANY_TOOL_SCHEMA,
        model=extract_model,
        operation="공고 추출",
        reasoning_effort=snap.reasoning_effort,
    )
    logger.info("[1/4] 추출 완료: %s / %s", extracted.get("company_name"), extracted.get("job_title"))

    # 사용자가 직접 입력한 값으로 덮어쓰기 (LLM 추출 결과 무시)
    if company_name_override:
        extracted["company_name"] = company_name_override
        if not extracted.get("display_name"):
            extracted["display_name"] = company_name_override
    if job_title_override:
        extracted["job_title"] = job_title_override
    # display_name 폴백: LLM이 None 반환하면 company_name으로 대체
    if not extracted.get("display_name"):
        extracted["display_name"] = extracted.get("company_name") or ""

    # 회사 페이지에서 받은 값은 AI가 뽑은 값을 덮어쓴다(받은 값이 있을 때만). 덮어쓰기 전 AI 이름은
    # 같은 회사의 다른 이름(별칭)으로 company_info에 남긴다.
    ai_names = [extracted.get("company_name"), extracted.get("display_name")]
    scraper.apply_company_page_values(extracted, company_info)

    # 국민연금 임직원 수가 있으면 사이트·AI 값 대신 넣어 본문 생성과 적합도 평가가 그 값을 보게 한다.
    etc_found = number_found = legal_name = None
    try:
        pension_text, etc_found, number_found, legal_name = await asyncio.to_thread(
            company_link.before_eval, extracted, company_info, source_url, existing_slug, ai_names)
        if pension_text:
            extracted["employee_count"] = pension_text
        # 기존 회사에 이어진 etc 공고는 그 회사의 정식명을 쓴다. AI 이름은 브랜드명(토스)일 수 있어, 그대로 두면
        # 같은 회사 공고가 company_name으로 갈라지고 잡플래닛도 같은 이름의 다른 회사(주)토스를 잡는다. AI 이름은 별칭으로 남는다.
        if legal_name:
            extracted["company_name"] = legal_name
    except Exception as e:
        logger.warning("국민연금 값 조회 실패 — 사이트 값으로 진행 (%s)", e)

    # 2. 잡플래닛 평점 조회 (refill 시 기존 점수 있으면 재사용, 없으면 스크래핑)
    # 저장 회사명으로 검색한다 — 표시 이름은 영문 브랜드(SWING)일 수 있어 잡플래닛 등록명(더스윙)과 안 맞는다
    company_name_for_jp = extracted.get("company_name") or extracted.get("display_name", "")
    if company_name_for_jp:
        existing_jp_score = None
        existing_jp_review = None
        if existing_slug:
            try:
                existing_record = storage.read_company(existing_slug)
                if existing_record:
                    existing_jp_score = existing_record.frontmatter.jobplanet_score
                    existing_jp_review = existing_record.frontmatter.jobplanet_review_count
            except Exception:
                pass

        if existing_jp_score is not None:
            extracted["jobplanet_score"] = existing_jp_score
            extracted["jobplanet_review_count"] = existing_jp_review
            logger.info("[2/4] 잡플래닛 기존값 재사용: %.1f점", existing_jp_score)
        else:
            logger.info("[2/4] 잡플래닛 조회: %s", company_name_for_jp)
            # 같은 회사로 아는 다른 이름(덮어쓰기 전 AI 이름 + 이미 저장된 별칭)도 답 검증에서 인정한다.
            jp_known_names = list(ai_names)
            if company_info and company_info.get("business_no"):
                try:
                    jp_known_names += get_company_aliases(company_info["business_no"])
                except Exception as e:
                    logger.warning("회사 별칭 읽기 실패 — 잡플래닛 조회는 아는 이름 없이 진행 (%s)", e)
            jp = await fetch_jobplanet_score(company_name_for_jp, jp_known_names)
            if jp.score is not None:
                extracted["jobplanet_score"] = jp.score
                extracted["jobplanet_review_count"] = jp.review_count
                logger.info("[2/4] 잡플래닛 결과: %.1f점 (%d건, %s)", jp.score, jp.review_count or 0, jp.source)
            else:
                logger.info("[2/4] 잡플래닛 결과: %s", jp.source)

    # 3. Lightweight: 구조화 데이터 + 원문을 바탕으로 마크다운 본문 생성
    logger.info("[3/4] 마크다운 본문 생성 시작")
    user_body = prompts.GENERATE_BODY_USER_TEMPLATE.format(
        company_json=json.dumps(extracted, ensure_ascii=False),
        raw_text=safe_raw_text,
    )
    body = await light.complete(
        system=prompts.GENERATE_BODY_SYSTEMS[snap.provider_name],
        user=user_body,
        model=light_model,
        operation="본문 생성",
        reasoning_effort=snap.reasoning_effort,
    )
    logger.info("[3/4] 본문 생성 완료: %d자", len(body))

    # 4. High: 후보자 프로필 대비 적합도 평가 (프로필 없으면 생략)
    fit_data: dict = {}
    fit_report = ""
    profile_version_id_at_eval: int | None = None
    if storage.profile_exists():
        logger.info("[4/4] 적합도 평가 시작")
        # [점수 제외] 섹션(QnA 전용 참고 내용)은 적합도 평가엔 안 보여줌 — LLM 판단이
        # 아니라 코드로 제거(backend/storage.py 참고)
        profile_text = storage.strip_scoring_excluded(storage.read_profile_text() or "")
        # 이 프로필을 실제로 읽은 시점의 스냅샷 id를 고정 — LLM 호출이 끝날 때까지
        # 기다렸다 조회하면 그 사이 프로필이 갱신된 경우 엉뚱한 버전과 연결된다.
        profile_version_id_at_eval = resolve_profile_version_id_for_eval()
        fit_data, fit_report = await company_analysis.evaluate_fit_structured(
            snap, profile_text, extracted, safe_raw_text, operation="적합도 평가",
        )
        logger.info("[4/4] 적합도 평가 완료: %s점 (%s)", fit_data.get("fit_score"), fit_data.get("fit_label"))
    else:
        logger.info("[4/4] 프로필 없음 — 적합도 평가 생략")

    # 5. frontmatter 조립 및 저장
    fm_data = {**extracted, **fit_data, "source_type": source_type, "llm_provider": snap.provider_name}
    if source_url:
        fm_data["source_url"] = source_url
    if preserve_fm:
        # 재분석(refill)으로 LLM이 갱신하는 필드가 아니라 사용자가 직접 관리하는 필드는 기존 값을 유지한다.
        for field in ("status", "pinned", "tags", "application_source", "created_at"):
            fm_data[field] = getattr(preserve_fm, field)
    fm = CompanyFrontmatter(**fm_data)

    # 지원 상태 로그: refill(existing_slug 있음)이면 기존 이력 위에 이어붙이고, 신규 생성이면 한 줄로 시작.
    # preserved_log_entries의 존재 여부가 아니라 호출 종류(existing_slug)로 문구를 판정해야,
    # 기존 로그가 비어있거나 파싱에 실패한 상태로 refill해도 "재분석 완료"가 정확히 기록된다.
    is_refill = existing_slug is not None
    log_lines = [f"- {e['date']}: {e['label']}" for e in (preserved_log_entries or [])]
    log_lines.append(f"- {date.today().isoformat()}: {'재분석 완료' if is_refill else '분석 완료'}")
    log_body = "\n".join(log_lines)

    # 섹션 추가: 적합도 있으면 4(리포트, 종합 의견 포함) → 6(로그), 없으면 4(로그)
    if fit_report:
        body += f"\n\n## 4. 적합도 리포트 — {fit_data.get('fit_score', '?')} / 100\n\n{fit_report}"
        body += f"\n\n## 6. 지원 상태 로그\n{log_body}"
    else:
        body += f"\n\n## 4. 지원 상태 로그\n{log_body}"

    slug = existing_slug or storage.make_slug(fm.company_name, fm.job_title or "")
    storage.write_raw_text(slug, raw_text)
    record = storage.write_company(slug, fm, body)
    # 회사 정보 → 원문 버전 → 평가 이력 순서: 원문 버전 행이 회사 정보 행의 id를 가리키고,
    # 평가 이력이 원문 버전 행을 가리켜야 해서 앞쪽이 먼저 저장돼야 한다.
    company_info_id = None
    if company_info and company_info.get("business_no"):
        # 기업 페이지 원본 보관 — 실패해도 등록은 계속한다(핵심 기능이 아니다).
        try:
            company_info_id = upsert_company_info(**company_info, aliases=ai_names)
        except Exception as e:
            logger.warning("회사 정보 저장 실패 (slug=%s): %s", slug, e)
    elif existing_slug and source_type == "url":
        # 회사 행은 사업자번호가 있을 때만 만든다(번호가 없는 그 외 사이트 공고, 사이트가 번호를 안 준 공고는
        # 행 없이 등록된다). 재분석이면 이 공고가 전에 연결돼 있던 행을 그대로 잇는다.
        try:
            prior = latest_raw_version(existing_slug)
            company_info_id = prior["company_info_id"] if prior else None
        except Exception as e:
            logger.warning("이전 회사 정보 연결 조회 실패 (slug=%s): %s", slug, e)
    raw_version_id = None
    try:
        raw_version_id = record_raw_version(slug, raw_text, company_info_id)
    except Exception as e:
        logger.warning("공고 원문 버전 저장 실패 (slug=%s): %s", slug, e)
    # 번호 없는 etc 공고는 회사 행을 이름으로 잇거나 CSV에서 찾은 사업장으로 만든다. 못 이으면 월간 갱신 때 다시 시도한다.
    if company_info_id is None and raw_version_id is not None and etc_found is not None:
        try:
            _, company_info_id = await asyncio.to_thread(
                company_link.link_posting, raw_version_id, slug, fm, lambda names: etc_found)
        except Exception as e:
            logger.warning("etc 공고 회사 연결 실패 (slug=%s): %s", slug, e)
    if company_info_id is not None:
        await nps_fill.on_registered(company_info_id, number_found)
        # 국민연금 값을 공고 파일에 치환한다(재분석은 LLM이 본문을 새로 써서 사이트 값이 돌아오므로 맨 뒤에서 한다).
        # 응답·알림이 치환된 값을 쓰도록 파일을 다시 읽는다.
        record = await _refresh_pension(slug, record)
        fm = record.frontmatter
    snapshot_fit_history(slug, fm.fit_score, fm.fit_label, profile_version_id_at_eval, raw_version_id)

    materials = build_fit_notification_materials(fm)
    await send_notification(materials)
    # RAG(opt-in) 자동 재색인 — 공고 원문(.raw.txt)이 방금 바뀌었으니 백그라운드로 반영한다.
    # RAG가 꺼져 있으면 즉시 아무 일도 안 함(4번 "데이터 동기화" 항목).
    trigger_reindex_background()
    return record


async def _refresh_pension(slug: str, record: CompanyRecord) -> CompanyRecord:
    """공고 파일에 국민연금 값을 치환하고 파일을 다시 읽어 돌려준다(etc 연결이 먼저 치환했을 수 있어 항상 읽는다).
    실패해도 등록은 계속한다."""
    try:
        await asyncio.to_thread(pension_file.apply, slug)
        return storage.read_company(slug) or record
    except Exception:
        logger.warning("공고 파일 국민연금 치환 실패 (slug=%s)", slug, exc_info=True)
    return record


async def _fetch_posting(url: str) -> tuple[str, dict | None]:
    """공고 URL을 사이트에서 받아 (원문, 회사 정보)를 돌려준다. 실패하면 HTTPException."""
    log_url = url.split("?")[0]
    try:
        return await scraper.fetch_url(url)
    except scraper.SSRFBlockedError as e:
        # 서버가 내부망·자기 자신으로 접속하게 만들려는 주소 — 평범한 거부와 달리 눈에 띄게 남긴다
        logger.warning("내부 주소 접근 차단 (url=%s): %s", log_url, e)
        raise HTTPException(status_code=422, detail=str(e))
    except ValueError as e:
        # JS 렌더링 필요 — 텍스트 붙여넣기 유도
        logger.info("공고 URL 읽기 거부 (url=%s): %s", log_url, e)
        raise HTTPException(status_code=422, detail=str(e))
    except httpx.TimeoutException:
        logger.warning("공고 URL 응답 시간 초과 (url=%s)", log_url)
        raise HTTPException(status_code=504, detail="사이트 응답 시간이 초과됐습니다 (20초). 사이트가 느리거나 접근이 차단됐을 수 있습니다.")
    except httpx.HTTPStatusError as e:
        logger.warning("공고 URL 오류 응답 %s (url=%s)", e.response.status_code, log_url)
        if e.response.status_code in (404, 410):
            # 내려간 공고 — 사이트 장애(5xx·접속 불가)와 구분해 410으로 돌려준다
            raise HTTPException(status_code=410, detail=f"공고 페이지를 찾을 수 없습니다 (사이트 응답 {e.response.status_code}). 공고가 내려갔거나 마감됐을 수 있습니다. URL을 확인해주세요.")
        raise HTTPException(status_code=502, detail=f"사이트가 {e.response.status_code} 오류를 반환했습니다. URL을 확인해주세요.")
    except Exception:
        logger.exception("공고 URL 접근 중 예상 못 한 오류 (url=%s)", log_url)
        raise HTTPException(status_code=502, detail="URL 접근 실패: 네트워크 연결 오류. URL을 다시 확인해주세요.")


@router.post("/api/companies/from-url")
@_track_in_progress
async def add_from_url(req: FromUrlRequest):
    # 동일 URL이 이미 등록되어 있으면 기존 슬러그 반환
    duplicate = next(
        (c for c in storage.list_companies() if c.frontmatter.source_url == req.url),
        None,
    )
    if duplicate:
        raise HTTPException(
            status_code=409,
            detail={
                "slug": duplicate.slug,
                "name": duplicate.frontmatter.company_name,
            },
        )
    # 저장된 공고 검사와 이 검사·추가 사이에는 await가 없어야 한다(있으면 두 요청이 모두 통과한다).
    if req.url in _in_flight_urls:
        raise HTTPException(status_code=409, detail={"in_progress": True, "message": "이 공고는 이미 분석 중입니다."})
    _in_flight_urls.add(req.url)
    try:
        raw_text, company = await _fetch_posting(req.url)
        return await asyncio.wait_for(
            _process_company(raw_text, "url", req.url, company_info=company), timeout=300,
        )
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="분석 시간이 초과되었습니다 (300초). 잠시 후 다시 시도해주세요.")
    except LLMAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    finally:
        _in_flight_urls.discard(req.url)


@router.post("/api/companies/from-text")
@_track_in_progress
async def add_from_text(req: FromTextRequest):
    if not req.text.strip():
        # 텍스트 없이 기본 정보만 입력한 경우 — LLM 없이 수동 저장
        fm = CompanyFrontmatter(
            company_name=req.company_name,
            display_name=req.company_name,
            job_title=req.job_title,
            source_url=req.source_url,
            source_type="manual",
        )
        body = f"# {req.company_name} — {req.job_title}\n\n## 지원 상태 로그\n- {date.today().isoformat()}: 등록"
        slug = storage.make_slug(req.company_name, req.job_title)
        # RAG는 .raw.txt만 원문으로 스캔한다 — 프론트가 실제로 쓰는 경로라 이 분기에
        # write_raw_text()/trigger_reindex_background()가 없으면 RAG에서 계속 안 보인다.
        # body를 원문으로 저장한다 — 자유 텍스트 입력 자체가 없는 최소 등록이라 body가 가장
        # 원문에 가깝다.
        storage.write_raw_text(slug, body)
        record = storage.write_company(slug, fm, body)
        trigger_reindex_background()
        return record
    try:
        return await asyncio.wait_for(
            _process_company(
                req.text, "text_paste", req.source_url,
                company_name_override=req.company_name,
                job_title_override=req.job_title,
            ),
            timeout=300,
        )
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="분석 시간이 초과되었습니다 (300초). 잠시 후 다시 시도해주세요.")
    except LLMAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


@router.post("/api/companies/from-image")
@_track_in_progress
async def add_from_image(files: list[UploadFile] = File(...)):
    """이미지(스크린샷/사진) 업로드 → 텍스트 추출 → 공고 분석."""
    if not files:
        raise HTTPException(status_code=400, detail="이미지 파일이 없습니다.")
    if len(files) > _MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"이미지는 한 번에 최대 {_MAX_UPLOAD_FILES}장까지 업로드할 수 있습니다.")

    image_blocks: list[dict] = []
    for file in files:
        if file.content_type not in _ALLOWED_IMAGE_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"지원하지 않는 형식입니다: {file.filename} ({file.content_type}). JPEG/PNG/WebP/GIF만 가능합니다.",
            )
        if file.size is not None and file.size > _MAX_IMAGE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"이미지가 너무 큽니다: {file.filename} ({_MAX_IMAGE_BYTES // (1024*1024)}MB 이하만 가능)",
            )
        data = await file.read()
        try:
            resized, media_type = _resize_image(data)
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"이미지 처리 실패: {file.filename} — {e}")
        b64 = base64.standard_b64encode(resized).decode()
        image_blocks.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}})

    logger.info("이미지 텍스트 추출 시작 (%d장)", len(image_blocks))
    # OCR과 뒤이은 _process_company()가 "이미지 분석 1건"으로 하나의 provider를 쓰도록
    # 여기서 한 번만 스냅샷을 떠서 아래로 그대로 전달한다.
    snap = capture_snapshot()
    high, high_model = high_from_snapshot(snap)
    content = image_blocks + [{
        "type": "text",
        "text": "이 이미지(들)는 채용공고 스크린샷입니다. 채용공고에 적힌 모든 텍스트를 순서대로 빠짐없이 추출해주세요. 텍스트만 출력하고 다른 설명은 하지 마세요.",
    }]
    try:
        raw_text = await high.complete(
            system="당신은 이미지에서 텍스트를 정확히 추출하는 전문가입니다.",
            user="",
            model=high_model,
            operation="이미지 텍스트 추출",
            content=content,
            reasoning_effort=snap.reasoning_effort,
        )
    except LLMAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    if not raw_text.strip():
        raise HTTPException(status_code=422, detail="이미지에서 텍스트를 추출할 수 없습니다.")
    logger.info("이미지 텍스트 추출 완료: %d자", len(raw_text))

    try:
        return await asyncio.wait_for(_process_company(raw_text, "image", None, snapshot=snap), timeout=300)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="분석 시간이 초과되었습니다 (300초). 잠시 후 다시 시도해주세요.")
    except LLMAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


@router.post("/api/companies/manual")
async def add_manual(req: ManualCompanyRequest):
    fm = CompanyFrontmatter(
        company_name=req.company_name,
        display_name=req.display_name or req.company_name,
        job_title=req.job_title,
        source_url=req.source_url,
        source_type="manual",
    )
    body = f"# {fm.display_name} — {fm.job_title}\n\n{req.notes}"
    slug = storage.make_slug(fm.company_name, fm.job_title or "")
    # RAG(rag/postgres/ingest.py)는 .raw.txt만 원문으로 스캔한다 — 수동 추가도
    # write_raw_text()로 원문을 남겨야 RAG에서 보인다. 수동 입력 시 사용자가 직접 쓴 notes가
    # 가장 원문에 가까우므로 그대로 raw.txt로 저장한다.
    storage.write_raw_text(slug, req.notes)
    record = storage.write_company(slug, fm, body)
    trigger_reindex_background()
    return record


@router.post("/api/companies/{slug}/refill")
@_track_in_progress
async def refill_company(slug: str):
    """공고를 전체 재분석한다 (구조화 추출 → 잡플래닛 → 본문 → 적합도).
    URL로 등록한 공고는 사이트에서 공고 글과 회사 정보를 다시 받아 쓰고(받기에 실패하면 아무것도
    바꾸지 않는다), 그 밖의 항목은 저장된 원문(없으면 마크다운 본문)을 쓴다."""
    record = storage.read_company(slug)
    if not record:
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    raw_text = storage.read_raw_text(slug) or record.body
    source_url = record.frontmatter.source_url
    company = None
    if record.frontmatter.source_type == "url" and source_url:
        try:
            raw_text, company = await _fetch_posting(source_url)
        except HTTPException as e:
            if e.status_code == 410:
                raise HTTPException(status_code=410, detail="공고 페이지가 내려갔거나 마감된 것으로 보입니다. 저장된 원문과 분석은 그대로입니다.")
            raise
        if company is None:
            # 이전 회사 정보 유무는 기업 페이지를 못 받았을 때만 필요하다(받았으면 DB를 읽지 않는다).
            try:
                prior = latest_raw_version(slug)
            except Exception:
                # 이력 DB를 못 읽으면 과거에 회사 정보가 있었는지 알 수 없다 — 덮어쓰지 않고 중단
                logger.exception("원문 버전 조회 실패로 재분석을 건너뜀 (slug=%s)", slug)
                raise HTTPException(status_code=503, detail="이력 DB를 읽지 못해 재분석하지 않았습니다. 기존 값은 그대로입니다.")
            if prior and prior["company_info_id"] is not None and scraper.has_platform_scraper(source_url):
                # 회사 정보를 받았던 전용 스크래퍼 사이트 공고인데 이번엔 기업 페이지를 못 받았다 — 기업 정보 블록이 빠진
                # 원문으로 덮어쓰면 오히려 정보가 줄어든다.
                logger.warning("기업 페이지를 받지 못해 재분석을 건너뜀 (slug=%s)", slug)
                raise HTTPException(status_code=502, detail="기업 페이지를 가져오지 못해 재분석하지 않았습니다. 기존 값은 그대로입니다.")
    preserved_log_entries = _parse_status_log(record.body, slug=slug)
    try:
        return await _process_company(
            raw_text, record.frontmatter.source_type, source_url, existing_slug=slug,
            preserve_fm=record.frontmatter, preserved_log_entries=preserved_log_entries,
            company_info=company,
        )
    except LLMAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


# 상태가 이 값이 되면 자동으로 pin/unpin — 웹 프론트(app.js onStatusChange)가 쓰던 규칙을
# 그대로 옮김. mcp_server.py의 update_company가 재사용한다.
AUTO_PIN_ON = {"지원"}
AUTO_UNPIN_ON = {"미지원", "탈락", "보류", "지원마감"}


@router.post("/api/companies/{slug}/pin")
async def toggle_pin(slug: str):
    """즐겨찾기 핀 토글 — pinned 필드만 반전시켜 저장."""
    record = storage.read_company(slug)
    if not record:
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    fm = record.frontmatter.model_copy(update={"pinned": not record.frontmatter.pinned})
    storage.write_company(slug, fm, record.body)
    logger.info("핀 토글: %s → %s", slug, fm.pinned)
    return {"pinned": fm.pinned}


@router.post("/api/companies/{slug}/refit")
async def refit_company(slug: str):
    """적합도 점수만 재산정한다.
    공고 정보(frontmatter의 구조화 데이터)는 그대로 두고 High 티어 LLM으로 다시 평가해, 평가
    필드와 본문의 적합도 리포트 섹션만 교체한다(evaluate_fit_structured() 내부에서 판정 호출
    + 보고서 호출, 기본 2회). 상태 로그에는 "적합도 재평가 완료"를 추가한다."""
    record = storage.read_company(slug)
    if not record:
        raise HTTPException(status_code=404, detail="회사를 찾을 수 없습니다.")
    if not storage.profile_exists():
        raise HTTPException(status_code=400, detail="프로필이 없습니다. 먼저 이력서를 업로드해주세요.")

    snap = capture_snapshot()
    logger.info("[refit] 적합도 재산정 시작 (slug=%s)", slug)

    # [점수 제외] 섹션(QnA 전용 참고 내용)은 적합도 평가엔 안 보여줌 — 코드로 제거
    profile_text = storage.strip_scoring_excluded(storage.read_profile_text() or "")
    # 이 프로필을 실제로 읽은 시점의 스냅샷 id를 고정 (이유는 resolve_profile_version_id_for_eval 참고)
    profile_version_id_at_eval = resolve_profile_version_id_for_eval()
    raw_source = storage.read_raw_text(slug) or record.body
    raw_text = prompts.escape_tag_chars(raw_source)
    # 이 원문을 읽은 시점에 원문 버전도 고정한다(프로필 버전과 같은 이유). 원문이 그 공고의 최신
    # 버전과 같으면 행이 늘지 않고, 다르거나 버전 행이 아직 없던 공고면 새 행이 생긴다.
    raw_version_id = None
    try:
        latest = latest_raw_version(slug)
        raw_version_id = record_raw_version(slug, raw_source, latest["company_info_id"] if latest else None)
    except Exception as e:
        logger.warning("공고 원문 버전 저장 실패 (slug=%s): %s", slug, e)
    # 이전 평가 결과(strengths/gaps/fit_score 등)는 LLM 입력에서 제외 — 자기참조 편향 방지.
    # item_judgments/decision_factors/evaluation_incomplete도 같은 이유로 제외한다 —
    # 이 필드들은 평가의 중간 판정 결과라, 안 빼면 직전 평가의 결론이 "회사 데이터"인 것처럼
    # 다음 평가에 섞여 들어간다. salary_check/stability_check/location_check도 같은 부류(평가
    # 결과)라 같이 뺀다.
    # pension(국민연금 월별 값)과 company_address는 화면 표시용이라 뺀다 — 평가에는 employee_count만 준다.
    _REFIT_EXCLUDE = {
        "strengths", "gaps", "fit_score", "fit_label",
        "item_judgments", "decision_factors", "evaluation_incomplete",
        "salary_check", "stability_check", "location_check",
        "pension", "company_address",
    }
    company_data = {
        k: v for k, v in record.frontmatter.model_dump().items()
        if k not in _REFIT_EXCLUDE
    }
    try:
        fit_result, fit_report = await company_analysis.evaluate_fit_structured(
            snap, profile_text, company_data, raw_text, operation="적합도 재평가",
        )
    except LLMAPIError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    logger.info("[refit] 완료: %s점 (%s)", fit_result.get("fit_score"), fit_result.get("fit_label"))

    # frontmatter에 적합도 필드만 업데이트
    fm = record.frontmatter.model_copy(update=fit_result)

    body = record.body
    new_section = f"## 4. 적합도 리포트 — {fit_result.get('fit_score', '?')} / 100\n\n{fit_report}"
    body = _replace_fit_section(body, new_section)
    body = append_status_log(body, "적합도 재평가 완료")

    record = storage.write_company(slug, fm, body)
    snapshot_fit_history(slug, fm.fit_score, fm.fit_label, profile_version_id_at_eval, raw_version_id)
    trigger_reindex_background()  # RAG가 복제하는 fit_score/strengths/gaps 갱신, RAG 꺼져 있으면 no-op
    return record
