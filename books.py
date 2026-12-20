"""Index EPUB spine, cover and SMIL cues and serve individual resources without unzipping to client paths."""
import hashlib
from html.entities import html5
import linked_media
import json
import math
import mimetypes
import posixpath
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from media_tools import audio_metadata, audiobook_title, command, probe
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.sax.saxutils import escape


def ref(parent, link):
    parts = urlsplit(link)
    path = posixpath.normpath(posixpath.join(posixpath.dirname(parent), unquote(parts.path))) if parts.path else parent
    if parts.scheme or parts.netloc or path.startswith(("/", "../")) or "\\" in path:
        raise ValueError("Ungültiger Verweis im EPUB.")
    return path, unquote(parts.fragment)


def seconds(value):
    value = value.removeprefix("npt=").strip()
    if value.endswith("ms"):
        return float(value[:-2]) / 1000
    parts = value.rstrip("s").split(":")
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(parts)))


def resource(folder, name):
    return folder / hashlib.sha256(name.encode()).hexdigest()


_LEGACY_XHTML = (rb"""<!DOCTYPE\s+html\s+PUBLIC\s+["']-//W3C//DTD XHTML 1\.[01]"""
                 rb"""(?: (?:Strict|Transitional|Frameset))?//EN["']\s+["']"""
                 rb"""https?://www\.w3\.org/TR/xhtml(?:1|11)/DTD/xhtml(?:11|1-(?:strict|transitional|frameset))\.dtd["']\s*>""")
