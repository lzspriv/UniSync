import ssl
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlparse

import requests
import urllib3
from requests.adapters import HTTPAdapter
from urllib3.exceptions import InsecureRequestWarning
from urllib3.util.retry import Retry


REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

urllib3.disable_warnings(InsecureRequestWarning)

RETRY_POLICY = Retry(
    total=1,
    connect=0,
    read=1,
    status=1,
    raise_on_status=False,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
)

TLS12_ONLY_HOSTS = {
    "www.hakka.ntnu.edu.tw",
    "www.iaao.ntnu.edu.tw",
    "www.ohsp.ntnu.edu.tw",
}


class LegacySSLAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        context = ssl.create_default_context()
        context.set_ciphers("DEFAULT@SECLEVEL=1")
        kwargs["ssl_context"] = context
        return super().init_poolmanager(*args, **kwargs)


class TLS12Adapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        kwargs["ssl_context"] = context
        return super().init_poolmanager(*args, **kwargs)


class FingerprintSSLAdapter(HTTPAdapter):
    def __init__(self, certificate_sha256, *args, **kwargs):
        self.certificate_sha256 = certificate_sha256
        super().__init__(*args, **kwargs)

    def cert_verify(self, conn, url, verify, cert):
        super().cert_verify(conn, url, False, cert)
        conn.assert_fingerprint = self.certificate_sha256


def build_request_options(scraper_config=None):
    options = {
        "headers": REQUEST_HEADERS,
        "timeout": scraper_config.get("timeout", 10) if scraper_config else 10,
    }
    if scraper_config and scraper_config.get("verify_ssl") is False:
        options["verify"] = False
    return options


_host_sessions = ContextVar("host_sessions", default=None)


class SourceSession(requests.Session):
    """Only share identical successful list GETs during one host's work."""

    def __init__(self, shared_urls):
        super().__init__()
        self.shared_urls = shared_urls
        self.pages = {}

    def get(self, url, **kwargs):
        if url not in self.shared_urls or kwargs.get("params"):
            return super().get(url, **kwargs)
        key = (url, tuple(sorted(kwargs.get("headers", {}).items())))
        if key not in self.pages:
            response = super().get(url, **kwargs)
            if response.status_code == 200:
                self.pages[key] = response
            return response
        return self.pages[key]


@contextmanager
def host_sessions(shared_urls):
    sessions = {}
    token = _host_sessions.set((sessions, shared_urls))
    try:
        yield
    finally:
        _host_sessions.reset(token)
        for session in sessions.values():
            session.close()


def create_request_session(url, scraper_config=None):
    parsed_url = urlparse(url)
    origin = f"{parsed_url.scheme}://{parsed_url.netloc}"
    certificate_sha256 = (scraper_config or {}).get("tls_certificate_sha256")
    key = (origin, certificate_sha256, (scraper_config or {}).get("verify_ssl", True))
    scope = _host_sessions.get()
    if scope is not None:
        sessions, shared_urls = scope
        if key in sessions:
            return sessions[key]
        session = SourceSession(shared_urls)
        sessions[key] = session
    else:
        session = requests.Session()
    if certificate_sha256:
        session.mount(
            origin,
            FingerprintSSLAdapter(
                certificate_sha256,
                max_retries=RETRY_POLICY,
            ),
        )
    elif parsed_url.netloc.lower() in TLS12_ONLY_HOSTS:
        session.mount(
            origin,
            TLS12Adapter(max_retries=RETRY_POLICY),
        )
    elif parsed_url.netloc.lower() == "pr.ntnu.edu.tw":
        session.mount(
            "https://pr.ntnu.edu.tw",
            LegacySSLAdapter(max_retries=RETRY_POLICY),
        )
    else:
        adapter = HTTPAdapter(max_retries=RETRY_POLICY)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
    return session
