"""Bounded, polite transfers with host-scoped API keys and no script execution."""

from contextlib import contextmanager
from email.message import Message
from email.utils import parsedate_to_datetime
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import random
import re
import socket
import tempfile
import time
from urllib.parse import urlsplit, urljoin, unquote
from urllib.robotparser import RobotFileParser
import zipfile

import requests

from libs.structures import FORMATS as STRUCTURES, structure_format

from .manifest import locked
from .models import AcquisitionError, now

USER_AGENT = "A-LiME-Supplementary/1.0 (research literature acquisition)"


def validate_url(url):
    parts = urlsplit(url)
    if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password:
        raise AcquisitionError("blocked", "Unsafe URL scheme or credentials")
    try:
        addresses = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except (OSError, ValueError):
        raise AcquisitionError("failed", "Could not resolve download host", retryable=True) from None
    if not addresses or any(not ipaddress.ip_address(entry[4][0]).is_global for entry in addresses):
        raise AcquisitionError("blocked", "Non-public network destination")


def retry_delay(value):
    try:
        return max(0.0, float(value))
    except (ValueError, TypeError):
        try:
            return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return 0.0


def safe_filename(value):
    # Treat both platform separators as untrusted, including percent escapes.
    name = unquote(str(value)).replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^\w. -]", "_", name, flags=re.UNICODE).strip(". ")
    return name[:160] or "attachment"


def response_filename(url, headers):
    message = Message()
    message["content-disposition"] = headers.get("Content-Disposition", "")
    return message.get_filename() or unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or "attachment"


def validate_file(path, filename, content_type):
    with path.open("rb") as handle:
        head = handle.read(8192)
    if not head:
        raise AcquisitionError("invalid_content", "Empty response")
    if re.search(br"<(?:!doctype\s+html|html|head|body|script)\b", head.lower()):
        raise AcquisitionError("invalid_content", "HTML received instead of an attachment")
    suffix = structure_format(filename) or Path(filename).suffix.lower().lstrip(".")
    text_formats = {"csv", "tsv", "txt", *STRUCTURES}
    if head.startswith(b"%PDF-"):
        try:
            import pymupdf
            with pymupdf.open(path) as document:
                if document.is_encrypted or document.page_count < 1 or document.is_repaired:
                    raise ValueError("Unreadable or incomplete PDF")
                document.load_page(0)
        except Exception:
            raise AcquisitionError("invalid_content", "PDF failed readability validation") from None
        detected = "pdf"
    elif head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                # CRC checks decompress, so bound that work even though files
                # are never extracted. OOXML uses the same container format.
                if len(entries) > 10000 or sum(e.file_size for e in entries) > 500 * 1024**2:
                    raise AcquisitionError("too_large", "Archive validation size limit exceeded")
                if any(e.file_size > max(1, e.compress_size) * 1000 for e in entries):
                    raise AcquisitionError("too_large", "Archive compression ratio limit exceeded")
                if archive.testzip() is not None:
                    raise ValueError("Bad CRC")
                names = set(archive.namelist())
                detected = "zip"
                if "[Content_Types].xml" in names:
                    if "xl/workbook.xml" in names:
                        detected = "xlsm" if "xl/vbaProject.bin" in names else "xlsx"
                    elif "word/document.xml" in names:
                        detected = "docx"
        except AcquisitionError:
            raise
        except Exception:
            raise AcquisitionError("invalid_content", "Invalid or encrypted ZIP/OOXML container") from None
    elif head.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) and suffix in {"xls", "doc"}:
        detected = suffix
    elif suffix in text_formats or content_type.split(";")[0] in {"text/plain", "text/csv", "text/tab-separated-values"}:
        try:
            text = head.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError("Binary response")
        except (UnicodeError, ValueError):
            raise AcquisitionError("invalid_content", "Expected a text attachment") from None
        detected = suffix if suffix in text_formats else "txt"
    elif len(head) > 12 and head[4:8] == b"ftyp":
        detected = "mov" if suffix == "mov" else "mp4"
    elif head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        detected = "avi"
    else:
        raise AcquisitionError("invalid_content", "Unrecognized attachment format")
    # A file advertised as PDF/OOXML must actually be that type.
    if suffix in {"pdf", "xlsx", "xlsm", "docx", "zip", *STRUCTURES} and detected != suffix:
        raise AcquisitionError("invalid_content", "Attachment format disagrees with filename")
    if "application/pdf" in content_type and detected != "pdf":
        raise AcquisitionError("invalid_content", "Attachment format disagrees with Content-Type")
    return detected


