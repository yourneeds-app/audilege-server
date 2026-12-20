"""Look up public book metadata from the catalogues selected by the administrator."""
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
import json
import os
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

SOURCES = {"audible-de":"Audible.de", "audible-com":"Audible.com", "amazon-de":"Amazon.de",
           "amazon-com":"Amazon.com", "google":"Google Books", "openlibrary":"Open Library"}

def cover_role(hit):
    source = hit.get("source", "")
    if source.startswith("audible-"):
        return "audio"
    if source in ("google", "openlibrary"):
        return "book"
    if source.startswith("amazon-"):
        return hit.get("coverRole") or ("book" if hit.get("isbn") else None)

def plain(value, limit=2000):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", str(value or ""))).split())[:limit]


class AmazonBooks(HTMLParser):
    """Read the title, artwork and credited authors of individual search results."""

    def __init__(self, source):
        super().__init__()
        self.source = source
        self.results = []
        self.depth = 0
        self.author_link = False
        self.seen_result = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if not self.depth:
            if tag != "div" or attrs.get("data-component-type") != "s-search-result":
                return
            self.seen_result = True
            self.item = {"source":self.source}
            self.authors = []
            self.author_link = False
            asin = attrs.get("data-asin") or ""
            if re.fullmatch(r"[A-Z0-9]{10}", asin):
                self.item["asin"] = asin
            if re.fullmatch(r"\d{9}[\dX]", asin):
                self.item["isbn"] = asin
                self.item["coverRole"] = "book"
        if tag == "div":
            self.depth += 1
        elif tag == "h2" and attrs.get("aria-label"):
            self.item["title"] = plain(attrs["aria-label"])
        elif tag == "img" and "s-image" in (attrs.get("class") or "").split():
            self.item.setdefault("title", plain(attrs.get("alt")))
            urls = [part.strip().split()[0] for part in (attrs.get("srcset") or "").split(",") if part.strip()]
            for url in reversed([attrs.get("src") or ""] + urls):
                if url.startswith("https://m.media-amazon.com/images/I/"):
                    self.item["image"] = url
                    break
        elif tag == "a":
            href = attrs.get("href") or ""
            self.author_link = "/e/" in href or "sr_ntt_srch_lnk" in href
            asin = self.item.get("asin")
            self.product_link = bool(asin and re.search(r"/(?:dp|product)/" + asin + r"(?=[/?#]|$)", href))

    def handle_data(self, data):
        if self.depth and self.author_link and data.strip():
            self.authors.append(plain(data))
        if self.depth and getattr(self, "product_link", False):
            form = plain(data).casefold()
            if form in ("audible audiobook", "audible hörbuch", "hörbuch-download", "audio cd", "audio-cd"):
                self.item["coverRole"] = "audio"
            elif form in ("kindle", "kindle edition", "kindle-ausgabe", "paperback", "hardcover", "taschenbuch", "gebundene ausgabe"):
                self.item["coverRole"] = "book"

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "a":
            self.author_link = False
            self.product_link = False
        elif tag == "div":
            self.depth -= 1
            if not self.depth and self.item.get("title") and self.item.get("image") and len(self.results) < 6:
                self.item["author"] = ", ".join(dict.fromkeys(self.authors))
                self.results.append(self.item)


def amazon_books(source, term):
    domain = "www.amazon.de" if source == "amazon-de" else "www.amazon.com"
    url = "https://" + domain + "/s?" + urlencode({"k":term, "i":"stripbooks"})
    req = Request(url, headers={"User-Agent":"Audilege-Server (book catalogue lookup)", "Accept":"text/html"})
    parser = AmazonBooks(source)
    with urlopen(req, timeout=9) as response:
        html = response.read(4_000_000).decode(response.headers.get_content_charset() or "utf-8", "replace")
    parser.feed(html)
    if not parser.seen_result and not any(marker in html for marker in ('s-no-outline', 's-no-results', 's-result-list')):
        raise ValueError("Amazon-Suchergebnisse derzeit nicht verfügbar.")
    return parser.results


