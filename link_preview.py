"""
link_preview.py — fetch a URL's Open Graph metadata (title, description,
preview image) server-side, so an event card can show a real link
preview instead of a bare pasted URL.

Security note — this is the important part: fetching an arbitrary
user-supplied URL from the server is a classic SSRF (server-side
request forgery) vector. Any invited trip member could paste an
internal-looking address to probe whatever network this app happens to
be deployed on — cloud metadata endpoints (the notorious
169.254.169.254), an internal admin panel, localhost services, etc.
Adding a feature that fetches arbitrary URLs without defending against
this would be irresponsible, so:

  - Only http/https URLs are ever fetched.
  - Before every request (including each redirect hop — a URL that
    *starts* pointing at a normal public site could still redirect
    somewhere private), the hostname is resolved and every resolved IP
    is checked against private/loopback/link-local/reserved/multicast
    ranges. Anything in those ranges is refused.
  - Redirects are followed manually (max 4 hops), not automatically,
    specifically so each hop gets that same check — `requests`'
    built-in redirect following would skip it.
  - Response size is capped while streaming (a page — or a claimed
    "image" — that just keeps sending bytes forever is a denial-of-
    service risk, not a preview).
  - A short timeout, so one slow/hanging site can't stall the app for
    everyone using it.

None of this makes fetching perfectly safe against a sufficiently
creative attacker (DNS rebinding between the check and the connection
is a known residual gap even with this approach), but it covers the
realistic cases for a small trip-planning app and is meaningfully
better than fetching blind.

Failure philosophy: bad *input* (empty string, a non-http scheme, a
host that resolves somewhere private) raises LinkPreviewError with a
message meant for the person, not a stack trace. Anything that goes
wrong purely on the *network* side (timeout, 404, no Open Graph tags,
not HTML at all) degrades gracefully to a bare-link result instead of
raising — a plain clickable link is still useful even without a fancy
preview card.
"""

import ipaddress
import re
import socket
import urllib.parse
from html.parser import HTMLParser

import requests

REQUEST_TIMEOUT = 6
MAX_FETCH_BYTES = 2 * 1024 * 1024  # 2MB — plenty for HTML <head> + a preview image
MAX_REDIRECTS = 4
USER_AGENT = "Mozilla/5.0 (compatible; TripPlannerLinkPreview/1.0; +https://streamlit.io)"


class LinkPreviewError(Exception):
    """Raised for bad input — a message safe to show the person directly."""


def _is_safe_host(hostname):
    """True if `hostname` is safe to connect to — not a private, loopback,
    link-local, reserved, or multicast address. Handles both literal IPs
    (checked directly, no network needed) and domain names (resolved via
    DNS, so every address a name could point to gets checked)."""
    if not hostname:
        return False
    try:
        ip = ipaddress.ip_address(hostname)
        return not (
            ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified
        )
    except ValueError:
        pass  # not a literal IP — it's a domain name, resolve it below

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if (
            ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified
        ):
            return False
    return True


def _normalize_and_validate(raw_url):
    url = (raw_url or "").strip()
    if not url:
        raise LinkPreviewError("Enter a link.")
    # Check for an explicit non-http(s) scheme (javascript:, file:, data:,
    # ftp:, etc.) BEFORE any normalization — otherwise something like
    # "javascript:alert(1)" would get "https://" blindly prepended to it
    # and only fail later (if at all) when "javascript" happens not to
    # resolve as a hostname, which is relying on luck, not validation.
    scheme_match = re.match(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):", url)
    if scheme_match and scheme_match.group(1).lower() not in ("http", "https"):
        raise LinkPreviewError("Only http/https links are supported.")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise LinkPreviewError("Only http/https links are supported.")
    if not parsed.hostname:
        raise LinkPreviewError("That doesn't look like a valid link.")
    if not _is_safe_host(parsed.hostname):
        raise LinkPreviewError("That link can't be previewed.")
    return url


def _stream_capped(resp, max_bytes=MAX_FETCH_BYTES):
    buf = bytearray()
    for chunk in resp.iter_content(8192):
        buf += chunk
        if len(buf) >= max_bytes:
            break
    return bytes(buf)


class _OpenGraphParser(HTMLParser):
    """Pulls og:title / og:description / og:image out of an HTML <head>
    without needing a full HTML parsing library dependency."""

    def __init__(self):
        super().__init__()
        self.og = {}
        self.title_tag = None
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attrs_d = {k: v for k, v in attrs if v is not None}
        if tag == "meta":
            prop = attrs_d.get("property") or attrs_d.get("name")
            content = attrs_d.get("content")
            if prop in ("og:title", "og:description", "og:image", "og:site_name") and content:
                self.og.setdefault(prop, content)
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and self.title_tag is None:
            self.title_tag = data.strip()


def _bare_result(url):
    return {
        "url": url,
        "title": url,
        "description": None,
        "domain": urllib.parse.urlparse(url).netloc,
        "image_bytes": None,
        "image_content_type": None,
    }


def fetch_preview(raw_url):
    """
    Validates and fetches `raw_url`, returning a dict:
        {url, title, description, domain, image_bytes, image_content_type}
    `image_bytes` is the *raw* fetched image (or None) — run it through
    image_utils.compress_image_to_b64 before storing, same as any other
    uploaded photo.

    Raises LinkPreviewError only for bad input (see module docstring).
    Network/parsing problems fall back to a bare-link result rather than
    raising.
    """
    url = _normalize_and_validate(raw_url)

    current = url
    resp = None
    for _ in range(MAX_REDIRECTS):
        parsed = urllib.parse.urlparse(current)
        if parsed.scheme not in ("http", "https") or not _is_safe_host(parsed.hostname):
            return _bare_result(url)
        try:
            resp = requests.get(
                current,
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException:
            return _bare_result(url)

        if resp.is_redirect or resp.is_permanent_redirect:
            location = resp.headers.get("Location")
            if not location:
                return _bare_result(url)
            current = urllib.parse.urljoin(current, location)
            continue
        break
    else:
        return _bare_result(url)  # too many redirects

    if resp is None or resp.status_code >= 400:
        return _bare_result(url)

    content_type = resp.headers.get("Content-Type", "")
    if "text/html" not in content_type:
        return _bare_result(url)

    html_bytes = _stream_capped(resp)
    html_text = html_bytes.decode(resp.encoding or "utf-8", errors="ignore")

    parser = _OpenGraphParser()
    try:
        parser.feed(html_text)
    except Exception:
        pass  # malformed HTML — keep whatever we already parsed, if anything

    title = parser.og.get("og:title") or parser.title_tag or url
    description = parser.og.get("og:description")
    domain = urllib.parse.urlparse(current).netloc

    image_bytes = None
    image_content_type = None
    image_url = parser.og.get("og:image")
    if image_url:
        image_url = urllib.parse.urljoin(current, image_url)
        image_parsed = urllib.parse.urlparse(image_url)
        if image_parsed.scheme in ("http", "https") and _is_safe_host(image_parsed.hostname):
            try:
                img_resp = requests.get(
                    image_url, headers={"User-Agent": USER_AGENT},
                    timeout=REQUEST_TIMEOUT, stream=True,
                )
                if img_resp.status_code < 400:
                    image_bytes = _stream_capped(img_resp)
                    image_content_type = img_resp.headers.get("Content-Type")
            except requests.RequestException:
                pass  # no image preview — the rest of the result is still useful

    return {
        "url": url,
        "title": (title or url).strip()[:200],
        "description": (description or "").strip()[:300] or None,
        "domain": domain,
        "image_bytes": image_bytes,
        "image_content_type": image_content_type,
    }
