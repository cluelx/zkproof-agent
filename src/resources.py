"""Small public research acquisitions. Cached bytes never enter executable workspaces."""

import hashlib
from html.parser import HTMLParser
import json
import zipfile
from pathlib import Path
import re
import tempfile
import threading
import time
from urllib.parse import urlencode, urljoin, urlsplit
import xml.etree.ElementTree as ET

import requests

from .config import ARTIFACTS
from . import store

HOSTS = set(
    """api.openalex.org export.arxiv.org arxiv.org eprint.iacr.org api.github.com
github.com codeload.github.com raw.githubusercontent.com huggingface.co zenodo.org
www.usenix.org proceedings.neurips.cc proceedings.mlr.press openreview.net
ddkang.github.io docs.python.org en.wikipedia.org zh.wikipedia.org www.codebuddy.ai""".split()
)
MB = 1024**2
LARGE = "resource_download"
LOCK = threading.Lock()


def validate(url):
    u = urlsplit(url)
    if (
        len(url) > 2048
        or u.scheme != "https"
        or u.netloc not in HOSTS
        or "\\" in url
        or any(ord(c) < 33 for c in url)
        or re.search(r"token=|signature=|api_key=", url, re.I)
    ):
        raise PermissionError("仅允许白名单公开 HTTPS 资源，不接收凭证或签名 URL")
    return url


class Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignore = 0
        self.parts = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer", "noscript"):
            self.ignore += 1
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if ".pdf" in href.lower():
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "noscript"):
            self.ignore = max(0, self.ignore - 1)

    def handle_data(self, data):
        if not self.ignore and data.strip():
            self.parts.append(" ".join(data.split()))


