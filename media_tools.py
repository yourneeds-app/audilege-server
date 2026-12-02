import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

PROBE = ["-show_entries","stream=codec_type,codec_name:stream_disposition=attached_pic:format=duration:format_tags:chapter=start_time,end_time:chapter_tags=title","-of","json"]
COVER = ["-map","0:v:0","-frames:v","1","-vf","scale=600:900:force_original_aspect_ratio=decrease","-c:v","mjpeg","-f","image2pipe","pipe:1"]
AUDIO = ["-map","0:a:0","-vn","-c:a","libmp3lame","-q:a","4","-f","mp3","pipe:1"]


def command(path, mode):
    binary = "ffprobe" if mode=="--probe" else "ffmpeg"
    if shutil.which(binary):
        base = [binary,"-v","error","-protocol_whitelist","file,pipe"]
        return base+PROBE+[str(path)] if mode=="--probe" else base+["-nostdin","-i",str(path)]+(COVER if mode=="--cover" else AUDIO)
    if sys.platform=="win32":
        from windows_worker import worker_command
        root=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().parent
        return worker_command(root/"worker"/"run.sh",path,mode)
    raise ValueError(f"Für diesen Import wird {binary} benötigt.")


def probe(path):
    if not shutil.which("ffprobe"):
        from tinytag import TinyTag, TinyTagException
        try:
            tag=TinyTag.get(path,image=True)
            if tag.duration and tag.duration>0:
                if path.suffix.lower()==".m4b":
                    try:
                        return ffprobe(path)
                    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError):
                        pass
                keys=("album","title","artist","albumartist","year","genre","comment")
                tags={k:getattr(tag,k) for k in keys if getattr(tag,k,None)}
                for key in ("asin","audible_asin","isbn","series","series_index","volume","narrator","publisher"):
                    if values := tag.other.get(key):
                        tags[key] = values[0]
                if "albumartist" in tags:tags["album_artist"]=tags.pop("albumartist")
                if "year" in tags:tags["date"]=tags.pop("year")
                picture=tag.images.any
                return {"format":{"duration":tag.duration,"tags":tags},"streams":[{"codec_type":"audio"}],
                        "picture":picture.data if picture else None}
        except TinyTagException:
            pass

    return ffprobe(path)


def ffprobe(path):
    r=subprocess.run(command(path,"--probe"),capture_output=True,timeout=60,check=True)
    return json.loads(r.stdout)


_VOLUME_PREFIX = re.compile(r"^(?:vol(?:ume)?|band)\.?\s*(\d+(?:[.,]\d+)?)\s*[-–—]\s*", re.I)


def display_audiobook_title(value):
    title=value.strip()
    prefix=_VOLUME_PREFIX.match(title)
    if not prefix:return title
    title=title[prefix.end():].strip()
    # Some directory names repeat the volume in a parenthetical series credit.
    # Keep subtitles and parenthetical edition names that do not match it.
    suffix=re.search(r"\s+\((?:ein|eine)\s+[^()]+?\s+(\d+)\)$",title,re.I)
    volume=prefix[1]
    if suffix and volume.isdigit() and int(suffix[1])==int(volume):
        title=title[:suffix.start()]
    return title


def audiobook_title(album, folder_title):
    """Prefer a book-level tag, with the folder as a fallback for old truncated tags."""
    folder_title = display_audiobook_title(folder_title)
    album = display_audiobook_title(album or "")
    if not album or re.fullmatch(r"(?:chapter|kapitel|track)\s*\d+", album, re.I):
        return folder_title
    # ID3v1 stores 30 bytes per title. Some tools retain that truncated text in newer tags.
    prefix = album.casefold()
    if len(album) >= 28 and folder_title.casefold().startswith(prefix) and len(folder_title) > len(album):
        return folder_title
    return album


def audio_metadata(info):
    tags={k.lower():str(v).strip() for k,v in info["format"].get("tags",{}).items()}
    fields={"title":tags.get("album") or tags.get("title"), "author":tags.get("album_artist") or tags.get("artist"),
            "narrator":tags.get("narrator"),"year":(tags.get("date") or "")[:4],"publisher":tags.get("publisher"),
            "series":tags.get("series"),"volume":tags.get("series_index") or tags.get("volume"),
            "tags":tags.get("genre"),"description":tags.get("description") or tags.get("comment"),
            "isbn":tags.get("isbn"),"asin":tags.get("asin") or tags.get("audible_asin")}
    return {k:v[:2000] for k,v in fields.items() if v}


def front_image_size(stream):
    """Read PNG or JPEG dimensions without decoding pixels or requiring Pillow."""
    data=stream.read(65536)
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16]==b"IHDR":
        return int.from_bytes(data[16:20],"big"),int.from_bytes(data[20:24],"big")
    if data.startswith(b"\xff\xd8"):
        pos=2
        while pos+9<=len(data) and data[pos]==255:
            pos+=1
            if data[pos]==255:continue
            marker=data[pos]
            size=int.from_bytes(data[pos+1:pos+3],"big")
            if marker in (192,193,194,195):
                return int.from_bytes(data[pos+6:pos+8],"big"),int.from_bytes(data[pos+4:pos+6],"big")
            if size<2 or marker in (217,218):break
            pos+=1+size
    return 0,0
