"""Endpoint rules shared by the optional clients. No DNS or SDK imports."""

from ipaddress import ip_address, ip_network
from typing import Optional
from urllib.parse import urlsplit

_PRIVATE = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))


def local_endpoint(url: str) -> bool:
    """Recognize explicit loopback or private IP URLs, not arbitrary host names."""
    try:
        parts = urlsplit(url)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or parts.port == 0
            or "\\" in url
        ):
            return False
        if parts.hostname == "localhost":
            return True
        address = ip_address(parts.hostname)
        return address.is_loopback or any(address in net for net in _PRIVATE)
    except ValueError:
        return False


def ollama_url(host: str) -> str:
    """Normalize bare Ollama addresses for both requests and the SDK."""
    host = host.strip()
    bare = "://" not in host
    if bare and host.startswith(":") and host[1:].isdigit():
        host = "127.0.0.1" + host
    url = "http://" + host if bare else host
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.port == 0
        or "\\" in host
    ):
        raise ValueError("Invalid Ollama address. Use an HTTP(S) URL without credentials.")
    if bare and parts.port is None:
        return parts._replace(netloc=parts.netloc.rstrip(":") + ":11434").geturl()
    return url


def require_ollama_key(url: str, key: Optional[str]) -> None:
    """Reject missing credentials for hosted Ollama before sending a prompt."""
    name = (urlsplit(url).hostname or "").rstrip(".")
    if (name == "ollama.com" or name.endswith(".ollama.com")) and not (key or "").strip():
        raise ValueError("Set OLLAMA_API_KEY for hosted Ollama or configure a local OLLAMA_HOST")
