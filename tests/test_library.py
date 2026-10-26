from pathlib import Path
import hashlib
import tempfile
import unittest
from PIL import Image
from museum_backend.library import Library


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.image = self.source / "portrait.bmp"
        Image.new("RGB", (32, 48), "gray").save(self.image)
        self.library = Library(self.root / "library")

    def test_duplicates_preserve_sources_and_original(self):
        original = self.image.read_bytes()
        (self.source / "copy.bmp").write_bytes(original)
        first = self.library.import_directory(self.source)
        second = self.library.import_directory(self.source)
        self.assertEqual((first["imported"], first["duplicate"]), (1, 1))
        self.assertEqual(second["duplicate"], 2)
        self.assertEqual(self.library.stats(), {"photos": 1, "source_records": 2})
        row = self.library.list_photos()[0]
        self.assertEqual((row["width"], row["height"]), (32, 48))
        self.assertEqual((self.library.root / row["original_path"]).read_bytes(), original)
        self.assertEqual(self.image.read_bytes(), original)
        self.assertEqual(row["sha256"], hashlib.sha256(original).hexdigest())

    def test_corrupt_file_does_not_stop_import(self):
        (self.source / "broken.jpg").write_bytes(b"invalid")
        result = self.library.import_directory(self.source)
        self.assertEqual((result["imported"], result["failed"]), (1, 1))
        self.assertEqual(len(list((self.library.root / "originals").iterdir())), 1)

    def test_changed_source_keeps_both_versions(self):
        self.library.import_file(self.image)
        Image.new("RGB", (64, 48), "white").save(self.image)
        self.library.import_file(self.image)
        self.assertEqual(self.library.stats(), {"photos": 2, "source_records": 2})

    def test_missing_original_is_repaired_by_reimport(self):
        self.library.import_file(self.image)
        row = self.library.list_photos()[0]
        stored = self.library.root / row["original_path"]
        stored.unlink()
        self.library.import_file(self.image)
        self.assertEqual(stored.read_bytes(), self.image.read_bytes())

    def test_nested_storage_is_excluded(self):
        self.library.import_file(self.image)
        result = self.library.import_directory(self.root)
        self.assertEqual(result["duplicate"], 1)


if __name__ == "__main__":
    unittest.main()
