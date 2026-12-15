"""HTTP boundary for user-supplied Bilibili media, images and short links."""
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

import requests
import urllib3

DOMAINS = ("bilibili.com", "b23.tv", "bili2233.cn", "biliapi.net", "biliimg.com",
           "hdslb.com", "bilivideo.com", "bilivideo.cn", "bilivideo.net", "szbdyd.com",
           "upos-hz-mirrorakam.akamaized.net", "upos-hz-mirrorakam.akamaized.com")


class BlockedURL(ValueError):
    pass


def checked_url(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = {"http": 80, "https": 443}[parts.scheme]
        if (parts.port not in (port, None) or parts.username is not None
                or not re.fullmatch(r"[a-z0-9.-]+", host) or "\\" in url
                or any(ord(c) < 33 or ord(c) == 127 for c in url)
                or not any(host == d or host.endswith("." + d) for d in DOMAINS)):
            raise ValueError
    except (KeyError, ValueError):
        raise BlockedURL("只允许 B 站媒体域名") from None
    return host, port


def public_address(host, port):
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for *_, address in records:
        ip = ipaddress.ip_address(address[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            raise BlockedURL("媒体地址不是公网地址")
    if not records:
        raise BlockedURL("媒体地址解析失败")
    return records[0][4][0]


def _send(request, host, port, address, timeout):
    # Pin the checked numeric address. Preserve virtual hosting, TLS SNI and certificate checks.
    if port == 443:
        pool = urllib3.HTTPSConnectionPool(address, port, server_hostname=host,
                                           assert_hostname=host, cert_reqs="CERT_REQUIRED")
    else:
        pool = urllib3.HTTPConnectionPool(address, port)
    headers = dict(request.headers, Host=host, Connection="close", **{"Accept-Encoding": "identity"})
    try:
        raw = pool.urlopen("GET", request.path_url, headers=headers, redirect=False, retries=False,
                           preload_content=False, timeout=timeout)
    except urllib3.exceptions.HTTPError as exc:
        pool.close()
        raise requests.ConnectionError("B 站连接失败") from exc
    return requests.adapters.HTTPAdapter().build_response(request, raw)


def get(url, *, headers=None, timeout=15, stream=False, follow=True):
    for _ in range(6):
        host, port = checked_url(url)
        request = requests.Request("GET", url, headers=headers).prepare()
        response = _send(request, host, port, public_address(host, port), timeout)
        if not follow or not response.is_redirect:
            if not stream:
                with response:
                    response.content
            return response
        with response:
            url = urljoin(url, response.headers["Location"])
        headers = {k: v for k, v in (headers or {}).items() if k.lower() in {"user-agent", "referer", "range"}}
    raise BlockedURL("媒体地址重定向过多")


def expand_short_url(uri):
    if urlsplit(uri).hostname not in {"b23.tv", "bili2233.cn"}:
        return uri
    try:
        with get(uri, stream=True, timeout=4) as response:
            return response.url
    except OSError:
        return uri
