"""Validate a bounded snapshot and re-encode its pixels without client metadata."""

import os
import subprocess
import sys
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

if __name__ == "__main__":
    # Start only the decoder, without importing application settings or database modules.
    from policy import MAX_BYTES, MAX_DIMENSION, MAX_PIXELS, MediaError
else:
    from .policy import MAX_BYTES, MAX_DIMENSION, MAX_PIXELS, MediaError


@dataclass(frozen=True)
class VerifiedImage:
    data: bytes = field(repr=False)
    content_type: str
    extension: str
    width: int
    height: int
    sha256: str


def validate_metadata(filename: str, content_type: str, declared_size: int) -> None:
    if not 1 <= declared_size <= MAX_BYTES:
        raise MediaError("PAYLOAD_TOO_LARGE")
    suffix = filename.rsplit(".", 1)[-1].lower()
    valid_suffixes = {"image/jpeg": {"jpg", "jpeg"}, "image/png": {"png"}}
    if (content_type not in valid_suffixes or suffix not in valid_suffixes[content_type]
            or not 1 <= len(filename) <= 255 or filename.count(".") != 1 or not filename.split(".")[0].strip()
            or any(c in filename for c in ("/", "\\")) or any(ord(c) < 32 for c in filename)):
        raise MediaError("MEDIA_TYPE_NOT_ALLOWED")


def verify_image(data: bytes, *, filename: str, content_type: str, declared_size: int) -> VerifiedImage:
    if not data or len(data) > MAX_BYTES:
        raise MediaError("PAYLOAD_TOO_LARGE")
    if len(data) != declared_size:
        raise MediaError("MEDIA_METADATA_MISMATCH")
    validate_metadata(filename, content_type, declared_size)
    expected_format = "JPEG" if content_type == "image/jpeg" else "PNG"
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as source:
            if source.format != expected_format:
                raise MediaError("MEDIA_METADATA_MISMATCH")
            width, height = source.size
            if (width > MAX_DIMENSION or height > MAX_DIMENSION or width * height > MAX_PIXELS
                    or getattr(source, "n_frames", 1) != 1):
                raise MediaError("MEDIA_INVALID_IMAGE")
            source.load()
            oriented = ImageOps.exif_transpose(source)
            converted = oriented.convert("RGB" if expected_format == "JPEG" else "RGBA")
            try:
                converted.info.clear()
                output = BytesIO()
                converted.save(output, format=expected_format)
                result = output.getvalue()
                if len(result) > MAX_BYTES:
                    raise MediaError("PAYLOAD_TOO_LARGE")
                return VerifiedImage(result, content_type, "jpg" if expected_format == "JPEG" else "png",
                                     converted.width, converted.height, sha256(result).hexdigest())
            finally:
                converted.close()
                oriented.close()
    except MediaError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise MediaError("MEDIA_INVALID_IMAGE") from None


_errors = ("MEDIA_INVALID_IMAGE", "MEDIA_METADATA_MISMATCH", "PAYLOAD_TOO_LARGE", "MEDIA_TYPE_NOT_ALLOWED")


def verify_isolated(data, filename, content_type, size, *, timeout, memory_mib):
    validate_metadata(filename, content_type, size)
    extension = "jpg" if content_type == "image/jpeg" else "png"
    try:
        result = subprocess.run(
            [sys.executable, "-Es", __file__, str(memory_mib), content_type, extension, str(size)],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
            env={k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ},
        )
    except (OSError, subprocess.TimeoutExpired):
        raise MediaError("MEDIA_VERIFICATION_BUSY") from None
    if 10 <= result.returncode < 10 + len(_errors):
        raise MediaError(_errors[result.returncode - 10])
    if result.returncode or not 4 < len(result.stdout) <= MAX_BYTES + 4:
        raise MediaError("MEDIA_VERIFICATION_BUSY")
    width = int.from_bytes(result.stdout[:2], "big")
    height = int.from_bytes(result.stdout[2:4], "big")
    pixels = result.stdout[4:]
    return VerifiedImage(pixels, content_type, extension, width, height, sha256(pixels).hexdigest())


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        limit = int(sys.argv[1]) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    try:
        image = verify_image(sys.stdin.buffer.read(MAX_BYTES + 1), filename="cover." + sys.argv[3],
                             content_type=sys.argv[2], declared_size=int(sys.argv[4]))
    except MediaError as exc:
        raise SystemExit(10 + _errors.index(exc.code)) from None
    sys.stdout.buffer.write(image.width.to_bytes(2, "big") + image.height.to_bytes(2, "big") + image.data)
