"""The portable sample never silently downloads an entire remote archive."""

import hashlib
import io
import zipfile

import pytest

from dsimaging_admin import samples
from dsimaging_admin.ingest import IntakeError


def test_pinned_member_range_and_rehash_cache(tmp_path, monkeypatch):
    content = b"small public member"
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("sample/image.nii.gz", content)
    value = stream.getvalue()
    with zipfile.ZipFile(io.BytesIO(value)) as archive:
        entry = archive.infolist()[0]
    member = {"name": entry.filename, "filename": "image.nii.gz", "header_offset": entry.header_offset,
              "size": len(content), "compressed_size": entry.compress_size, "crc": entry.CRC,
              "sha256": hashlib.sha256(content).hexdigest()}
    monkeypatch.setattr(samples, "AMOS_MEMBERS", (member,))
    monkeypatch.setattr(samples, "AMOS_ARCHIVE_SIZE", len(value))

    class Response:
        status_code = 206
        def __init__(self, start, end):
            self.value = value[start:end+1]
            self.headers = {"Content-Range": f"bytes {start}-{end}/{len(value)}"}
        def iter_content(self, chunk_size): yield self.value
        def close(self): pass

    class Session:
        calls = 0
        def get(self, url, **kwargs):
            self.calls += 1
            start, end = map(int, kwargs["headers"]["Range"][6:].split("-"))
            return Response(start, end)

    session = Session()
    root = samples.download_public_sample(tmp_path, session=session)
    assert (root / "image.nii.gz").read_bytes() == content
    assert session.calls == 3
    samples.download_public_sample(tmp_path, session=session)
    assert session.calls == 3
    (root / "image.nii.gz").write_bytes(b"corrupt")
    samples.download_public_sample(tmp_path, session=session)
    assert session.calls == 6


def test_full_archive_response_is_refused_before_consuming_body():
    class Response:
        status_code = 200
        headers = {}
        def iter_content(self, chunk_size): raise AssertionError("must not consume full archive")
        def close(self): pass
    class Session:
        def get(self, *args, **kwargs): return Response()
    with pytest.raises(IntakeError, match="full-archive download refused"):
        samples._range(Session(), 0, 30)
