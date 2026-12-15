"""HTTP client for the Mallard/Crafty backend API (stdlib only)."""

from __future__ import annotations

import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

from .exit_codes import (
    ApiError,
    AuthError,
    MallardError,
    PartialError,
    TimeoutErrorCli,
    UsageError,
)
from .redact import Redactor


class MallardClient:
    def __init__(
        self,
        url: Optional[str],
        *,
        token: Optional[str] = None,
        tls_verify: bool = True,
        timeout: float = 30.0,
        redactor: Optional[Redactor] = None,
    ):
        self.url = (url or "").rstrip("/")
        self.token = token
        self.tls_verify = tls_verify
        self.timeout = timeout
        self.redactor = redactor or Redactor([token] if token else [])

        if tls_verify:
            self._ssl_context: Optional[ssl.SSLContext] = None
        else:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            self._ssl_context = context
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self._ssl_context)
        )

    def require_url(self) -> str:
        if not self.url:
            raise UsageError(
                "No panel URL configured for this profile",
                code="NO_PANEL_URL",
                hint=(
                    "Run `mallard config profile set --url https://127.0.0.1:8443`, "
                    "or set MALLARD_URL."
                ),
            )
        return self.url

    def _build_url(self, path: str, params: Optional[dict[str, Any]] = None) -> str:
        base = self.require_url()
        if not path.startswith("/"):
            path = "/" + path
        url = base + path
        if params:
            encoded = urllib.parse.urlencode(
                [(k, v) for k, v in params.items() if v is not None], doseq=True
            )
            if encoded:
                url += ("&" if "?" in url else "?") + encoded
        return url

    def _headers(self, extra: Optional[dict[str, str]] = None, auth: bool = True) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "mallard-cli/1.0",
        }
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if extra:
            headers.update(extra)
        return headers

    def _open(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Any = None,
        raw_body: Optional[bytes] = None,
        headers: Optional[dict[str, str]] = None,
        auth: bool = True,
        timeout: Optional[float] = None,
    ):
        url = self._build_url(path, params)
        data: Optional[bytes] = None
        req_headers = self._headers(headers, auth=auth)
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif raw_body is not None:
            data = raw_body
        request = urllib.request.Request(url, data=data, headers=req_headers, method=method.upper())
        effective_timeout = timeout if timeout is not None else self.timeout
        try:
            return self._opener.open(request, timeout=effective_timeout)
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read()
            except Exception:
                pass
            self._raise_http_error(exc.code, exc.reason, body, exc.headers.get("Content-Type", ""))
        except (socket.timeout, TimeoutError) as exc:
            raise TimeoutErrorCli(
                f"Request timed out after {effective_timeout:g}s ({method.upper()} {path})",
                code="TIMEOUT",
            ) from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise TimeoutErrorCli(
                    f"Request timed out after {effective_timeout:g}s ({method.upper()} {path})",
                    code="TIMEOUT",
                ) from exc
            if isinstance(reason, ssl.SSLError):
                raise PartialError(
                    f"TLS error contacting {self.url}: {reason}",
                    code="TLS_ERROR",
                    hint="Use a trusted certificate or configure `config profile set --tls-verify false` / `--insecure` for a self-signed local panel.",
                ) from exc
            raise PartialError(
                f"Cannot reach the Mallard backend at {self.url}: {reason}",
                code="CONNECTION_FAILED",
                hint="Check the panel URL/profile, that Crafty is running, and network access.",
            ) from exc
        except ssl.SSLError as exc:
            raise PartialError(
                f"TLS error contacting {self.url}: {exc}",
                code="TLS_ERROR",
                hint="Use a trusted certificate or configure `config profile set --tls-verify false` / `--insecure` for a self-signed local panel.",
            ) from exc
        except OSError as exc:
            raise PartialError(
                f"Network error contacting the Mallard backend: {exc}",
                code="CONNECTION_FAILED",
            ) from exc

    def _raise_http_error(self, status: int, reason: str, body: bytes, content_type: str):
        text = body.decode("utf-8", errors="replace").strip()
        parsed: Any = None
        if text:
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
        code = f"HTTP_{status}"
        message = reason or f"HTTP {status}"
        details: Any = None
        hint: Optional[str] = None
        if isinstance(parsed, dict):
            code = str(parsed.get("error") or parsed.get("code") or code)
            raw_msg = (
                parsed.get("error_data")
                or parsed.get("message")
                or parsed.get("detail")
                or message
            )
            if isinstance(raw_msg, (dict, list)):
                message = json.dumps(raw_msg, ensure_ascii=True)[:1000]
            else:
                message = str(raw_msg)
            if isinstance(parsed.get("data"), dict) and parsed["data"].get("message"):
                message = str(parsed["data"]["message"])
            details = self.redactor.redact_obj(parsed)
        elif text:
            message = text[:500]
        if code == "TOO_MANY_ATTEMPTS":
            hint = "Wait for the login cooldown to expire before retrying."
        elif code in ("INCORRECT_CREDENTIALS", "ACCOUNT_DISABLED", "PASSWORD_AUTH_DISABLED"):
            hint = "Verify the account, password/MFA method, or use `mallard auth login`."
        elif status == 401:
            hint = "Run `mallard auth login`, set MALLARD_TOKEN, or check the saved API token."
        elif status == 403:
            hint = "The signed-in account or API key lacks the required permission."
        elif status == 404:
            hint = "Check the server ID/name and resource identifier."
        if parsed is None:
            details = self.redactor.redact_text(text[:2000]) if text else None
        raise ApiError(
            self.redactor.redact_text(message),
            code=code,
            http_status=status,
            details=details,
            hint=hint,
        )

    def _parse_json_body(self, raw: bytes, *, method: str, path: str) -> Any:
        if not raw:
            return {}
        text = raw.decode("utf-8", errors="replace")
        try:
            return json.loads(text)
        except ValueError as exc:
            raise PartialError(
                f"Backend returned a non-JSON response for {method.upper()} {path}",
                code="MALFORMED_RESPONSE",
                details=self.redactor.redact_text(text[:500]),
            ) from exc

    def api(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Any = None,
        raw_body: Optional[bytes] = None,
        headers: Optional[dict[str, str]] = None,
        auth: bool = True,
        timeout: Optional[float] = None,
        unwrap: bool = True,
        missing_auth_hint: bool = True,
    ) -> Any:
        if auth and missing_auth_hint and not self.token:
            raise AuthError(
                "No credentials configured for this profile",
                code="AUTH_REQUIRED",
                hint="Run `mallard auth login` or set MALLARD_TOKEN / a credential helper.",
            )
        response = self._open(
            method,
            path,
            params=params,
            json_body=json_body,
            raw_body=raw_body,
            headers=headers,
            auth=auth,
            timeout=timeout,
        )
        http_status = getattr(response, "status", None)
        try:
            with response:
                raw = response.read()
        except (socket.timeout, TimeoutError) as exc:
            raise TimeoutErrorCli(f"Timed out reading response for {method.upper()} {path}") from exc
        body = self._parse_json_body(raw, method=method, path=path)
        if unwrap and isinstance(body, dict):
            status = body.get("status")
            if status == "ok":
                if "data" in body:
                    return body["data"]
                return {"status": "ok"}
            if status == "error" or body.get("error"):
                code = str(body.get("error") or "API_ERROR")
                msg_raw = body.get("error_data") or body.get("message") or code
                if isinstance(msg_raw, (dict, list)):
                    msg = json.dumps(msg_raw, ensure_ascii=True)[:1000]
                else:
                    msg = str(msg_raw)
                if code == "SERVER_LIMIT_REACHED":
                    msg = msg or "Server creation limit reached"
                raise ApiError(
                    self.redactor.redact_text(msg),
                    code=code,
                    http_status=http_status,
                    details=self.redactor.redact_obj(body),
                )
            return body
        return body

    def get(self, path: str, *, params: Optional[dict[str, Any]] = None, **kwargs: Any) -> Any:
        return self.api("GET", path, params=params, **kwargs)

    def post(
        self,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.api("POST", path, json_body=json_body, params=params, **kwargs)

    def patch(
        self,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.api("PATCH", path, json_body=json_body, params=params, **kwargs)

    def delete(
        self,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.api("DELETE", path, json_body=json_body, params=params, **kwargs)

    def text(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        auth: bool = True,
        accept: str = "*/*",
    ) -> tuple[str, str]:
        response = self._open(
            method,
            path,
            params=params,
            headers={"Accept": accept},
            auth=auth,
        )
        with response:
            raw = response.read()
            content_type = response.headers.get("Content-Type", "")
        try:
            return raw.decode("utf-8", errors="replace"), content_type
        except Exception:
            return repr(raw), content_type

    def download(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        dest: Optional[str] = None,
        stdout_stream=None,
        chunk_size: int = 64 * 1024,
    ) -> dict[str, Any]:
        """Download a binary response to a file or a binary stream.

        Returns metadata (`bytes_written`, `sha256`, `content_type`, `filename`).
        """
        import hashlib

        response = self._open(
            method,
            path,
            params=params,
            headers={"Accept": "*/*"},
            auth=True,
        )
        hasher = hashlib.sha256()
        total = 0
        content_type = response.headers.get("Content-Type", "")
        disposition = response.headers.get("Content-Disposition", "")
        filename = None
        if "filename=" in disposition:
            filename = disposition.split("filename=", 1)[1].strip().strip('"').strip("'")
        target = None
        try:
            with response:
                if stdout_stream is not None:
                    while True:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        hasher.update(chunk)
                        total += len(chunk)
                        stdout_stream.write(chunk)
                    try:
                        stdout_stream.flush()
                    except Exception:
                        pass
                else:
                    target_path = __import__("pathlib").Path(dest)
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target = open(target_path, "wb")
                    with target:
                        while True:
                            chunk = response.read(chunk_size)
                            if not chunk:
                                break
                            hasher.update(chunk)
                            total += len(chunk)
                            target.write(chunk)
        except (socket.timeout, TimeoutError) as exc:
            raise TimeoutErrorCli("Download timed out") from exc
        except OSError as exc:
            raise MallardError(
                f"Could not write download to {dest}: {exc}", code="WRITE_FAILED"
            ) from exc
        return {
            "bytes_written": total,
            "sha256": hasher.hexdigest(),
            "content_type": content_type,
            "filename": filename,
            "output": dest,
        }

    def upload_raw(
        self,
        path: str,
        data: bytes,
        *,
        headers: dict[str, str],
        timeout: Optional[float] = None,
    ) -> Any:
        response = self._open(
            "POST",
            path,
            raw_body=data,
            headers=headers,
            auth=True,
            timeout=timeout,
        )
        with response:
            raw = response.read()
        body = self._parse_json_body(raw, method="POST", path=path)
        if isinstance(body, dict):
            if body.get("status") in ("ok", "completed"):
                return body.get("data", body)
            if body.get("status") in ("error", "partial"):
                code = str(body.get("error") or "UPLOAD_FAILED")
                details = body.get("data") if isinstance(body.get("data"), dict) else {}
                msg = details.get("message") if isinstance(details, dict) else None
                raise ApiError(
                    self.redactor.redact_text(str(msg or code)),
                    code=code,
                    http_status=response.status,
                    details=self.redactor.redact_obj(body),
                )
        return body
