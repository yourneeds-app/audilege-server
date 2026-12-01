from pathlib import Path
from unittest import TestCase

from dictionary_lookup import lookup


class DictionaryTest(TestCase):
    folder = Path(__file__).resolve().parents[1] / "web"

    def test_inflected_forms_and_both_translation_directions(self):
        for pair, word, lemma in (("de-de","ging","gehen"), ("de-de","Häusern","Haus"),
                                  ("en-de","book","book"), ("de-en","Buch","Buch")):
            with self.subTest(pair=pair,word=word):
                matches = lookup(self.folder,pair,word)["entries"]
                self.assertTrue(any(row["head"] == lemma and row["senses"] for row in matches))
        self.assertEqual(lookup(self.folder,"de-de","xyzzyqzy")["entries"],[])
        with self.assertRaises(ValueError):
            lookup(self.folder,"../de-de","gehen")