class Resources:
    def __init__(self, root, rec):
        self.folder = ARTIFACTS / "resources" / root.name
        self.folder.mkdir(parents=True, exist_ok=True)
        self.rec = rec
        self.remaining = 12 * MB

    def acquire(self, url, license_info="unknown", approval_id=None, refresh=False):
        validate(url)
        with LOCK:
            key = hashlib.sha256(url.encode()).hexdigest()
            index = self.folder / (key + ".json")
            if index.exists() and not refresh:
                meta = json.loads(index.read_text("utf8"))
                raw = self.folder / meta["sha256"]
                if (
                    raw.exists()
                    and hashlib.sha256(raw.read_bytes()).hexdigest() == meta["sha256"]
                ):
                    return raw, dict(meta, cached=True)
            params = dict(url=url, workspace=self.folder.name, max_bytes=32 * MB)
            limit = min(6 * MB, self.remaining)
            if approval_id:
                store.consume_approval(approval_id, LARGE, params)
                limit = params["max_bytes"]
            try:
                if limit <= 0:
                    raise OverflowError
                for attempt in range(2):
                    if not approval_id:
                        limit = min(limit, self.remaining)
                        if limit <= 0:
                            raise OverflowError
                    try:
                        return self.download(
                            url, index, limit, license_info, bool(approval_id)
                        )
                    except (
                        requests.Timeout,
                        requests.ConnectionError,
                        requests.exceptions.ChunkedEncodingError,
                    ):
                        if attempt:
                            raise
                        time.sleep(1)
            except OverflowError:
                if approval_id:
                    raise ValueError("超过 32 MiB 硬上限")
                item = store.create_approval(LARGE, params, self.rec.task_id)
                self.rec.log("approval_requested", payload=item)
                return None, item

    def download(self, url, index, limit, license_info, approved):
        current = url
        start = time.monotonic()
        with requests.Session() as session:
            session.auth = lambda r: r  # do not use netrc credentials
            session.headers["Accept-Encoding"] = "identity"
            for _ in range(5):
                with session.get(
                    validate(current),
                    stream=True,
                    timeout=(6, 12),
                    allow_redirects=False,
                ) as r:
                    if r.is_redirect:
                        current = urljoin(current, r.headers["Location"])
                        continue
                    if r.status_code in (502, 503, 504):
                        raise requests.ConnectionError(f"HTTP {r.status_code}")
                    r.raise_for_status()
                    if r.status_code != 200:
                        raise ValueError(f"HTTP {r.status_code}")
                    size = int(r.headers.get("Content-Length", 0))
                    if size > limit:
                        raise OverflowError
                    if r.headers.get("Content-Encoding", "identity") != "identity":
                        raise ValueError("unsupported transfer encoding")
                    digest = hashlib.sha256()
                    n = 0
                    with tempfile.NamedTemporaryFile(
                        dir=self.folder, delete=False
                    ) as f:
                        tmp = Path(f.name)
                    try:
                        with tmp.open("wb") as out:
                            for chunk in r.iter_content(65536):
                                n += len(chunk)
                                if not approved:
                                    self.remaining -= len(chunk)
                                if n > limit:
                                    raise OverflowError
                                if time.monotonic() - start > 40:
                                    raise TimeoutError("download deadline")
                                out.write(chunk)
                                digest.update(chunk)
                                if n == len(chunk) or n // (512 * 1024) != (
                                    n - len(chunk)
                                ) // (512 * 1024):
                                    self.rec.log(
                                        "download_progress",
                                        transient=True,
                                        payload=dict(bytes=n, total=size),
                                    )
                        if not n or (size and n != size):
                            raise ValueError("incomplete response")
                        sha = digest.hexdigest()
                        raw = self.folder / sha
                        tmp.replace(raw)
                        meta = dict(
                            url=url,
                            final_url=current,
                            bytes=n,
                            sha256=sha,
                            timestamp=time.time(),
                            mime=r.headers.get("Content-Type", ""),
                            license_note=license_info[:250],
                            access="public HTTPS, rights unverified",
                            etag=r.headers.get("ETag"),
                        )
                        with (self.folder / "sources.jsonl").open(
                            "a", encoding="utf8"
                        ) as log:
                            log.write(json.dumps(meta) + "\n")
                        index.write_text(json.dumps(meta), "utf8")
                        self.rec.log(
                            "download_progress",
                            transient=True,
                            payload=dict(bytes=n, total=n),
                        )
                        return raw, dict(meta, cached=False)
                    finally:
                        tmp.unlink(missing_ok=True)
            raise ValueError("redirect limit")

    def fetch(
        self,
        url,
        page=1,
        offset=0,
        license_info="unknown",
        approval_id=None,
        refresh=False,
        member=None,
        find=None,
    ):
        raw, meta = self.acquire(url, license_info, approval_id, refresh)
        if not raw:
            return meta
        if page < 1 or offset < 0:
            raise ValueError("invalid page/offset")
        with raw.open("rb") as f:
            head = f.read(200)
        meta.update(offset=offset, archive=raw.name)
        if head.startswith(b"PK\x03\x04"):
            # Never extract repository paths or run archive contents.
            with zipfile.ZipFile(raw) as archive:
                if member is None:
                    return dict(
                        meta,
                        files=archive.namelist()[offset : offset + 40],
                        count=len(archive.infolist()),
                    )
                info = archive.getinfo(member)
                if info.file_size > MB or info.is_dir():
                    raise ValueError("only small text members")
                meta.update(member=member)
                with archive.open(info) as stream:
                    text = stream.read(MB).decode("utf8")
        elif head.startswith(b"%PDF"):
            from pypdf import PdfReader

            reader = PdfReader(raw)
            meta.update(page=page, pages=len(reader.pages))
            if find:
                matches=[]
                for n in range(page-1,min(page-1+25,len(reader.pages))):
                    text=reader.pages[n].extract_text()
                    pos=text.lower().find(find.lower())
                    if pos>=0:
                        matches.append(dict(page=n+1,offset=pos,excerpt=text[max(0,pos-120):pos+220]))
                    if len(matches)>=8:break
                return dict(meta,matches=matches,through=n+1 if page<=len(reader.pages) else None)
            text = reader.pages[page - 1].extract_text()
        elif urlsplit(url).path.endswith(".pdf"):
            raise ValueError("response is not a PDF")
        elif "html" in meta["mime"]:
            body = Body()
            body.feed(raw.read_bytes()[:2000000].decode("utf8", "replace"))
            text = "\n".join(body.parts)
            meta["pdf_links"] = [urljoin(meta["final_url"], x) for x in body.links[:4]]
        elif (
            "text/" in meta["mime"]
            or "json" in meta["mime"]
            or urlsplit(url).path.endswith(
                (".csv", ".md", ".py", ".rs", ".cpp", ".txt")
            )
        ):
            text = raw.read_bytes().decode("utf8", "replace")
        else:
            return dict(meta, status="binary archived, review before use")
        if find:
            pos=text.lower().find(find.lower(),offset)
            if pos<0:return dict(meta,matches=[],characters=len(text))
            offset=max(0,pos-180)
        return dict(meta, text=text[offset : offset + 4200], characters=len(text),first_line=text.count("\n",0,offset)+1)

    def search(self, source, query, limit=3, refresh=False):
        if not 1 <= limit <= 5 or not 0 < len(query) <= 200:
            raise ValueError("limit 1..5, query 1..200")
        q = query.strip()
        endpoints = {
            "openalex": (
                "https://api.openalex.org/works",
                dict(search=q, per_page=limit),
            ),
            "arxiv": (
                "https://export.arxiv.org/api/query",
                dict(search_query=" AND ".join("all:" + word for word in q.split()), max_results=limit),
            ),
            "iacr": ("https://eprint.iacr.org/search", dict(q=q)),
            "github": (
                "https://api.github.com/search/repositories",
                dict(q=q, per_page=limit),
            ),
            "hf": ("https://huggingface.co/api/datasets", dict(search=q, limit=limit)),
            "zenodo": ("https://zenodo.org/api/records", dict(q=q, size=limit)),
        }
        if source in ("work", "citing"):
            if not re.fullmatch("W[0-9]+", q):
                raise ValueError("OpenAlex W ID required")
            url = "https://api.openalex.org/works"
            url += (
                "/" + q
                if source == "work"
                else "?" + urlencode(dict(filter="cites:" + q, per_page=limit))
            )
        else:
            base, args = endpoints[source]
            url = base + "?" + urlencode(args)
        raw, meta = self.acquire(url, refresh=refresh)
        if not raw:
            return meta
        rows = []
        if source == "iacr":
            for pid, title in re.findall(
                r'class="paperlink" href="/(\d{4}/\d+)".*?<strong>(.*?)</strong>',
                raw.read_text("utf8"),
                re.S,
            ):
                link = "https://eprint.iacr.org/" + pid
                rows.append(dict(title=title[:350], url=link, pdf=link + ".pdf"))
            rows.sort(key=lambda row: q.lower() not in row["title"].lower())
        elif source == "arxiv":
            for x in ET.parse(raw).findall("{*}entry"):
                link = x.findtext("{*}id").replace("http:", "https:")
                rows.append(
                    dict(
                        title=x.findtext("{*}title"),
                        url=link,
                        pdf=link.replace("/abs/", "/pdf/"),
                        authors=[a.text for a in x.findall("{*}author/{*}name")][:8],
                        date=x.findtext("{*}published"),
                        summary=x.findtext("{*}summary")[:400],
                    )
                )
        else:
            data = json.loads(raw.read_bytes())
            if source in ("work", "openalex", "citing"):
                for x in [data] if source == "work" else data["results"]:
                    rows.append(
                        dict(
                            title=x["title"],
                            url=x["id"],
                            doi=x.get("doi"),
                            year=x["publication_year"],
                            authors=[
                                a["author"]["display_name"]
                                for a in x["authorships"][:8]
                            ],
                            oa=x["open_access"].get("oa_url"),
                            license=(x.get("best_oa_location") or {}).get("license"),
                            cited_by=x["cited_by_count"],
                            references=x.get("referenced_works", [])[:8],
                        )
                    )
            elif source == "github":
                for x in data["items"]:
                    rows.append(
                        dict(
                            repo=x["full_name"],
                            url=x["html_url"],
                            license=(x.get("license") or {}).get("spdx_id"),
                            zip=f"https://codeload.github.com/{x['full_name']}/zip/refs/heads/{x['default_branch']}",
                        )
                    )
            elif source == "hf":
                for x in data:
                    rows.append(
                        dict(
                            dataset=x["id"],
                            url="https://huggingface.co/datasets/" + x["id"],
                            files="https://huggingface.co/api/datasets/"
                            + x["id"]
                            + "/tree/main",
                            license=[
                                t for t in x.get("tags", []) if t.startswith("license:")
                            ],
                        )
                    )
            else:
                for x in data["hits"]["hits"]:
                    m = x["metadata"]
                    rows.append(
                        dict(
                            title=m["title"],
                            url=x["links"]["self"],
                            license=m.get("license"),
                            files=[f["links"]["self"] for f in x.get("files", [])[:4]],
                        )
                    )
        return dict(source=meta, items=rows[:limit])
