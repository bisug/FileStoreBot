import asyncio
import json
import urllib.error
import urllib.parse
import urllib.request


def _get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode())


async def shorten_link(api_url: str, api_key: str, link: str) -> str:
    if link.startswith("http://"):
        link = "https://" + link.removeprefix("http://")
    separator = "&" if "?" in api_url else "?"
    query = urllib.parse.urlencode({"api": api_key, "url": link})
    try:
        data = await asyncio.to_thread(_get_json, f"{api_url}{separator}{query}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ValueError(f"Shortener request failed: {exc}") from exc
    if data.get("status") != "success":
        raise ValueError(str(data.get("message", "Shortener request failed")))
    shortened = data.get("shortenedUrl") or data.get("shortened_url")
    if not shortened:
        raise ValueError("Shortener returned no URL")
    return str(shortened)
