import hashlib
import io
import sys

import zstandard as zstd

# Fixed, trusted in-memory demonstration, not a decompressor for arbitrary users.
first = b"000021,2\n"
second = b"000042,5\n"
writer = zstd.ZstdCompressor(write_checksum=True)
frame_a = writer.compress(first)
frame_b = writer.compress(second)
source = frame_a + frame_b
manifest = hashlib.sha256(first + second).hexdigest()


def strict_frames(payload, frame_count, sha256):
    chunks = []
    for _ in range(frame_count):
        decoder = zstd.ZstdDecompressor().decompressobj()
        decoded = decoder.decompress(payload)
        if not decoder.eof:
            raise ValueError("incomplete frame")
        chunks.append(decoded)
        payload = decoder.unused_data
    if payload:
        raise ValueError("extra compressed data")
    result = b"".join(chunks)
    if hashlib.sha256(result).hexdigest() != sha256:
        raise ValueError("manifest mismatch")
    return result


def rows(text):
    return [(line.split(b",")[0].decode("ascii"), int(line.split(b",")[1]))
            for line in text.splitlines()]


one = zstd.ZstdDecompressor().decompress(source)
assert rows(one) == [("000021", 2)]
try:
    zstd.ZstdDecompressor().decompress(source, allow_extra_data=False)
except zstd.ZstdError:
    pass
else:
    raise AssertionError("single-frame contract silently accepted a second frame")

with zstd.ZstdDecompressor().stream_reader(io.BytesIO(source), read_across_frames=True) as reader:
    assert reader.read() == first + second

published = [("old", 1)]
for fixture, reason in [(source[:-2], "incomplete frame"), (source + frame_b, "extra compressed data")]:
    try:
        published = rows(strict_frames(fixture, 2, manifest))
    except ValueError as error:
        assert str(error) == reason, error
    else:
        raise AssertionError(f"accepted {reason}")
    assert published == [("old", 1)]
published = rows(strict_frames(source, 2, manifest))
assert published == [("000021", 2), ("000042", 5)]
assert sum(units for _, units in published) == 7
print(f"Python={sys.version.split()[0]} python-zstandard={zstd.__version__} libzstd={zstd.ZSTD_VERSION}")
print("default single-frame=1 row/2 units; complete archive=2 rows/7 units")
print("strict rejects missing checksum tail and extra frame; retained old row")
