"""Archive opener of the need text builder (`needs_builder`).

The downloaded Debian `.xz` and `.bz2` files and the tldr zip are untrusted data. They are
opened in memory only (no member is written to disk). The compressed and unpacked sizes, the xz
decoder memory, the zip member count (read without opening the `ZipFile`, `member_count`) and
the total unpacked size (raw bytes) are limited. An encrypted member or one with an unsupported
method is refused. An error message holds no outside text (member names), only the error class."""

import bz2
import io
import lzma
import struct
import zipfile
import zlib
from collections.abc import Iterator

from builtalready.core.texts import recipe_text
from builtalready.infra.net import Unavailable

OPEN_MAX = 256 << 20  # unpacked Debian file (bytes; Sources is about 60 MB)
XZ_MEMORY = 128 << 20  # xz decoder memory (Debian uses an 8 MB dictionary; bz2 needs at most 4 MB)
TLDR_PAGE_MAX = 64 << 10  # one unpacked page (bytes)
TLDR_TOTAL_MAX = 64 << 20  # all unpacked pages (bytes; in practice about 10 MB)
# Zip members (in practice about 51,000, all languages). A zip without Zip64 holds at most 65,534
# members (more needs Zip64, which is refused on its own). The limit must be below that, or it
# would never apply.
TLDR_MEMBER_MAX = 60_000
ZIP_ERRORS = (
    zipfile.BadZipFile,
    OSError,
    EOFError,
    zlib.error,
    RuntimeError,
    NotImplementedError,
    struct.error,
)
ZIP_METHODS = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
# signatures of the zip records
EOCD = b"PK\x05\x06"  # end of central directory
ZIP64_POSITION = b"PK\x06\x07"  # where the Zip64 end record lies
CENTRAL = b"PK\x01\x02"  # a header of the central directory


def unpack(data: bytes, opener: "bz2.BZ2Decompressor | lzma.LZMADecompressor") -> str:
    """Unpack the compressed body to at most `OPEN_MAX` bytes and return the text.

    An archive that exceeds the limit or is truncated raises `Unavailable`."""
    try:
        unpacked = opener.decompress(data, OPEN_MAX)
    except (OSError, EOFError, lzma.LZMAError, MemoryError) as error:
        raise Unavailable(f"the archive could not be opened ({type(error).__name__})") from error
    if not opener.eof:
        raise Unavailable("the archive is truncated or exceeds the unpacked size limit")
    return unpacked.decode("utf-8", "replace")


def tldr_pages(data: bytes) -> Iterator[tuple[str, str]]:
    """Stream the English pages of the zip as (command, text).

    Only a member is taken whose name fully matches `recipe_text.TLDR_PATH` (no path escape), that
    is stored or deflated, and not encrypted. A limit that is exceeded raises `Unavailable`."""
    try:
        count = member_count(data, TLDR_MEMBER_MAX)  # before `ZipFile` reads the central directory
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) != count:  # double check: zipfile may read another record
                raise Unavailable("broken tldr archive (member counts differ)")
            yield from _pages(archive)
    except ZIP_ERRORS as error:
        raise Unavailable(f"broken tldr archive ({type(error).__name__})") from error


def _central_directory(data: bytes) -> tuple[int, int, int]:
    """Return (member count, start and size of the central directory) from the EOCD record.

    The tldr archive needs no Zip64. An archive with a Zip64 locator, or with a count or size
    marked as Zip64, is refused (zipfile always looks for the Zip64 record; the two parsers must
    not read different records)."""
    eocd = data.rfind(EOCD, max(0, len(data) - 22 - 0xFFFF))
    if eocd < 0 or len(data) < eocd + 22:
        raise Unavailable("broken tldr archive (no end of central directory)")
    count, size = struct.unpack_from("<HI", data, eocd + 10)
    if (
        count == 0xFFFF
        or size == 0xFFFFFFFF
        or data[max(0, eocd - 20) : eocd - 16] == ZIP64_POSITION
    ):
        raise Unavailable(
            "the tldr archive is Zip64 (more than 65,534 members or a 4 GB central directory; "
            "not supported)"
        )
    if size > eocd:
        raise Unavailable("broken tldr archive (central directory size)")
    return count, eocd - size, size


def member_count(data: bytes, limit: int) -> int:
    """Return the zip member count without opening a `ZipFile` (no member object is built).

    It reads the count in the EOCD and counts the central directory headers. The headers must fill
    the region up to the EOCD exactly, and their number must equal the EOCD count. A directory
    that exceeds `limit`, contradicts itself or is broken raises `Unavailable`."""
    count, position, size = _central_directory(data)
    if count > limit:
        raise Unavailable("the tldr archive has too many members")
    headers, end = 0, position + size
    while position < end:
        if data[position : position + 4] != CENTRAL or position + 46 > end:
            raise Unavailable("broken tldr archive (central directory header)")
        name, extra, comment = struct.unpack_from("<HHH", data, position + 28)
        position, headers = position + 46 + name + extra + comment, headers + 1
        if headers > limit:
            raise Unavailable("the tldr archive has too many members")
    if position != end or headers != count:
        raise Unavailable("broken tldr archive (central directory contradicts the EOCD)")
    return headers


def _pages(archive: zipfile.ZipFile) -> Iterator[tuple[str, str]]:
    total = 0
    for member in archive.infolist():
        page = _read_member(archive, member)
        if not page:
            continue
        total += len(page[1])  # raw bytes, not the number of characters of the decoded text
        if total > TLDR_TOTAL_MAX:
            raise Unavailable("the tldr archive exceeds the total unpacked size limit")
        yield page[0], page[1].decode("utf-8", "replace")


def _read_member(archive: zipfile.ZipFile, member: zipfile.ZipInfo) -> tuple[str, bytes] | None:
    named = recipe_text.TLDR_PATH.fullmatch(member.filename)
    if (
        not named
        or member.is_dir()
        or member.flag_bits & 1
        or member.compress_type not in ZIP_METHODS
    ):
        return None  # an encrypted member or an unsupported method is refused
    with archive.open(member) as file:
        body = file.read(TLDR_PAGE_MAX + 1)
    return (named.group(1), body) if len(body) <= TLDR_PAGE_MAX else None
