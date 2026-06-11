"""Local persistence: cached/custom tabs, playlists, favorites, JSON import/export.

A SQLite database in ~/.local/share/tabslitepc/tabslite.db. Favorites are just a
built-in playlist (id = FAVORITES_ID). Per-entry transpose and capo overrides are
stored on the playlist entry so the same tab can sit in two playlists differently.
"""

import json
import os
import sqlite3
import time

FAVORITES_ID = 1
FAVORITES_NAME = "Favorites"

_DEFAULT_DIR = os.path.join(os.path.expanduser("~"), ".local", "share", "tabslitepc")


class Store:
    def __init__(self, path=None):
        if path is None:
            os.makedirs(_DEFAULT_DIR, exist_ok=True)
            path = os.path.join(_DEFAULT_DIR, "tabslite.db")
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    def _create_schema(self):
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS tabs (
            tab_id TEXT PRIMARY KEY, song_name TEXT, artist_name TEXT,
            type TEXT, version INTEGER, votes INTEGER, rating REAL,
            capo INTEGER DEFAULT 0, tuning TEXT, tonality TEXT,
            content TEXT, custom INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, created_at INTEGER);
        CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            playlist_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
            tab_id TEXT REFERENCES tabs(tab_id), transpose INTEGER DEFAULT 0,
            capo INTEGER, position INTEGER);
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        """)
        cur = self.db.execute("SELECT 1 FROM playlists WHERE id=?", (FAVORITES_ID,))
        if cur.fetchone() is None:
            self.db.execute("INSERT INTO playlists(id, name, created_at) VALUES (?,?,?)",
                            (FAVORITES_ID, FAVORITES_NAME, int(time.time())))
        self.db.commit()

    def close(self):
        self.db.close()

    # region settings

    def get_setting(self, key, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value):
        self.db.execute("INSERT INTO settings(key, value) VALUES (?,?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.db.commit()

    # endregion

    # region tabs

    def save_tab(self, tab):
        """Upsert a tab dict (keys match api.fetch_tab_content output)."""
        self.db.execute("""
            INSERT INTO tabs(tab_id, song_name, artist_name, type, version, votes,
                             rating, capo, tuning, tonality, content, custom)
            VALUES (:tab_id,:song_name,:artist_name,:type,:version,:votes,:rating,
                    :capo,:tuning,:tonality,:content,:custom)
            ON CONFLICT(tab_id) DO UPDATE SET
                song_name=CASE WHEN excluded.song_name != '' THEN excluded.song_name ELSE tabs.song_name END,
                artist_name=CASE WHEN excluded.artist_name != '' THEN excluded.artist_name ELSE tabs.artist_name END,
                type=CASE WHEN excluded.type != '' THEN excluded.type ELSE tabs.type END,
                version=CASE WHEN excluded.version != 0 THEN excluded.version ELSE tabs.version END,
                votes=CASE WHEN excluded.votes != 0 THEN excluded.votes ELSE tabs.votes END,
                rating=CASE WHEN excluded.rating != 0 THEN excluded.rating ELSE tabs.rating END,
                capo=CASE WHEN excluded.capo != 0 THEN excluded.capo ELSE tabs.capo END,
                tuning=CASE WHEN excluded.tuning != '' THEN excluded.tuning ELSE tabs.tuning END,
                tonality=CASE WHEN excluded.tonality != '' THEN excluded.tonality ELSE tabs.tonality END,
                content=CASE WHEN excluded.content != '' THEN excluded.content ELSE tabs.content END
        """, {
            "tab_id": tab["tab_id"], "song_name": tab.get("song_name", ""),
            "artist_name": tab.get("artist_name", ""), "type": tab.get("type", ""),
            "version": tab.get("version", 0), "votes": tab.get("votes", 0),
            "rating": tab.get("rating", 0.0), "capo": tab.get("capo", 0),
            "tuning": tab.get("tuning", ""), "tonality": tab.get("tonality", ""),
            "content": tab.get("content", ""), "custom": tab.get("custom", 0),
        })
        self.db.commit()

    def get_tab(self, tab_id):
        row = self.db.execute("SELECT * FROM tabs WHERE tab_id=?", (tab_id,)).fetchone()
        return dict(row) if row else None

    def create_custom_tab(self, song_name, artist_name, content, capo=0):
        tab_id = f"custom-{int(time.time() * 1000)}"
        self.save_tab({"tab_id": tab_id, "song_name": song_name,
                       "artist_name": artist_name, "type": "Chords", "version": 0,
                       "votes": 0, "rating": 0.0, "capo": capo, "tuning": "E A D G B E",
                       "tonality": "", "content": content, "custom": 1})
        return tab_id

    def update_custom_tab(self, tab_id, song_name, artist_name, content, capo=0):
        self.db.execute("""UPDATE tabs SET song_name=?, artist_name=?, content=?, capo=?
                           WHERE tab_id=?""",
                        (song_name, artist_name, content, capo, tab_id))
        self.db.commit()

    # endregion

    # region playlists & entries

    def list_playlists(self):
        rows = self.db.execute("SELECT id, name FROM playlists ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def create_playlist(self, name):
        cur = self.db.execute("INSERT INTO playlists(name, created_at) VALUES (?,?)",
                              (name, int(time.time())))
        self.db.commit()
        return cur.lastrowid

    def rename_playlist(self, playlist_id, name):
        self.db.execute("UPDATE playlists SET name=? WHERE id=?", (name, playlist_id))
        self.db.commit()

    def delete_playlist(self, playlist_id):
        if playlist_id == FAVORITES_ID:
            raise ValueError("Cannot delete the Favorites playlist")
        self.db.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
        self.db.commit()

    def _next_position(self, playlist_id):
        row = self.db.execute("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM entries WHERE playlist_id=?",
                              (playlist_id,)).fetchone()
        return row["p"]

    def add_to_playlist(self, playlist_id, tab_id, transpose=0, capo=None):
        self.db.execute("""INSERT INTO entries(playlist_id, tab_id, transpose, capo, position)
                           VALUES (?,?,?,?,?)""",
                        (playlist_id, tab_id, transpose, capo, self._next_position(playlist_id)))
        self.db.commit()

    def remove_entry(self, entry_id):
        self.db.execute("DELETE FROM entries WHERE id=?", (entry_id,))
        self.db.commit()

    def update_entry(self, entry_id, transpose=None, capo=...):
        if transpose is not None:
            self.db.execute("UPDATE entries SET transpose=? WHERE id=?", (transpose, entry_id))
        if capo is not ...:
            self.db.execute("UPDATE entries SET capo=? WHERE id=?", (capo, entry_id))
        self.db.commit()

    def get_entry(self, entry_id):
        """A single playlist entry joined with its tab data, or None."""
        row = self.db.execute("""
            SELECT e.id AS entry_id, e.transpose, e.capo AS capo_override, e.position, t.*
            FROM entries e JOIN tabs t ON t.tab_id = e.tab_id
            WHERE e.id=?""", (entry_id,)).fetchone()
        return dict(row) if row else None

    def list_entries(self, playlist_id):
        """Entries of a playlist joined with their tab data, in order."""
        rows = self.db.execute("""
            SELECT e.id AS entry_id, e.transpose, e.capo AS capo_override, e.position,
                   t.*
            FROM entries e JOIN tabs t ON t.tab_id = e.tab_id
            WHERE e.playlist_id=? ORDER BY e.position, e.id""", (playlist_id,)).fetchall()
        return [dict(r) for r in rows]

    # endregion

    # region favorites convenience

    def is_favorite(self, tab_id):
        row = self.db.execute("SELECT 1 FROM entries WHERE playlist_id=? AND tab_id=?",
                              (FAVORITES_ID, tab_id)).fetchone()
        return row is not None

    def set_favorite(self, tab_id, favorite, transpose=0, capo=None):
        if favorite and not self.is_favorite(tab_id):
            self.add_to_playlist(FAVORITES_ID, tab_id, transpose, capo)
        elif not favorite:
            self.db.execute("DELETE FROM entries WHERE playlist_id=? AND tab_id=?",
                            (FAVORITES_ID, tab_id))
            self.db.commit()

    # endregion

    # region JSON import / export

    def export_playlist(self, playlist_id):
        """Return a self-contained dict for a playlist (tab content included)."""
        name = self.db.execute("SELECT name FROM playlists WHERE id=?",
                               (playlist_id,)).fetchone()["name"]
        items = []
        for e in self.list_entries(playlist_id):
            items.append({
                "tab_id": e["tab_id"], "song_name": e["song_name"],
                "artist_name": e["artist_name"], "type": e["type"],
                "version": e["version"], "capo": e["capo"], "tuning": e["tuning"],
                "tonality": e["tonality"], "content": e["content"],
                "custom": e["custom"], "transpose": e["transpose"],
                "capo_override": e["capo_override"],
            })
        return {"name": name, "tabs": items}

    def _playlist_id_by_title(self, title):
        row = self.db.execute("SELECT id FROM playlists WHERE name=? ORDER BY id LIMIT 1",
                              (title,)).fetchone()
        return row["id"] if row else None

    def _tab_ids_in(self, playlist_id):
        rows = self.db.execute("SELECT tab_id FROM entries WHERE playlist_id=?",
                              (playlist_id,)).fetchall()
        return {r["tab_id"] for r in rows}

    def _normalize_import(self, data):
        """Turn either import format into a list of {title, favorites, entries} dicts.

        Supports this app's own export ({"name", "tabs":[...]}) and the Android
        TabsLite backup ({"playlists":[{"title","playlistId","entries":[...]}]}).
        """
        if isinstance(data, dict) and "playlists" in data:
            result = []
            for pl in data["playlists"]:
                title = pl.get("title") or "Imported playlist"
                favorites = pl.get("playlistId") == -1 or \
                    (title == FAVORITES_NAME and not pl.get("userCreated", True))
                entries = [{"tab_id": e.get("tabId") or e.get("tab_id"),
                            "transpose": e.get("transpose", 0)} for e in pl.get("entries", [])]
                result.append({"title": title, "favorites": favorites, "entries": entries})
            return result
        if isinstance(data, dict) and "tabs" in data:
            title = data.get("name", "Imported playlist")
            entries = [{"tab_id": t["tab_id"], "transpose": t.get("transpose", 0),
                        "capo_override": t.get("capo_override"), "tab": t}
                       for t in data["tabs"]]
            return [{"title": title, "favorites": title == FAVORITES_NAME, "entries": entries}]
        raise ValueError("Unrecognized playlist file format")

    def import_data(self, data):
        """Import playlists, merging into existing playlists by title and skipping
        tabs already present (so Favorites merges without duplicates). Tabs without
        embedded content are stored as stubs to be downloaded later. Returns a
        summary dict."""
        summary = {"playlists": 0, "added": 0}
        for pl in self._normalize_import(data):
            target = FAVORITES_ID if pl["favorites"] else \
                (self._playlist_id_by_title(pl["title"]) or self.create_playlist(pl["title"]))
            summary["playlists"] += 1
            existing = self._tab_ids_in(target)
            for e in pl["entries"]:
                tab_id = e.get("tab_id")
                if not tab_id or tab_id in existing:
                    continue
                full = e.get("tab")
                if full:  # native export: content travels with the tab
                    self.save_tab({
                        "tab_id": tab_id, "song_name": full.get("song_name", ""),
                        "artist_name": full.get("artist_name", ""), "type": full.get("type", ""),
                        "version": full.get("version", 0), "votes": 0,
                        "rating": full.get("rating", 0.0), "capo": full.get("capo", 0),
                        "tuning": full.get("tuning", ""), "tonality": full.get("tonality", ""),
                        "content": full.get("content", ""), "custom": full.get("custom", 0)})
                else:  # backup format: stub row, content downloaded on demand
                    self.save_tab({"tab_id": tab_id})
                self.add_to_playlist(target, tab_id, e.get("transpose", 0), e.get("capo_override"))
                existing.add(tab_id)
                summary["added"] += 1
        return summary

    def list_empty_tab_ids(self):
        """Non-custom tabs still missing content or metadata (need downloading).

        Includes tabs that have content but a blank song name, which can happen to
        an older database where a stub save wiped the name; re-fetching repairs it.
        """
        rows = self.db.execute(
            "SELECT tab_id FROM tabs WHERE (content='' OR song_name='') AND custom=0").fetchall()
        return [r["tab_id"] for r in rows]

    def export_playlist_to_file(self, playlist_id, path):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.export_playlist(playlist_id), fh, indent=2, ensure_ascii=False)

    def import_from_file(self, path):
        with open(path, encoding="utf-8") as fh:
            return self.import_data(json.load(fh))

    # endregion
