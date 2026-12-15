"""Loopback-only playback checks with a disposable profile and fictional books."""
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path
from zipfile import ZipFile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1]))
from server import Handler, Library, ThreadingHTTPServer


class QuietHandler(Handler):
    def log_message(self, *args):
        pass


with tempfile.TemporaryDirectory(dir=here) as scratch:
    temp = Path(scratch)
    lib = Library(temp / "data")
    lib.user("fixture", "example-not-live-1")
    parts = []
    for i, duration in enumerate([20, 36]):
        audio = temp / f"part-{i}.wav"
        with wave.open(str(audio), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            w.writeframes(b"\0\0" * (8000 * duration))
        parts.append((audio, audio.name))
    for i in range(1, 6):
        lib.import_tracks(parts if i in (1, 3) else parts[:1],
            {"category":"audio", "title":f"Fiktiver Titel {i}", "author":"Fiktiver Autor"})
    epub = temp / "aligned.epub"
    with ZipFile(epub, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="package.opf"/></rootfiles></container>')
        z.writestr("package.opf", '<package><metadata><title>Fiktives Mitlesebuch</title></metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml" media-overlay="sm"/><item id="sm" href="a.smil" media-type="application/smil+xml"/><item id="m" href="a.wav" media-type="audio/wav"/></manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml", '<html xmlns:epub="http://www.idpf.org/2007/ops"><body><p><span id="s" epub:type="storyteller:sentence-span"><span id="w1" epub:type="storyteller:word-span">Erstes</span> <span id="w2" epub:type="storyteller:word-span">Testwort.</span></span></p></body></html>')
        z.writestr("a.smil", '<smil><body><par><text src="a.xhtml#w1"/><audio src="a.wav" clipBegin="0s" clipEnd="8s"/></par><par><text src="a.xhtml#w2"/><audio src="a.wav" clipBegin="8s" clipEnd="20s"/></par></body></smil>')
        z.write(parts[0][0], "a.wav")
    lib.import_tracks([(epub, epub.name)], {"category":"ebook"})
    with ThreadingHTTPServer(("127.0.0.1",0), QuietHandler) as http:
        http.library = lib
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            subprocess.run(["node", str(here / "browser.cjs"), str(http.server_port)],
                           check=True, timeout=100)
        finally:
            http.shutdown()
