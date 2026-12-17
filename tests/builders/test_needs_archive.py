"""Archive opener of the need texts: an untrusted zip or xz is opened within limits (member count,
total unpacked size, xz decoder memory). A broken, encrypted or unknown-method member does not
crash it and leaks no outside text."""

import bz2
import io
import lzma
import stat
import struct
import tracemalloc
import zipfile

import pytest

from builtalready.builders import needs_archive
from builtalready.infra.net import Unavailable


def _zip(members: dict[str, str], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as z:
        for name, text in members.items():
            z.writestr(name, text)
    return buffer.getvalue()


def test_a_member_name_must_match_the_whole_pattern():
    data = _zip({"bad/pages.en/common/a.md": "> x", "pages.en/common/b.md": "> y"})
    assert [k for k, _ in needs_archive.tldr_pages(data)] == ["b"]  # fullmatch, not search


def test_total_unpacked_size_and_member_count_limits(monkeypatch):
    data = _zip({f"pages.en/c/k{i}.md": "> " + "a" * 1000 for i in range(10)})
    monkeypatch.setattr(needs_archive, "TLDR_TOTAL_MAX", 5000)
    pages = needs_archive.tldr_pages(data)
    assert len(next(pages)[1]) == 1002  # streamed: page by page
    with pytest.raises(Unavailable, match="total unpacked size"):
        list(pages)
    monkeypatch.setattr(needs_archive, "TLDR_TOTAL_MAX", 1 << 20)
    monkeypatch.setattr(needs_archive, "TLDR_MEMBER_MAX", 3)
    with pytest.raises(Unavailable, match="too many members"):
        list(needs_archive.tldr_pages(data))


def _broken(kind: str) -> bytes:
    v = bytearray(_zip({"pages.en/common/HIDDEN-MEMBER.md": "> Interactive filter.\n" * 50}))
    cd = v.rfind(b"PK\x01\x02")
    if kind == "deflate":  # the start of the compressed stream is damaged (not the CRC)
        head = 30 + struct.unpack("<H", v[26:28])[0] + struct.unpack("<H", v[28:30])[0]
        v[head : head + 2] = b"\xff\xff"
    elif kind == "encrypted":
        v[6] |= 1
        v[cd + 8] |= 1
    else:  # unknown compression method
        v[8] = v[cd + 10] = 99
    return bytes(v)


@pytest.mark.parametrize("kind", ["deflate", "encrypted", "method"])
def test_a_broken_encrypted_or_unknown_member_gives_a_fixed_message(kind):
    try:
        assert list(needs_archive.tldr_pages(_broken(kind))) == []  # encrypted or unknown: refused
    except Unavailable as error:  # a broken stream: fixed message, no member name
        assert kind == "deflate" and "HIDDEN" not in str(error)


def test_the_xz_decoder_memory_is_limited(monkeypatch):
    data = lzma.compress(
        b"Package: x\n" * 10
    )  # the default preset needs about 9 MB of decoder memory
    assert needs_archive.unpack(
        data, lzma.LZMADecompressor(memlimit=needs_archive.XZ_MEMORY)
    ).startswith("Package")
    with pytest.raises(Unavailable, match="could not be opened"):
        needs_archive.unpack(data, lzma.LZMADecompressor(memlimit=1 << 20))


def _multi_member(count: int) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as z:
        for i in range(count):
            z.writestr(zipfile.ZipInfo(str(i)), b"")
    return buffer.getvalue()


def test_the_member_count_limit_applies_before_the_central_directory_is_loaded(monkeypatch):
    """An archive over the limit is refused without loading each member of the central directory
    as a ZipInfo (the member count in the EOCD is known with one read); a 64 MB archive could hold
    about 740,000 members. The limit is below 65,534: more members need Zip64, which is refused
    on its own."""
    monkeypatch.setattr(needs_archive, "TLDR_MEMBER_MAX", 30_000)
    data = _multi_member(50_000)
    tracemalloc.start()
    try:
        with pytest.raises(Unavailable, match="too many members"):
            list(needs_archive.tldr_pages(data))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 2 * len(data), f"peak {peak >> 20} MB, archive {len(data) >> 20} MB"


def test_an_archive_that_understates_the_eocd_count_is_refused_too(monkeypatch):
    """Even if the EOCD count is a lie (1), the central directory headers are counted (ZipFile
    reads them by size, not by count)."""
    monkeypatch.setattr(needs_archive, "TLDR_MEMBER_MAX", 50)
    data = bytearray(_multi_member(80))
    last = data.rfind(b"PK\x05\x06")
    data[last + 8 : last + 12] = struct.pack("<HH", 1, 1)
    with pytest.raises(Unavailable, match="too many members"):
        list(needs_archive.tldr_pages(bytes(data)))
    assert needs_archive.member_count(_multi_member(50), 50) == 50


def test_the_total_unpacked_size_counts_raw_bytes(monkeypatch):
    """Two emoji are 8 bytes, not 2 characters: the decoded text is not counted."""
    monkeypatch.setattr(needs_archive, "TLDR_TOTAL_MAX", 6)
    with pytest.raises(Unavailable, match="total unpacked size"):
        list(needs_archive.tldr_pages(_zip({"pages.en/common/e.md": "😀😀"})))


@pytest.mark.parametrize("clipped", [b"", b"PK\x05\x06" + b"\0" * 4])
def test_an_archive_without_a_central_directory_end_is_unavailable(clipped):
    with pytest.raises(Unavailable, match="broken tldr archive"):
        list(needs_archive.tldr_pages(b"PK\x03\x04 cut" + clipped))


def test_path_traversal_and_symlink_members_are_not_extracted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    link = "pages.en/common/link.md"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in [
            ("../../pages.en/common/escape.md", b"> x"),
            ("/pages.en/common/absolute.md", b"> x"),
            ("pages.en/../../../etc/x.md", b"> x"),
            (link, b"/etc/passwd"),
            ("pages.en/common/good.md", b"> good"),
        ]:
            z.writestr(name, body)
    data = bytearray(buffer.getvalue())
    cd = (
        data.find(link.encode(), data.find(b"PK\x01\x02")) - 46
    )  # central header of the link member
    assert data[cd : cd + 4] == b"PK\x01\x02"
    struct.pack_into(
        "<I", data, cd + 38, (stat.S_IFLNK | 0o777) << 16
    )  # external attributes: a symlink
    pages = dict(needs_archive.tldr_pages(bytes(data)))
    assert set(pages) <= {"good", "link"}
    assert "root:" not in pages.get("link", "")  # the link was not followed, only its text
    assert list(tmp_path.iterdir()) == []  # nothing was extracted to disk


def test_an_xz_or_bz2_bomb_stops_at_the_limit(monkeypatch):
    monkeypatch.setattr(needs_archive, "OPEN_MAX", 1 << 20)
    reset = b"\0" * (16 << 20)
    with pytest.raises(Unavailable):
        needs_archive.unpack(
            lzma.compress(reset), lzma.LZMADecompressor(memlimit=needs_archive.XZ_MEMORY)
        )
    with pytest.raises(Unavailable):
        needs_archive.unpack(bz2.compress(reset), bz2.BZ2Decompressor())


def test_the_xz_decoder_memory_limit_applies():
    filter_expr = [{"id": lzma.FILTER_LZMA2, "dict_size": 32 << 20}]
    data = lzma.compress(b"a" * 1000, format=lzma.FORMAT_XZ, filters=filter_expr)
    with pytest.raises(Unavailable):
        needs_archive.unpack(data, lzma.LZMADecompressor(memlimit=4 << 20))


def test_negative_control_an_unlimited_opener_unpacks_the_bomb():
    """An unlimited (unprotected) opener unpacks the bomb to the end."""
    unpacked = bz2.decompress(bz2.compress(b"\0" * (4 << 20)))
    assert len(unpacked) > (1 << 20)


def _insert_before_eocd(data: bytes, extra: bytes) -> bytes:
    last = data.rfind(b"PK\x05\x06")
    return data[:last] + extra + data[last:]


def test_an_archive_with_a_zip64_locator_record_is_refused():
    """If the EOCD and the Zip64 records disagree, zipfile reads the Zip64 one. So the two parsers
    cannot differ: an archive with a Zip64 locator record (signature at EOCD-20) is never opened,
    also one with a fake offset."""
    fake = b"PK\x06\x07" + struct.pack("<IQI", 0, 0, 1)  # points the Zip64 EOCD to a wrong offset
    with pytest.raises(Unavailable, match="Zip64"):
        list(
            needs_archive.tldr_pages(
                _insert_before_eocd(_zip({"pages.en/common/a.md": "> a"}), fake)
            )
        )


def test_a_zip64_marked_count_and_a_real_zip64_archive_are_refused():
    data = bytearray(_zip({"pages.en/common/a.md": "> a"}))
    last = data.rfind(b"PK\x05\x06")
    data[last + 8 : last + 12] = struct.pack("<HH", 0xFFFF, 0xFFFF)
    with pytest.raises(Unavailable, match="Zip64"):
        list(needs_archive.tldr_pages(bytes(data)))
    with pytest.raises(Unavailable, match="Zip64"):
        list(needs_archive.tldr_pages(_multi_member(0x10000)))  # zipfile really writes Zip64 here


def test_the_default_member_limit_is_below_the_zip64_ceiling_and_effective():
    """The limit is below the most members without Zip64 (65,534): one more than the limit is
    refused by the limit, not by Zip64 (a limit of 100,000 would never apply). The Zip64 message
    names its own reason."""
    assert needs_archive.TLDR_MEMBER_MAX < 0xFFFF
    with pytest.raises(Unavailable, match="too many members"):
        needs_archive.member_count(
            _multi_member(needs_archive.TLDR_MEMBER_MAX + 1), needs_archive.TLDR_MEMBER_MAX
        )
    with pytest.raises(Unavailable, match="65,534 members"):
        needs_archive.member_count(_multi_member(0x10000), needs_archive.TLDR_MEMBER_MAX)


def test_the_central_directory_must_fill_the_region_up_to_the_eocd():
    """A byte between the central directory and the EOCD, or a header count that differs from the
    EOCD, is refused."""
    data = _zip({f"pages.en/common/{i}.md": "> a" for i in range(3)})
    with pytest.raises(Unavailable, match="broken"):
        list(needs_archive.tldr_pages(_insert_before_eocd(data, b"GAP")))
    false = bytearray(data)
    last = false.rfind(b"PK\x05\x06")
    false[last + 8 : last + 12] = struct.pack("<HH", 2, 2)  # there are 3 headers, the EOCD says 2
    with pytest.raises(Unavailable, match="contradicts"):
        list(needs_archive.tldr_pages(bytes(false)))


def test_it_is_refused_if_zipfile_reads_another_count(monkeypatch):
    """Double check: if the parsers differ (here with a fake count), the member count of ZipFile
    does not equal ours, and the archive is refused."""
    data = _zip({"pages.en/common/a.md": "> a", "pages.en/common/b.md": "> b"})
    monkeypatch.setattr(needs_archive, "member_count", lambda *_a: 1)
    with pytest.raises(Unavailable, match="counts differ"):
        list(needs_archive.tldr_pages(data))
