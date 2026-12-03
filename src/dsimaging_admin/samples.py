"""One portable, hash-pinned public NIfTI example (AMOS22 case 0088).

Only two archive members are fetched using checked HTTP ranges (~14.8 MB),
never the 24.2 GB source archive. A server ignoring Range fails before its body
is consumed. The original source is public CC BY 4.0, DOI below.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import struct
import zlib

import requests

from .ingest import IntakeError, _atomic_json, _private_directory, sha256_file


AMOS_URL = "https://zenodo.org/records/7262581/files/amos22.zip"
AMOS_ARCHIVE_SIZE = 24234336519
AMOS_DOI = "10.5281/zenodo.7262581"
AMOS_MEMBERS = (
    {"name": "amos22/imagesTr/amos_0088.nii.gz", "filename": "imagesTr.nii.gz",
     "size": 14684129, "compressed_size": 14685721, "header_offset": 7355465883,
     "crc": 858235264, "sha256": "6948c143220d7abdb876d22cd5b47349e1edbbcbba04ee953271f04fc6662ac7"},
    {"name": "amos22/labelsTr/amos_0088.nii.gz", "filename": "labelsTr.nii.gz",
     "size": 69452, "compressed_size": 35580, "header_offset": 16803068,
     "crc": 1135785717, "sha256": "e11b4fda234d2a5d5bc134294954aa361b52ebc11961b129262ee463e5d0145b"},
)


def _range(session, start: int, length: int) -> bytes:
    if length <= 0 or length > 16_000_000:
        raise IntakeError("Public sample byte range exceeds the pinned limit")
    end = start + length - 1
    # Distinct query keys avoid caches incorrectly reusing another range.
    response = session.get(AMOS_URL + f"?download=1&range_read={start}-{end}",
                           headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
                           timeout=(15, 60), stream=True, allow_redirects=False)
    try:
        if response.status_code != 206:
            raise IntakeError("Public sample host did not honour the byte range; full-archive download refused")
        if response.headers.get("Content-Range") != f"bytes {start}-{end}/{AMOS_ARCHIVE_SIZE}":
            raise IntakeError("Public sample range or archive identity changed")
        result = bytearray()
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            result.extend(chunk)
            if len(result) > length:
                raise IntakeError("Public sample server exceeded the requested range")
        if len(result) != length:
            raise IntakeError("Public sample range is incomplete; retry the small sample")
        return bytes(result)
    finally:
        response.close()


def download_public_sample(cache_dir: str | Path, *, session=None) -> Path:
    """Fetch/cache just AMOS22 case 0088 image + mask and verify pinned hashes.

    Returns the source folder for local preview and explicit preparation. Only
    public unsigned requests are sent. Neither a full archive nor a token is
    needed. A completed cache is rehashed before reuse.
    """
    root = _private_directory(Path(cache_dir))
    target_dir = _private_directory(root / "amos-0088")
    own_session = session is None
    session = session or requests.Session()
    try:
        for member in AMOS_MEMBERS:
            target = target_dir / member["filename"]
            if target.exists() and sha256_file(target) == member["sha256"]:
                continue
            header = _range(session, member["header_offset"], 30)
            magic, _, flags, compression, _, _, _, _, _, name_len, extra_len = struct.unpack("<IHHHHHIIIHH", header)
            if magic != 0x04034B50 or flags & 1 or compression != 8 or name_len + extra_len > 4096:
                raise IntakeError("Pinned public ZIP member header changed")
            metadata = _range(session, member["header_offset"] + 30, name_len + extra_len)
            if metadata[:name_len].decode("utf-8") != member["name"]:
                raise IntakeError("Pinned public ZIP member name changed")
            compressed = _range(session, member["header_offset"] + 30 + name_len + extra_len,
                                member["compressed_size"])
            decompressor = zlib.decompressobj(-15)
            value = decompressor.decompress(compressed, member["size"] + 1)
            if (not decompressor.eof or decompressor.unused_data or len(value) != member["size"]
                    or zlib.crc32(value) != member["crc"]
                    or hashlib.sha256(value).hexdigest() != member["sha256"]):
                raise IntakeError("Public sample member failed size, CRC or SHA-256 verification")
            temporary = target.with_suffix(target.suffix + ".part")
            temporary.write_bytes(value)
            temporary.chmod(0o600)
            temporary.replace(target)
        _atomic_json(root / "source.json", {"source": AMOS_URL, "source_doi": AMOS_DOI,
                                            "licence": "CC BY 4.0", "source_is_public": True,
                                            "members": list(AMOS_MEMBERS)})
        return target_dir
    finally:
        if own_session:
            session.close()