def query_catalog(source, term):
    if source in ("amazon-de", "amazon-com"):
        return amazon_books(source, term)
    if source.startswith("audible-"):
        domain = "api.audible." + ("de" if source == "audible-de" else "com")
        base = "https://" + domain + "/1.0/catalog/products"
        params = {"keywords":term, "num_results":6,"image_sizes":"500", "response_groups":"contributors,product_desc,series,category_ladders,product_extended_attrs,product_attrs,media"}
    elif source == "google":
        base,params = "https://www.googleapis.com/books/v1/volumes", {"q":term,"maxResults":6}
        if key:=os.environ.get("AUDILEGE_GOOGLE_BOOKS_KEY"):
            params["key"]=key
    else:
        base,params = "https://openlibrary.org/search.json", {"q":term,"limit":6,"fields":"title,author_name,first_publish_year,subject,isbn,cover_i"}
    request = Request(base+"?"+urlencode(params), headers={"User-Agent":"Audilege-Server/0.2 (book catalogue lookup)","Accept":"application/json"})
    with urlopen(request, timeout=9) as response:
        data = json.loads(response.read(3_000_001))
    results = []
    if source.startswith("audible-"):
        for item in data.get("products",[]):
            names = lambda key: ", ".join(p["name"] for p in item.get(key,[]) if p.get("name"))
            tags = [p.get("name") for group in item.get("category_ladders",[]) for p in group.get("ladder",[]) if p.get("name")]
            series = next((s for s in (item.get("series") or []) if s.get("title")), {})
            results.append(dict(title=item.get("title"),author=names("authors"),narrator=names("narrators"),image=(item.get("product_images") or {}).get("500"),
                                language=item.get("language"),abridgment=item.get("format_type"),runtimeMinutes=item.get("runtime_length_min"),
                                originalTitle=item.get("original_title"),
                                asin=item.get("asin"), isbn=item.get("isbn"), coverRole="audio",
                                series=series.get("title"),volume=series.get("sequence"),year=(item.get("release_date") or "")[:4],
                                publisher=item.get("publisher_name"),description=item.get("publisher_summary"),tags=", ".join(dict.fromkeys(tags))))
    elif source == "google":
        for entry in data.get("items",[]):
            item = entry["volumeInfo"]
            results.append(dict(title=item.get("title"), author=", ".join(item.get("authors",[])),publisher=item.get("publisher"),coverRole="book",image=(item.get("imageLinks") or {}).get("thumbnail","").replace("http://","https://",1),
                                year=(item.get("publishedDate") or "")[:4],description=item.get("description"),language=item.get("language"),
                                isbn=next((p["identifier"] for p in item.get("industryIdentifiers",[]) if p.get("type")=="ISBN_13"),""),
                                tags=", ".join(item.get("categories",[]))))
    else:
        for item in data.get("docs",[]):
            results.append(dict(title=item.get("title"),author=", ".join(item.get("author_name",[])),year=item.get("first_publish_year"),image=("https://covers.openlibrary.org/b/id/%d-L.jpg?default=false"%item["cover_i"]) if item.get("cover_i") else None,
                                recordType="work", coverRole="book",tags=", ".join(item.get("subject",[])[:6])))
    return [{k:plain(v) for k,v in row.items() if v} | {"source":source} for row in results if row.get("title")]


def search(term, sources):
    term = term.strip() if isinstance(term,str) else ""
    if not 2 <= len(term) <= 200:
        raise ValueError("Bitte 2 bis 200 Zeichen für die Suche angeben.")
    if not isinstance(sources,list) or not sources or any(not isinstance(s,str) or s not in SOURCES for s in sources):
        raise ValueError("Bitte mindestens einen verfügbaren Anbieter auswählen.")
    matches,failed = [],[]
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
        jobs = {s:pool.submit(query_catalog,s,term) for s in dict.fromkeys(sources)}
        for source,job in jobs.items():
            try:
                matches.extend(job.result())
            except (OSError,HTTPException,ValueError,KeyError,TypeError,AttributeError):
                failed.append(SOURCES[source])
    return {"matches":matches, "unavailable":failed}


def cover_url(url):
    parts=urlsplit(url)
    hosts={"m.media-amazon.com","images-na.ssl-images-amazon.com","images-eu.ssl-images-amazon.com","covers.openlibrary.org","books.google.com","books.google.de","books.googleusercontent.com","archive.org"}
    if (parts.scheme!="https" or parts.username or parts.password or parts.port not in (None,443)
        or not (parts.hostname in hosts or (parts.hostname or "").endswith(".us.archive.org"))):
        raise ValueError("Diese Coveradresse gehört zu keinem unterstützten Katalog.")
    return url


class CoverRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return super().redirect_request(req,fp,code,msg,headers,cover_url(newurl))


def fetch_cover(url):
    with build_opener(CoverRedirect()).open(cover_url(url),timeout=15) as response:
        return response.read(5*1024**2+1)


def image_type(data):
    if len(data)>5*1024**2:raise ValueError("Cover dürfen höchstens 5 MB groß sein.")
    if data.startswith(b"\xff\xd8\xff"):return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):return "image/png"
    if data.startswith(b"RIFF") and data[8:12]==b"WEBP":return "image/webp"
    raise ValueError("Bitte ein JPEG-, PNG- oder WebP-Cover auswählen.")
