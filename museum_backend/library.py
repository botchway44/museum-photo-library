"""Local, content-addressed original storage and a transactional catalog."""
from pathlib import Path
from contextlib import contextmanager
import hashlib
import sqlite3
import tempfile
import uuid

from PIL import Image, ImageOps

EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


class Library:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "originals").mkdir(exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError(f"Unsupported database schema: {version}")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS photos (
                    id TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL UNIQUE,
                    original_path TEXT NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL,
                    format TEXT NOT NULL,
                    frames INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sources (
                    photo_id TEXT NOT NULL REFERENCES photos(id),
                    source_path TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (photo_id, source_path)
                );
                PRAGMA user_version = 1;
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "library.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def import_file(self, source):
        source = Path(source).resolve()
        if source.suffix.lower() not in EXTENSIONS:
            raise ValueError("Unsupported image extension")
        if source.is_relative_to(self.root):
            raise ValueError("Cannot import the library's own storage")
        # Hash and validate the copied bytes, protecting against changing source files.
        temporary = None
        try:
            digest = hashlib.sha256()
            with source.open("rb") as incoming, tempfile.NamedTemporaryFile(
                dir=self.root / "originals", delete=False
            ) as outgoing:
                temporary = Path(outgoing.name)
                for chunk in iter(lambda: incoming.read(1024 * 1024), b""):
                    digest.update(chunk)
                    outgoing.write(chunk)
            with Image.open(temporary) as image:
                image_format = image.format
                frames = getattr(image, "n_frames", 1)
                # Dimensions describe the EXIF-oriented first frame used by future UI.
                width, height = ImageOps.exif_transpose(image).size
                for index in range(frames):
                    image.seek(index)
                    image.load()
            sha = digest.hexdigest()
            relative = Path("originals") / sha
            destination = self.root / relative
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute("SELECT id FROM photos WHERE sha256=?", (sha,)).fetchone()
                photo_id = existing["id"] if existing else str(uuid.uuid4())
                # Replacing identical content also repairs a missing managed original.
                temporary.replace(destination)
                if not existing:
                    db.execute(
                        "INSERT INTO photos(id,sha256,original_path,width,height,format,frames) VALUES(?,?,?,?,?,?,?)",
                        (photo_id, sha, str(relative), width, height, image_format, frames),
                    )
                db.execute(
                    "INSERT OR IGNORE INTO sources(photo_id,source_path,filename) VALUES(?,?,?)",
                    (photo_id, str(source), source.name),
                )
            return {"photo_id": photo_id, "status": "duplicate" if existing else "imported"}
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def import_directory(self, directory):
        directory = Path(directory).resolve()
        if not directory.is_dir():
            raise ValueError("Import directory does not exist")
        counts = {"imported": 0, "duplicate": 0, "failed": 0}
        errors = []
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                continue
            if path.resolve().is_relative_to(self.root):
                continue
            try:
                result = self.import_file(path)
                counts[result["status"]] += 1
            except Exception as error:
                counts["failed"] += 1
                errors.append({"path": str(path), "error": str(error)})
        return {**counts, "errors": errors}

    def stats(self):
        with self.connect() as db:
            return {"photos": db.execute("SELECT COUNT(*) FROM photos").fetchone()[0],
                    "source_records": db.execute("SELECT COUNT(*) FROM sources").fetchone()[0]}

    def list_photos(self, limit=50, offset=0):
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("limit must be 1–200 and offset must be nonnegative")
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM photos ORDER BY created_at,id LIMIT ? OFFSET ?", (limit, offset)
            )]
