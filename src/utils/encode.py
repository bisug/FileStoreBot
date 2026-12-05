import base64

FILE_PREFIX = "link_"
BATCH_PREFIX = "batchlink_"


def encode_payload(*parts: str | int) -> str:
    raw = "_".join(str(part) for part in parts)
    return base64.urlsafe_b64encode(raw.encode(), padded=False).decode()


def decode_payload(payload: str) -> tuple[str, ...]:
    decoded = base64.urlsafe_b64decode(payload, padded=False).decode()
    return tuple(decoded.split("_"))
