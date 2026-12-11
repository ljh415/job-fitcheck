"""국민연금 월간 CSV를 공공데이터포털(15083277)에서 받아 data/nps/에 둔다.

파일 데이터에는 공식 API가 없어 포털 화면이 쓰는 경로를 그대로 부른다(로그인 불필요): 상세 페이지(쿠키·수정일·
차기 등록 예정일·데이터 식별자) → 첨부 파일 ID 조회 → 횟수 제한 확인 → 파일 받기. 포털이 화면을 바꾸면 깨지므로,
기대한 값을 못 읽으면 추측하지 않고 NpsDownloadError를 올린다.

받은 파일은 `nps_YYYYMMDD.csv`(포털 파일명의 날짜)이고 `nps_latest` 링크가 최신 파일을 가리킨다.
"""
import logging
import os
import pathlib
import re
from datetime import date

import httpx

from config import settings
from services import nps_csv

logger = logging.getLogger(__name__)

_BASE = "https://www.data.go.kr"
_DATA_PK = "15083277"
_PAGE = f"/data/{_DATA_PK}/fileData.do"
_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": _BASE + _PAGE, "X-Requested-With": "XMLHttpRequest"}
LATEST_LINK = "nps_latest"


class NpsDownloadError(RuntimeError):
    pass


def _client() -> httpx.Client:
    return httpx.Client(base_url=_BASE, headers=_HEADERS, timeout=60, follow_redirects=True)


def _csv_dir() -> pathlib.Path:
    return settings.data_dir / "nps"


def latest_csv() -> pathlib.Path | None:
    """`nps_latest` 링크가 가리키는 CSV. 링크가 없거나 끊겼으면(직접 파일을 넣은 경우 등) 이름순 마지막 CSV."""
    link = _csv_dir() / LATEST_LINK
    if link.exists():
        return link.resolve()
    files = sorted(_csv_dir().glob("*.csv"))
    return files[-1] if files else None


def _find(pattern: str, page: str, what: str) -> str:
    found = re.search(pattern, page)
    if not found:
        raise NpsDownloadError(f"포털 페이지에서 {what}을(를) 읽지 못했다")
    return found.group(1)


def read_page(client: httpx.Client) -> dict:
    """상세 페이지의 {modified: date(수정일), next: date(차기 등록 예정일), detail_pk}."""
    response = client.get(_PAGE)
    response.raise_for_status()
    page = response.text
    return {
        "modified": date.fromisoformat(_find(r'id="updtDt"[^>]*value="(\d{4}-\d{2}-\d{2})', page, "수정일")),
        "next": date.fromisoformat(_find(r'차기 등록 예정일</strong>\s*<div class="value">\s*(\d{4}-\d{2}-\d{2})', page, "차기 등록 예정일")),
        "detail_pk": _find(r'id="publicDataDetailPk"[^>]*value="([^"]+)"', page, "데이터 식별자"),
    }


def check(client: httpx.Client | None = None) -> dict:
    """파일을 받지 않고 포털의 수정일·차기 등록 예정일과 지금 올라와 있는 파일의 저장 이름(filename)을 읽는다."""
    if client is None:
        with _client() as own:
            return check(own)
    info = read_page(client)
    return {**info, "filename": _file_info(client, info["detail_pk"])[1]}


def _file_info(client: httpx.Client, detail_pk: str) -> tuple[dict, str]:
    """(파일 받기 파라미터, 저장할 파일명)."""
    response = client.post("/tcs/dss/selectFileDataDownload.do", data={
        "publicDataPk": _DATA_PK, "publicDataDetailPk": detail_pk, "atchFileId": "", "fileDetailSn": "1",
        "publicDataTyCode": "PR0051"})
    response.raise_for_status()
    try:
        got = response.json()
        file_id, serial = got["atchFileId"], got["fileDetailSn"]
        name = got["dataSetFileDetailInfo"]["dataNm"]
    except (ValueError, KeyError, TypeError) as e:
        raise NpsDownloadError("포털의 첨부 파일 조회 응답이 예상과 다르다") from e
    stamp = re.search(r"_(\d{8})$", name or "")
    if not file_id or not stamp:
        raise NpsDownloadError(f"첨부 파일 ID나 파일명 날짜가 없다: {name}")
    return {"atchFileId": file_id, "fileDetailSn": serial, "dataNm": name}, f"nps_{stamp.group(1)}.csv"


def _point_latest(target: pathlib.Path) -> None:
    """`nps_latest`를 target으로 바꾼다. 대상은 같은 폴더의 파일 이름(컨테이너 안팎의 경로가 달라도 안 깨짐)이고,
    새 링크를 덮어씌워 링크가 없는 순간이 없다."""
    temp = target.parent / f".{LATEST_LINK}.tmp"
    temp.unlink(missing_ok=True)
    temp.symlink_to(target.name)
    os.replace(temp, target.parent / LATEST_LINK)


def download(client: httpx.Client | None = None) -> pathlib.Path:
    """최신 CSV를 받아 저장하고 `nps_latest`를 건 뒤 그 경로를 돌려준다. 임시 파일에 다 받고 CSV로 읽히는지 확인한
    다음에만 옮기므로, 실패하면 기존 파일·링크는 그대로다."""
    if client is None:
        with _client() as own:
            return download(own)
    params, filename = _file_info(client, read_page(client)["detail_pk"])
    limit = client.post("/cmm/cmm/check-limit.json", data={k: params[k] for k in ("atchFileId", "fileDetailSn")})
    limit.raise_for_status()
    if limit.json().get("needCaptcha") is not False:
        raise NpsDownloadError("포털이 캡차 확인을 요구한다")

    folder = _csv_dir()
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f".{filename}.part"
    try:
        with client.stream("GET", "/cmm/cmm/fileDownload.do", params=params, timeout=600) as response:
            response.raise_for_status()
            with open(part, "wb") as f:
                for chunk in response.iter_bytes():
                    f.write(chunk)
            expected = response.headers.get("content-length")
        if expected and part.stat().st_size != int(expected):
            raise NpsDownloadError(f"파일이 덜 받아졌다: {part.stat().st_size}/{expected}바이트")
        try:
            month, _ = nps_csv.load_index(part, set())
        except (ValueError, IndexError, StopIteration) as e:
            raise NpsDownloadError(f"받은 파일이 국민연금 CSV가 아니다: {e}") from e
        target = folder / filename
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    _point_latest(target)
    logger.info("국민연금 CSV 저장: %s (기준월 %s)", target.name, month)
    return target


def remove_old() -> list[str]:
    """최신 CSV만 남기고 `nps_*.csv`를 지운 뒤 지운 파일명을 돌려준다. 값은 DB에 누적되므로 옛 파일은 쓰지 않는다.
    새 파일 갱신이 성공한 뒤에만 부를 것."""
    keep = latest_csv()
    if keep is None:
        return []
    removed = []
    for path in _csv_dir().glob("nps_*.csv"):
        if path.name != keep.name:
            path.unlink()
            removed.append(path.name)
    return sorted(removed)
