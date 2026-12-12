from core.i18n import tr
from core.runtime_paths import default_database_path
from pathlib import Path
import sqlite3

class Database:
    def __init__(self, path=None):
        if path is None:
            path = default_database_path()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS pattern_meta(
                fingerprint TEXT PRIMARY KEY,
                favorite INTEGER NOT NULL DEFAULT 0,
                category TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT ''
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS file_state(
                path TEXT PRIMARY KEY,
                mtime REAL NOT NULL,
                size INTEGER NOT NULL
            )
        """)
        self.conn.execute("CREATE TABLE IF NOT EXISTS categories(name TEXT PRIMARY KEY)")
        self.conn.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.conn.execute("""
            INSERT OR IGNORE INTO categories(name)
            SELECT DISTINCT category FROM pattern_meta WHERE category != ''
        """)
        self.conn.commit()

    def setting(self, key, default=""):
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        with self.conn:
            self.conn.execute("""
                INSERT INTO settings(key,value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """, (key, value))

    def categories(self):
        return sorted((row[0] for row in self.conn.execute("SELECT name FROM categories")),
                      key=str.casefold)

    def _category_name(self, name, previous=None):
        name = name.strip()
        if not name:
            raise ValueError(tr('Enter a category name.'))
        if any(existing != previous and existing.casefold() == name.casefold()
               for existing in self.categories()):
            raise ValueError(tr('A category with this name already exists.'))
        return name

    def add_category(self, name):
        name = self._category_name(name)
        with self.conn:
            self.conn.execute("INSERT INTO categories(name) VALUES(?)", (name,))
        return name

    def rename_category(self, previous, name):
        name = self._category_name(name, previous)
        with self.conn:
            result = self.conn.execute("UPDATE categories SET name=? WHERE name=?", (name, previous))
            if not result.rowcount:
                raise ValueError(tr('Category no longer exists.'))
            self.conn.execute("UPDATE pattern_meta SET category=? WHERE category=?", (name, previous))
        return name

    def delete_category(self, name):
        with self.conn:
            self.conn.execute("UPDATE pattern_meta SET category='' WHERE category=?", (name,))
            self.conn.execute("DELETE FROM categories WHERE name=?", (name,))

    def metadata(self, fingerprint):
        row = self.conn.execute(
            "SELECT favorite, category, tags FROM pattern_meta WHERE fingerprint=?",
            (fingerprint,)
        ).fetchone()
        return row or (0, "", "")

    def save_metadata(self, fingerprint, favorite, category, tags):
        if category:
            self.conn.execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (category,))
        self.conn.execute("""
            INSERT INTO pattern_meta(fingerprint, favorite, category, tags)
            VALUES(?,?,?,?)
            ON CONFLICT(fingerprint) DO UPDATE SET
            favorite=excluded.favorite, category=excluded.category, tags=excluded.tags
        """, (fingerprint, int(favorite), category, tags))
        self.conn.commit()

    def file_state(self, path):
        return self.conn.execute(
            "SELECT mtime, size FROM file_state WHERE path=?", (path,)
        ).fetchone()

    def update_metadata_batch(self, fingerprints, category=None, tags=None, append_tags=True):
        if category is not None and category != '' and category not in self.categories():
            raise ValueError(tr('The selected category no longer exists.'))

        def merge_tags(text):
            result, seen = [], set()
            for part in text.split(','):
                tag = part.strip()
                if tag and tag.casefold() not in seen:
                    seen.add(tag.casefold())
                    result.append(tag)
            return ', '.join(result)

        fingerprints = list(dict.fromkeys(fingerprints))
        with self.conn:
            for fingerprint in fingerprints:
                _, old_category, old_tags = self.metadata(fingerprint)
                new_category = old_category if category is None else category
                new_tags = old_tags
                if tags is not None:
                    new_tags = merge_tags(old_tags + ',' + tags if append_tags else tags)
                self.conn.execute("""
                    INSERT INTO pattern_meta(fingerprint, category, tags)
                    VALUES(?,?,?)
                    ON CONFLICT(fingerprint) DO UPDATE SET
                        category=excluded.category, tags=excluded.tags
                """, (fingerprint, new_category, new_tags))
        return len(fingerprints)

    def set_file_state(self, path, mtime, size):
        self.conn.execute("""
            INSERT INTO file_state(path,mtime,size) VALUES(?,?,?)
            ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime,size=excluded.size
        """, (path, mtime, size))
        self.conn.commit()
