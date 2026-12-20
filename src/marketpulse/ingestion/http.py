"""Bounded provider calls with sanitized errors."""

import time

import httpx


class ProviderError(RuntimeError):
    pass


def request_json(client: httpx.Client, method: str, path: str, *, attempts: int = 3, **kwargs):
    """Retry read-only transport failures and 429/5xx. Submit writes at most once."""
    attempts = attempts if method.upper() == "GET" else 1
    for attempt in range(attempts):
        try:
            response = client.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            if attempt + 1 == attempts:
                raise ProviderError(f"Provider transport failure ({type(exc).__name__})") from None
            time.sleep(2**attempt)
            continue
        if response.is_success:
            try:
                return response.json()
            except ValueError:
                raise ProviderError("Provider returned invalid JSON") from None
        code = response.status_code
        if attempt + 1 == attempts or (code != 429 and code < 500):
            raise ProviderError(f"Provider returned HTTP {code}")
        delay = response.headers.get("retry-after", "")
        if code == 429 and delay and (not delay.isdecimal() or int(delay) > 15):
            raise ProviderError("Provider rate limited the request; retry later")
        time.sleep(max(2**attempt, int(delay) if delay.isdecimal() else 0))
    raise ValueError("At least one request attempt is required")
