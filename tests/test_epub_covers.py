import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from books import index_epub, resource
from library import Library
from server import edition_index, revision


def fixture(path, images, *, wrapper="", guide=""):
    items=['<item id="text" href="text.xhtml" media-type="application/xhtml+xml"/>']
    if wrapper:items.append('<item id="titlepage" href="pages/front.xhtml" media-type="application/xhtml+xml"/>')
    with ZipFile(path,"w") as archive:
        archive.writestr("META-INF/container.xml",'<container><rootfiles><rootfile full-path="Book/package.opf"/></rootfiles></container>')
        archive.writestr("Book/text.xhtml","<html><body><p>Fiktiver Testtext.</p></body></html>")
        for i,name in enumerate(images):
            items.append(f'<item id="art{i}" href="{name}" media-type="image/png"/>')
            archive.writestr("Book/"+name,b"\x89PNG\r\n\x1a\n"+bytes([i]))
        if wrapper:archive.writestr("Book/pages/front.xhtml",wrapper)
        archive.writestr("Book/package.opf",'<package><metadata><title>Testbuch</title></metadata><manifest>'+
                         "".join(items)+'</manifest><spine><itemref idref="text"/></spine>'+guide+'</package>')


class EpubCoverTest(unittest.TestCase):
    def test_selects_cover_from_guide_and_wrapper_or_unambiguous_name(self):
        wrapper='<html><body><svg xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="../plates/art.png"/></svg></body></html>'
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for i,(images,page,guide,expected) in enumerate((
                (["plates/art.png","other/cover.png"],wrapper,'<guide><reference type="cover" href="pages/front.xhtml"/></guide>',"Book/plates/art.png"),
                (["plates/art.png"],wrapper,"","Book/plates/art.png"),
                (["plates/Front-Cover.png","other/diagram.png"],"","","Book/plates/Front-Cover.png"),
                (["plates/cover.png","other/cover.png"],"","",None),
                (["plates/diagram.png"],"","",None),
            )):
                with self.subTest(case=i):
                    source=root/f"{i}.epub"
                    fixture(source,images,wrapper=page,guide=guide)
                    self.assertEqual(index_epub(source,root/str(i))["cover"],expected)

    def test_unmarked_opening_cover_and_small_publisher_logo(self):
        import struct
        from io import BytesIO
        from xml.etree import ElementTree as ET
        from books import epub_cover
        package=ET.fromstring('<package><manifest><item id="first" href="text/start.xhtml"/></manifest>'
                              '<spine><itemref idref="first"/></spine></package>')
        for width,height,expected in [(709,1128,"images/02.png"),(80,80,None),(900,400,None)]:
            data=BytesIO()
            with ZipFile(data,"w") as archive:
                archive.writestr("text/start.xhtml",'<html><body><p><a id="p1"/><img src="../images/02.png"/></p>'
                                 '<p>Testbuch</p><p><img src="../images/logo.png"/></p></body></html>')
                archive.writestr("images/02.png",b"\x89PNG\r\n\x1a\n"+struct.pack(">I",13)+b"IHDR"+struct.pack(">II",width,height))
            with ZipFile(data) as archive:
                self.assertEqual(epub_cover(archive,"content.opf",package),expected)

    def test_update_repairs_linked_edition_after_mount_returns_without_reindexing(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            source=root/"legacy.epub"
            fixture(source,["pics/cover.png"])
            original=source.read_bytes()
            lib=Library(root/"server")
            with patch("books.epub_cover",return_value=None):
                book=lib.import_tracks([(source,source.name)],{"category":"ebook"},link_root=root)
            with lib.db() as db:
                # This setting did not exist before cover discovery was introduced.
                db.execute("DELETE FROM server_settings WHERE key='epub_cover_discovery_v2'")
                edition,folder=lib.edition(db,book)
                prior_revision=revision(db)
            cached=resource(folder,"Book/pics/cover.png")
            self.assertFalse(cached.exists())
            unavailable=source.with_suffix(".offline")
            source.rename(unavailable)
            upgraded=Library(lib.data)
            upgraded.repair_epub_covers()
            with upgraded.db() as db:
                self.assertGreater(db.execute("SELECT retry_at FROM epub_cover_checks").fetchone()[0],0)
                db.execute("UPDATE epub_cover_checks SET retry_at=0")
            unavailable.rename(source)
            index=(folder/"index.json").read_bytes()
            with patch("library.index_epub",side_effect=AssertionError("unexpected full reindex")):
                restarted=Library(lib.data)
                restarted.repair_epub_covers()
            with restarted.db() as db:
                repaired,_=restarted.edition(db,book)
                self.assertEqual(repaired["cover"],"Book/pics/cover.png")
                self.assertEqual(db.execute("SELECT count(*) FROM epub_cover_checks").fetchone()[0],0)
                self.assertNotEqual(prior_revision,revision(db))
            self.assertEqual(source.read_bytes(),original)
            self.assertEqual((folder/"index.json").read_bytes(),index)
            self.assertEqual(cached.read_bytes(),b"\x89PNG\r\n\x1a\n\0")
            self.assertEqual(json.loads(edition_index(folder,edition["id"],False,repaired["cover"]))["cover"],repaired["cover"])