class Transport:
    def __init__(self, policy, root, api_keys=None):
        self.policy = policy
        self.http = requests.Session()
        # Avoid ambient netrc credentials and authenticated proxies on redirects.
        self.http.trust_env = False
        self.http.headers["User-Agent"] = USER_AGENT
        self.locks = Path(root).resolve() / ".http"
        self.robots = {}
        self.api_keys = api_keys if api_keys is not None else {"elsevier": os.getenv("ELSEVIER_API_KEY"),
                                                               "springer": os.getenv("SPRINGER_API_KEY")}

    def close(self):
        self.http.close()

    @contextmanager
    def _response(self, url, *, robots=False, json_body=None, accept=None):
        for _ in range(6):
            validate_url(url)
            if not robots:
                self._check_robots(url)
            host = urlsplit(url).hostname.lower()
            key = hashlib.sha256(host.encode()).hexdigest()
            with locked(self.locks / (key + ".lock")) as handle:
                handle.seek(0)
                last = float(handle.read() or 0)
                interval = self.policy.delay
                rules = self.robots.get(urlsplit(url).netloc)
                if rules:
                    interval = max(interval, rules.crawl_delay(USER_AGENT) or rules.crawl_delay("*") or 0)
                time.sleep(max(0, interval - (time.time() - last)))
                response = None
                try:
                    headers = {"Accept": accept} if accept else {}
                    # Scope credentials to the documented HTTPS API, recomputing
                    # on EVERY redirect. Never persist a key in session headers.
                    parts = urlsplit(url)
                    if (parts.scheme == "https" and parts.netloc == "api.elsevier.com"
                            and parts.path.startswith("/content/") and not robots
                            and self.api_keys.get("elsevier")):
                        headers["X-ELS-APIKey"] = self.api_keys["elsevier"]
                    # Springer Nature takes its key as a query parameter. Add
                    # it only to the request, so returned URLs never carry it.
                    params = None
                    if (parts.scheme == "https" and parts.netloc == "api.springernature.com"
                            and not robots and self.api_keys.get("springer")):
                        params = {"api_key": self.api_keys["springer"]}
                    kwargs = dict(stream=True, allow_redirects=False, headers=headers, params=params,
                                  timeout=(self.policy.connect_timeout, self.policy.read_timeout))
                    if json_body is not None:
                        response = self.http.post(url, json=json_body, **kwargs)
                    else:
                        response = self.http.get(url, **kwargs)
                    if response.status_code in {301, 302, 303, 307, 308}:
                        target = response.headers.get("Location")
                        if not target:
                            raise AcquisitionError("failed", "Redirect without Location")
                        url = urljoin(url, target)
                        if response.status_code in {301, 302, 303}:
                            json_body = None
                        continue
                    if response.status_code >= 400:
                        code = response.status_code
                        status = "blocked" if code in {401, 403} else "not_found" if code in {404, 410} else "failed"
                        raise AcquisitionError(status, f"HTTP {code}", http_status=code,
                                               retryable=code == 429 or code in {500, 502, 503, 504},
                                               retry_after=retry_delay(response.headers.get("Retry-After")))
                    yield response, url
                    return
                except requests.RequestException:
                    raise AcquisitionError("failed", "Network transfer failed", retryable=True) from None
                finally:
                    if response is not None:
                        response.close()
                    handle.seek(0)
                    handle.truncate()
                    handle.write(str(time.time()))
                    handle.flush()
        raise AcquisitionError("failed", "Redirect limit exceeded")

    def _check_robots(self, url):
        parts = urlsplit(url)
        if parts.netloc not in self.robots:
            robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
            try:
                body, _ = self.read(robots_url, limit=512 * 1024, robots=True)
                rules = RobotFileParser()
                rules.parse(body.decode("utf-8", errors="replace").splitlines())
            except AcquisitionError as exc:
                # RFC 9309 §2.3.1.3: 4xx means robots.txt is unavailable,
                # not that the requested public attachment is forbidden.
                # In particular S3 roots return 403 while file URLs are public.
                # Keep timeout/rate-limit/network/5xx outcomes fail-closed.
                unavailable = exc.http_status is not None and 400 <= exc.http_status < 500 and exc.http_status not in {408, 429}
                if not unavailable:
                    raise AcquisitionError("blocked", f"Could not establish robots policy for {parts.hostname}: {exc}") from None
                rules = RobotFileParser()
                rules.parse([])
            self.robots[parts.netloc] = rules
        if not self.robots[parts.netloc].can_fetch(USER_AGENT, url):
            raise AcquisitionError("blocked", "Disallowed by robots policy")

    def _transfer(self, url, sink, limit, *, robots=False, json_body=None, accept=None):
        with self._response(url, robots=robots, json_body=json_body, accept=accept) as (response, final_url):
            length = response.headers.get("Content-Length", "")
            if length.isdigit() and int(length) > limit:
                raise AcquisitionError("too_large", "Declared size exceeds transfer limit")
            total, start = 0, time.monotonic()
            for chunk in response.iter_content(128 * 1024):
                if time.monotonic() - start > self.policy.transfer_timeout:
                    raise AcquisitionError("failed", "Transfer time limit exceeded", retryable=True)
                total += len(chunk)
                if total > limit:
                    raise AcquisitionError("too_large", "Transfer byte limit exceeded")
                sink.write(chunk)
            if length.isdigit() and not response.headers.get("Content-Encoding") and int(length) != total:
                raise AcquisitionError("failed", "Incomplete response body", retryable=True)
            return {"final_url": final_url, "bytes": total, "http_status": response.status_code,
                    "content_type": response.headers.get("Content-Type", ""),
                    "original_filename": response_filename(final_url, response.headers),
                    "etag": response.headers.get("ETag"), "last_modified": response.headers.get("Last-Modified")}

    def _retry(self, operation, attempts_log=None):
        for attempt in range(self.policy.attempts):
            try:
                return operation()
            except AcquisitionError as exc:
                if attempts_log is not None:
                    attempts_log.append({"at": now(), "error": str(exc), "status": exc.status,
                                         "http_status": exc.http_status, "retryable": exc.retryable})
                if not exc.retryable or attempt + 1 == self.policy.attempts:
                    raise
                wait = max(exc.retry_after, 2**attempt + random.random())
                # Persist long server-directed waits instead of occupying a worker.
                if wait > 60:
                    raise
                time.sleep(wait)

    def read(self, url, limit=5 * 1024**2, *, robots=False, json_body=None, accept=None):
        import io

        def operation():
            body = io.BytesIO()
            meta = self._transfer(url, body, limit, robots=robots, json_body=json_body, accept=accept)
            return body.getvalue(), meta
        return self._retry(operation)

    def read_json(self, url, payload=None):
        """Public API retrieval; POST is used only for read-only search endpoints."""
        body, meta = self.read(url, json_body=payload, accept="application/json")
        try:
            return json.loads(body), meta
        except (ValueError, UnicodeError):
            raise AcquisitionError("invalid_content", "API did not return valid JSON") from None

    def download(self, url, directory, asset_id, limit, attempts_log, *, filename_hint=None):
        directory.mkdir(parents=True, exist_ok=True)

        def operation():
            fd, name = tempfile.mkstemp(prefix=f".{asset_id}-", suffix=".part", dir=directory)
            import os
            path = Path(name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    meta = self._transfer(url, handle, limit)
                if filename_hint and not Path(meta["original_filename"]).suffix:
                    meta["response_filename"] = meta["original_filename"]
                    meta["original_filename"] = filename_hint
                detected = validate_file(path, meta["original_filename"], meta["content_type"])
                if detected not in self.policy.formats:
                    raise AcquisitionError("skipped_policy", "Detected format excluded by policy")
                from .manifest import checksum
                digest = checksum(path)
                filename = safe_filename(meta["original_filename"])
                suffix = Path(filename).suffix.lower().lstrip(".")
                if detected in {"pdf", "docx", "xlsx", "xlsm", "zip"} and suffix != detected:
                    # A generic server name ("f.txt") must not hide the real type.
                    hint = safe_filename(filename_hint) if filename_hint else ""
                    if Path(hint).suffix.lower().lstrip(".") == detected:
                        filename = hint
                    else:
                        filename = (Path(filename).stem if suffix else filename) + "." + detected
                target = directory / f"{asset_id}__{digest[:12]}__{filename}"
                os.replace(path, target)
                return {**meta, "format": detected, "sha256": digest,
                        "path": str(Path("assets") / target.name), "validation": "passed"}
            finally:
                path.unlink(missing_ok=True)
        return self._retry(operation, attempts_log)