_XML_TOKENS = (rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|(?P<doctype>"+_LEGACY_XHTML+
               rb")|&(?P<entity>[A-Za-z][A-Za-z0-9]+);")
_XML_BUILTINS = {"amp","lt","gt","apos","quot"}


def normalize_epub_xml(data):
    # Work in the original encoding and leave literal content alone.
    if not any(token in data for token in (b"&",b"<!DOCTYPE",b"\x00")):
        return data
    encoding=None
    if data.startswith((b"\xfe\xff",b"\x00<")):encoding="utf-16-be"
    elif data.startswith((b"\xff\xfe",b"<\x00")):encoding="utf-16-le"
    source=data.decode(encoding) if encoding else data
    def substitute(match):
        entity=match["entity"]
        if entity:
            name=entity if encoding else entity.decode("ascii")
            value=html5.get(name+";") if name not in _XML_BUILTINS else None
            if value:
                replacement="".join(f"&#{ord(char)};" for char in value)
                return replacement if encoding else replacement.encode("ascii")
        if match["doctype"]:return "" if encoding else b""
        return match[0]
    normalized=re.sub(_XML_TOKENS.decode() if encoding else _XML_TOKENS,substitute,source,flags=re.S)
    return normalized.encode(encoding) if encoding else normalized


def xml(folder, name):
    with linked_media.member(folder,name,resource(folder,name)) as (stream,size):
        if size > 24 * 1024**2:
            raise ValueError("Ein Textabschnitt überschreitet 24 MB.")
        original=stream.read()
    normalized=normalize_epub_xml(original)
    root=ET.fromstring(normalized)
    if original!=normalized:
        target=linked_media.repaired_member(folder,name)
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(normalized)
    return root


def local(node):
    return node.tag.split("}")[-1]


def words(node):
    return " ".join("".join(node.itertext()).split())


def marked_text(body, path):
    # Preserve punctuation and whitespace outside word spans as part of the enclosing sentence.
    tokens, word_ids = [], set()
    def visit(node, anchor="", sentence=""):
        key = node.get("id")
        types = node.get("{http://www.idpf.org/2007/ops}type", "").split()
        if key:
            anchor = path + "#" + key
            if "storyteller:sentence-span" in types:
                sentence = anchor
            if "storyteller:word-span" in types:
                word_ids.add(anchor)
        if node.text:
            tokens.append([node.text, anchor, sentence])
        for child in node:
            visit(child, anchor, sentence)
            if child.tail:
                tokens.append([child.tail, anchor, sentence])
        if local(node) in ("p","h1","h2","h3","li","br","div"):
            tokens.append(["\n","", ""])
    visit(body)
    return tokens, word_ids


def epub_fields(meta):
    def values(tag):
        return ", ".join(n.text.strip() for n in meta.findall("{*}"+tag) if n.text and n.text.strip())
    annotations = meta.findall("{*}meta")
    def annotation(nodes, attribute, key):
        return next(((n.get("content") or n.text).strip() for n in nodes
                     if n.get(attribute)==key and (n.get("content") or n.text or "").strip()), "")
    series = annotation(annotations, "name", "calibre:series")
    volume = annotation(annotations, "name", "calibre:series_index") if series else ""
    if not volume:
        collections = []
        for node in annotations:
            if node.get("property")!="belongs-to-collection" or not (node.text or "").strip():
                continue
            ref = "#" + node.get("id", "")
            details = [n for n in annotations if node.get("id") and n.get("refines")==ref]
            kind = annotation(details, "property", "collection-type")
            if kind in ("", "series") and (not series or series.casefold()==node.text.strip().casefold()):
                collections.append((kind, node.text.strip(), annotation(details, "property", "group-position")))
        explicit = [item for item in collections if item[0]=="series"]
        choices = explicit or collections
        if len(choices)==1:
            _, series, volume = choices[0]
    isbn=next((n.text for n in meta.findall("{*}identifier") if n.text and
               ("isbn" in n.text.lower() or re.fullmatch(r"(?:97[89])?[\d-]{9,16}[\dXx]",n.text.strip()))),"")
    fields=dict(series=series,volume=volume,tags=values("subject"),publisher=values("publisher"),year=values("date")[:4],
                description=values("description"),isbn=isbn.removeprefix("urn:isbn:"))
    return {k:v[:2000] for k,v in fields.items() if v}


def cover_xml(archive, path):
    if archive.getinfo(path).file_size > 4 * 1024**2:
        raise ValueError("Das EPUB-Coverdokument ist zu groß.")
    return ET.fromstring(normalize_epub_xml(archive.read(path)))


def epub_cover(archive, opf, package):
    entries={entry.filename:entry for entry in archive.infolist() if not entry.is_dir()}
    if len(entries)>45000:return None
    mime={}
    declared, guides, wrappers = [], [], []
    cover_ids={n.get("content") for n in package.findall("./{*}metadata/{*}meta")
               if n.get("name","").casefold()=="cover" and n.get("content")}
    def target(parent,link):
        try:return ref(parent,link)[0] if link else None
        except ValueError:return None
    def cover_name(path):
        return re.sub(r"[\s_-]+","",Path(path).stem.casefold())
    front_names={"cover","coverimage","frontcover","buchcover"}
    page_names=front_names | {"titlepage","coverpage","titelseite"}
    for item in package.findall("./{*}manifest/{*}item"):
        path=target(opf,item.get("href"))
        if path not in entries:continue
        mime[path]=item.get("media-type","").lower()
        if "cover-image" in item.get("properties","").split() or item.get("id") in cover_ids:
            declared.append(path)
        if cover_name(path) in page_names or cover_name(item.get("id","")) in page_names:
            wrappers.append(path)
    for guide in package.findall("./{*}guide/{*}reference"):
        if guide.get("type","").lower() in ("cover","title-page"):
            path=target(opf,guide.get("href"))
            if path in entries:guides.append(path)
    def raster(path):
        return (path in entries and entries[path].file_size<=24*1024**2 and
                (mime.get(path) in ("image/png","image/jpeg","image/webp") or
                 Path(path).suffix.lower() in (".png",".jpg",".jpeg",".webp")))
    def resolve(path,depth=0):
        if raster(path):
            with archive.open(path) as image:magic=image.read(12)
            if (magic.startswith((b"\xff\xd8",b"\x89PNG\r\n\x1a\n")) or
                (magic.startswith(b"RIFF") and magic[8:12]==b"WEBP")):
                return {path}
            return set()
        if depth>=2 or (mime.get(path) not in ("image/svg+xml","application/xhtml+xml","text/html") and
                        Path(path).suffix.lower() not in (".svg",".xhtml",".html",".htm")):return set()
        try:page=cover_xml(archive,path)
        except (ValueError,ET.ParseError,LookupError):return set()
        images=set()
        for node in page.iter():
            if local(node) not in ("img","image","object"):continue
            href=node.get("src") or node.get("href") or node.get("{http://www.w3.org/1999/xlink}href") or node.get("data")
            child=target(path,href)
            if child in entries and child!=path:images.add(child)
        return resolve(images.pop(),depth+1) if len(images)==1 else set()
    named=[path for path in entries if cover_name(path) in front_names and raster(path)]
    for group in (declared,guides,wrappers,named):
        candidates=set(group)
        if len(candidates)>8:return None
        matches=set().union(*(resolve(path) for path in candidates))
        if matches:return matches.pop() if len(matches)==1 else None
    # Some converted books put an unlabelled cover before the title on the first page.
    spine=next((node for node in package.findall("./{*}spine/{*}itemref")
                if node.get("linear","yes")!="no"),None)
    if spine is None:return None
    item=next((node for node in package.findall("./{*}manifest/{*}item")
               if node.get("id")==spine.get("idref")),None)
    page=target(opf,item.get("href")) if item is not None else None
    if page not in entries:return None
    try:body=cover_xml(archive,page).find(".//{*}body")
    except (ValueError,ET.ParseError,LookupError):return None
    if body is None:return None
    block=next((node for node in body if "".join(node.itertext()).strip()
                or any(local(n) in ("img","image") for n in node.iter())),None)
    if block is None or (body.text or "").strip() or "".join(block.itertext()).strip():return None
    images=[n for n in block.iter() if local(n) in ("img","image")]
    if len(images)!=1:return None
    img=images[0]
    path=target(page,img.get("src") or img.get("href") or img.get("{http://www.w3.org/1999/xlink}href"))
    if not raster(path) or not resolve(path):return None
    # Ignore publisher logos, ornaments and landscape illustrations.
    from media_tools import front_image_size
    with archive.open(path) as stream:
        width,height=front_image_size(stream)
    return path if width>=240 and 1.15*width<=height<=2.25*width else None


def keep_epub_cover(archive, folder, cover):
    path=resource(folder,cover)
    if path.is_file() and path.stat().st_size==archive.getinfo(cover).file_size:return
    with NamedTemporaryFile(dir=folder,prefix=".cover-",delete=False) as stage:
        temp=Path(stage.name)
    try:
        with archive.open(cover) as src,temp.open("wb") as dest:
            shutil.copyfileobj(src,dest,256*1024)
        temp.replace(path)
    finally:temp.unlink(missing_ok=True)


def recover_epub_cover(folder):
    with zipfile.ZipFile(linked_media.original_epub(folder)) as archive:
        root=cover_xml(archive,"META-INF/container.xml").find(".//{*}rootfile")
        if root is None:return None
        opf=root.attrib["full-path"]
        cover=epub_cover(archive,opf,cover_xml(archive,opf))
        if cover:keep_epub_cover(archive,folder,cover)
        return cover


def index_epub(epub, folder, *, linked=False):
    folder.mkdir(exist_ok=True, parents=True)
    files = {}
    with zipfile.ZipFile(epub) as z:
        entries = [e for e in z.infolist() if not e.is_dir()]
        if len(entries) > 45000 or sum(e.file_size for e in entries) > 12 * 1024**3:
            raise ValueError("Dieses EPUB ist zu groß.")
        for e in entries:
            name = e.filename
            if posixpath.normpath(name) != name or name.startswith(("/", "../")) or "\\" in name or name in files:
                raise ValueError("Ungültiger Dateiname im EPUB.")
            files[name] = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if linked:
                continue
            with z.open(e) as src, resource(folder, name).open("wb") as dest:
                shutil.copyfileobj(src, dest, 256 * 1024)
    container = xml(folder, "META-INF/container.xml")
    root = container.find(".//{*}rootfile")
    if root is None:
        raise ValueError("Das EPUB enthält kein Inhaltsverzeichnis.")
    opf = root.attrib["full-path"]
    package = xml(folder, opf)
    meta = package.find("{*}metadata")
    title = meta.findtext("{*}title") or epub.stem
    author = ", ".join(n.text for n in meta.findall("{*}creator") if n.text)
    language = meta.findtext("{*}language") or "de"
    manifest = {}
    for item in package.findall(".//{*}manifest/{*}item"):
        key = item.get("id")
        path, _ = ref(opf, item.attrib["href"])
        if path not in files:
            continue
        mime = item.get("media-type", "")
        if re.fullmatch(r"[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+",mime):
            files[path] = mime
        manifest[key] = (path, item.get("media-overlay"))
    with zipfile.ZipFile(epub) as archive:
        cover=epub_cover(archive,opf,package)
        if linked and cover:keep_epub_cover(archive,folder,cover)
    sections = []
    for item in package.findall(".//{*}spine/{*}itemref"):
        path, overlay = manifest[item.attrib["idref"]]
        page = xml(folder, path)
        body = page.find(".//{*}body")
        if body is None:
            continue
        anchors = {node.get("id"): node for node in body.iter() if node.get("id")}
        heading = next((words(n) for n in body.iter() if local(n) in ("h1","h2","h3") and words(n)), None)
        lines = [words(n) for n in body.iter() if local(n) in ("p","h1","h2","h3","li") and words(n)]
        cues = []
        if overlay:
            smil, _ = manifest[overlay]
            for par in xml(folder, smil).findall(".//{*}par"):
                txt, audio = par.find("{*}text"), par.find("{*}audio")
                if txt is None or audio is None:
                    continue
                target, anchor = ref(smil, txt.attrib["src"])
                sound, _ = ref(smil, audio.attrib["src"])
                begin, end = seconds(audio.get("clipBegin","0")), seconds(audio.attrib["clipEnd"])
                if target != path and target in files:
                    continue  # Some EPUBs share one overlay across several spine documents.
                if target != path or sound not in files or not files[sound].startswith("audio/"):
                    raise ValueError(f"Text oder Tonspur im Zeitplan {smil} nicht gefunden.")
                if anchor and anchor not in anchors:
                    raise ValueError("Zeitmarke ohne zugehörige Textstelle.")
                if not math.isfinite(begin+end) or not 0 <= begin <= end:
                    raise ValueError(f"Ungültiges Zeitintervall im Zeitplan {smil}.")
                if begin==end:
                    # CTC can assign a word two identical timestamps. Its text remains in the spine.
                    continue
                cues.append({"path":sound, "begin":begin, "end":end, "anchor":path+"#"+anchor})
        tokens, word_ids = marked_text(body,path)
        sections.append({"path":path, "name":heading or f"Abschnitt {len(sections)+1}", "lines":lines or [words(body)],
                         "tokens":tokens, "wordTiming":bool(cues) and all(c["anchor"] in word_ids for c in cues), "cues":cues})
    if not sections:
        raise ValueError("Das EPUB enthält keine lesbaren Abschnitte.")
    spine_step = (list(package).index(package.find("{*}spine")) + 1) * 2
    result = dict(title=title, author=author, metadata=epub_fields(meta), language=language, cover=cover, sections=sections, files=files, spineStep=spine_step)
    (folder/"resources.json").write_text(json.dumps(files),encoding="utf8")
    (folder/"index.json").write_text(json.dumps(result,ensure_ascii=False),encoding="utf8")
    return result


def track_picture(track,metadata):
    image=metadata.get("picture") or b""
    if not image and any(s.get("disposition",{}).get("attached_pic") for s in metadata["streams"]):
        result=subprocess.run(command(track,"--cover"),capture_output=True,timeout=60)
        if result.returncode==0:image=result.stdout
    if len(image)<=24*1024**2:
        if image.startswith(b"\xff\xd8"):return "cover.jpg","image/jpeg",image
        if image.startswith(b"\x89PNG"):return "cover.png","image/png",image
        if image.startswith(b"RIFF") and image[8:12]==b"WEBP":return "cover.webp","image/webp",image


def audio_art_path(folder):
    for name in ("audio-cover.jpg","audio-cover.png","audio-cover.webp"):
        if (folder/name).is_file():return folder/name


def source_audio_art(folder):
    index=folder/"resources.json"
    if index.is_file():
        resources=json.loads(index.read_text(encoding="utf8"))
        if any(re.fullmatch(r"track0\.[a-z0-9]+",k) for k in resources):
            for name in ("cover.jpg","cover.png","cover.webp"):
                path=resource(folder,name)
                if name in resources and path.is_file():return name,path


def embedded_chapters(metadata, duration):
    chapters=[]
    previous=0.0
    for item in metadata.get("chapters",[]):
        try:
            start,end=float(item["start_time"]),min(float(item["end_time"]),duration)
        except (KeyError,TypeError,ValueError):
            return []
        if not math.isfinite(start) or not math.isfinite(end) or not previous<=start<end or end-start<.001:
            return []
        chapter_title=str(item.get("tags",{}).get("title") or "").strip()
        chapters.append((start,end,chapter_title or f"Kapitel {len(chapters)+1}"))
        previous=end
    return chapters


def audio_epub(target, tracks, title, author, *, linked=False, title_folder="", podcast=None):
    """Give the current Android reader seekable audio chapters in an EPUB media overlay."""
    items, spine, timings = [], [], []
    fields={}
    has_picture=False
    with zipfile.ZipFile(target, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        if podcast and podcast.get("guide") and podcast["guide"]["available"]:
            z.writestr("podcast-guide.json",podcast["guide"]["data"],compress_type=zipfile.ZIP_DEFLATED)
            items.append('<item id="episode-guide" href="podcast-guide.json" media-type="application/json"/>')
        z.writestr("META-INF/container.xml", '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        for i, (track, label) in enumerate(tracks):
            metadata = probe(track)
            if i==0:
                fields=audio_metadata(metadata)
                if title_folder:
                    tags = {key.lower(): str(value).strip() for key, value in metadata["format"].get("tags", {}).items()}
                    title = audiobook_title(tags.get("album"), title_folder)
                title=title or fields.pop("title","") or Path(label).stem
                author=author or fields.pop("author","")
            if not has_picture:
                picture=None
                if podcast is None:
                    picture=track_picture(track,metadata)
                elif i==0 and (art:=podcast.get("art")):
                    mime,image=art
                    extension={"image/jpeg":"jpg","image/png":"png","image/webp":"webp"}[mime]
                    picture=("cover."+extension,mime,image)
                if picture:
                    cover,mime,image=picture
                    z.writestr(cover,image)
                    items.append(f'<item id="cover" href="{cover}" media-type="{mime}" properties="cover-image"/>')
                    has_picture=True
            duration = float(metadata["format"]["duration"])
            if not any(s["codec_type"]=="audio" for s in metadata["streams"]) or not math.isfinite(duration) or duration <= 0:
                raise ValueError("Die Datei enthält keine gültige Tonspur.")
            ext = track.suffix.lower()
            audio = f"track{i}{ext}"
            mime = {".m4b":"audio/mp4",".m4a":"audio/mp4",".mp3":"audio/mpeg",".ogg":"audio/ogg",".wav":"audio/wav",".flac":"audio/flac"}[ext]
            items.append(f'<item id="a{i}" href="{audio}" media-type="{mime}"/>')
            if linked:
                z.writestr(audio,b'')
            else:
                z.write(track,audio)
            chapters = embedded_chapters(metadata,duration) if ext==".m4b" else []
            for start,end,name in chapters or [(0.0,duration,label)]:
                index=len(spine)
                items.extend((f'<item id="p{index}" href="{index}.xhtml" media-type="application/xhtml+xml" media-overlay="s{index}"/>',
                              f'<item id="s{index}" href="{index}.smil" media-type="application/smil+xml"/>'))
                spine.append(f'<itemref idref="p{index}"/>')
                timings.append(f'<meta property="media:duration" refines="#s{index}">{end-start:.3f}s</meta>')
                z.writestr(f"{index}.xhtml",f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{escape(name)}</title></head><body><h1 id="track">{escape(name)}</h1></body></html>')
                z.writestr(f"{index}.smil",f'<smil xmlns="http://www.w3.org/ns/SMIL" version="3.0"><body><seq><par><text src="{index}.xhtml#track"/><audio src="{audio}" clipBegin="{start:.3f}s" clipEnd="{end:.3f}s"/></par></seq></body></smil>')
        # A new offline copy can show its original notes even before its first catalog sync.
        notes = ((podcast or {}).get("metadata") or {}).get("description")
        description = f'<dc:description>{escape(notes)}</dc:description>' if notes else ""
        z.writestr("book.opf", f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">urn:audilege:{target.parent.name}</dc:identifier><dc:title>{escape(title)}</dc:title><dc:creator>{escape(author)}</dc:creator>{description}<dc:language>de</dc:language>{"".join(timings)}</metadata><manifest>{"".join(items)}</manifest><spine>{"".join(spine)}</spine></package>')
    return {k:v for k,v in fields.items() if k not in ("title","author")}
