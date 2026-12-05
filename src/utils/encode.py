import base64

FILE_PREFIX = "link_"
BATCH_PREFIX = "batchlink_"


def encode_payload(*parts: str | int) -> str:
    raw = "_".join(str(part) for part in parts)
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_payload(payload: str) -> tuple[str, ...]:
    padded = payload + "=" * (-len(payload) % 4)
    decoded = base64.urlsafe_b64decode(padded.encode()).decode()
    return tuple(decoded.split("_"))


def parse_start_param(text: str) -> tuple[str, tuple[str, ...]] | None:
    for prefix in (FILE_PREFIX, BATCH_PREFIX):
        marker = f"/start {prefix}"
        if text.startswith(marker):
            return prefix, decode_payload(text[len(marker) :].strip())
    return None
