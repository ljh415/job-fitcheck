"""국민연금 CSV 다운로드(services/nps_download.py) 점검 — 가짜 포털 응답과 임시 폴더만 쓰고 네트워크는 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_nps_download`
"""
import os
import pathlib
import tempfile
from datetime import date

import httpx

from config import settings
from services import nps_download as dl

HEADER = "자료생성년월,사업장명,사업자등록번호,사업장가입상태코드 1 등록 2 탈퇴,가입자수,신규취득자수,상실가입자수"


def csv_bytes(month="2026-10"):
    return f"{HEADER}\r\n{month},가나다,111111,1,10,1,0\r\n".encode("cp949")


def page(modified="2026-11-23", nxt="2026-12-24"):
    return (f'<input type="hidden" id="publicDataDetailPk" name="publicDataDetailPk" value="uddi:abc" />'
            f'<input type="hidden" id="updtDt" name="updtDt" value="{modified} 15:58:36.000"  />'
            f'<strong class="key">차기 등록 예정일</strong>\n  <div class="value">{nxt}</div>')


def portal(stamp="20261123", body=None, captcha=False, html=None, length=None):
    def handle(request):
        path = request.url.path
        if path.endswith("fileData.do"):
            return httpx.Response(200, text=html if html is not None else page())
        if path.endswith("selectFileDataDownload.do"):
            assert b"uddi%3Aabc" in request.content
            return httpx.Response(200, json={"atchFileId": "FILE_1", "fileDetailSn": "1",
                                             "dataSetFileDetailInfo": {"dataNm": f"국민연금 내역_{stamp}"}})
        if path.endswith("check-limit.json"):
            return httpx.Response(200, json={"needCaptcha": captcha})
        content = body if body is not None else csv_bytes()
        headers = {"content-length": str(length)} if length else {}
        return httpx.Response(200, content=content, headers=headers)
    return httpx.Client(base_url="https://portal", transport=httpx.MockTransport(handle))


def fails(**kwargs):
    try:
        dl.download(portal(**kwargs))
    except dl.NpsDownloadError as e:
        return str(e)
    raise AssertionError(f"실패해야 하는데 성공: {kwargs}")


def main():
    folder = settings.data_dir / "nps"

    # 1. 페이지에서 수정일·차기 등록 예정일을 읽는다
    got = dl.check(portal())
    assert got["modified"] == date(2026, 11, 23) and got["next"] == date(2026, 12, 24) and got["detail_pk"] == "uddi:abc" and got["filename"] == "nps_20261123.csv", got
    print("1. 수정일·차기 등록 예정일·데이터 식별자를 읽는다")

    # 2. 받기: 파일명은 포털 날짜, nps_latest는 같은 폴더 파일 이름을 가리키는 링크, 임시 파일 없음
    path = dl.download(portal())
    assert path.name == "nps_20261123.csv" and path.read_bytes() == csv_bytes()
    assert os.readlink(folder / "nps_latest") == "nps_20261123.csv" and dl.latest_csv().name == path.name
    assert sorted(p.name for p in folder.iterdir()) == ["nps_20261123.csv", "nps_latest"]
    print("2. nps_YYYYMMDD.csv로 저장하고 nps_latest를 건다")

    # 3. 새 파일을 받으면 링크가 옮겨 가고, 옛 파일 지우기는 링크 대상만 남긴다
    dl.download(portal(stamp="20261224", body=csv_bytes("2026-11")))
    assert os.readlink(folder / "nps_latest") == "nps_20261224.csv"
    (folder / "nps_99999999.csv").write_bytes(csv_bytes())  # 이름순으로 뒤여도 링크가 우선
    assert dl.latest_csv().name == "nps_20261224.csv"
    assert dl.remove_old() == ["nps_20261123.csv", "nps_99999999.csv"]
    assert sorted(p.name for p in folder.iterdir()) == ["nps_20261224.csv", "nps_latest"]
    print("3. 링크가 새 파일로 옮겨 가고 링크 대상 외 CSV를 지운다")

    # 4. 실패하면 기존 파일·링크는 그대로이고 반쪽 파일이 남지 않는다
    before = sorted(p.name for p in folder.iterdir())
    for kwargs in (dict(captcha=True), dict(body=b"<html>error</html>"), dict(body=b""),
                   dict(stamp="20270123", length=999999), dict(stamp="x"), dict(html="<html></html>"),
                   dict(html=page(nxt=""))):
        fails(**kwargs)
        assert sorted(p.name for p in folder.iterdir()) == before, (kwargs, list(folder.iterdir()))
        assert os.readlink(folder / "nps_latest") == "nps_20261224.csv"
    print("4. 캡차·CSV 아닌 응답·덜 받은 파일·날짜 없음·페이지 변경은 오류이고 기존 파일은 그대로")

    # 5. 링크가 없거나 끊기면 이름순 마지막 CSV, CSV가 없으면 None
    (folder / "nps_latest").unlink()
    (folder / "nps_20270101.csv").write_bytes(csv_bytes())
    assert dl.latest_csv().name == "nps_20270101.csv"
    (folder / "nps_latest").symlink_to("nps_없음.csv")
    assert dl.latest_csv().name == "nps_20270101.csv"
    for p in folder.iterdir():
        p.unlink()
    assert dl.latest_csv() is None and dl.remove_old() == []
    print("5. 링크가 없거나 끊기면 이름순 마지막 CSV, 파일이 없으면 None")
    print("nps_download self-check 통과")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        settings.data_dir = pathlib.Path(tmp)
        main()
