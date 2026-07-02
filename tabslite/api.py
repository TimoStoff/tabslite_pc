"""Network access for searching and fetching tabs.

Mirrors the two backends used by the Android TabsLite app:
  * Ultimate Guitar's public API for search (an MD5 API key is derived from the
    server time, exactly like the Android client does).
  * The "tabslite" Firebase Firestore project for the actual tab content, read
    through the public Firestore REST API.
"""

import datetime
import hashlib
import json
import random
import string
import time
import urllib.parse
import urllib.request

USER_AGENT = "UGT_ANDROID/5.10.12 ("
FIREBASE_API_KEY = "AIzaSyDkBy5ak-LT_8dXZdYs-MrKJNRWKQVhGLg"
FIREBASE_PROJECT = "tabslite"
ID_PREFIX = "7567-"  # UG search returns bare ids; Firestore stores them prefixed

_device_id = "".join(random.choice("123456789abcdef") for _ in range(16))


class ApiError(Exception):
    pass


def _request(url, headers=None, data=None, timeout=15):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as ex:
        raise ApiError(f"HTTP {ex.code} for {url}: {ex.read().decode(errors='replace')[:200]}")
    except urllib.error.URLError as ex:
        raise ApiError(f"Network error for {url}: {ex.reason}")


# region Ultimate Guitar search

def _server_time():
    data = _request(
        "https://api.ultimate-guitar.com/api/v1/common/hello",
        headers={"Accept": "application/json", "User-Agent": USER_AGENT,
                 "x-ug-client-id": _device_id},
    )
    return data["timestamp"]


def _api_key():
    ts = _server_time()
    dt = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
    # format "yyyy-MM-dd:H" in UTC, hour without leading zero
    stamp = f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}:{dt.hour}"
    return hashlib.md5((_device_id + stamp + "createLog()").encode()).hexdigest()


def search(title, page=1):
    """Search for tabs. Returns a list of result dicts (one per tab)."""
    key = _api_key()
    url = ("https://api.ultimate-guitar.com/api/v1/tab/search?"
           f"title={urllib.parse.quote(title)}&page={page}&type[]=300&official[]=0")
    headers = {"Accept-Charset": "utf-8", "Accept": "application/json",
               "User-Agent": USER_AGENT, "x-ug-client-id": _device_id,
               "x-ug-api-key": key}
    data = _request(url, headers=headers)
    if not isinstance(data, dict):
        return []  # "did you mean" suggestion came back instead of results
    results = []
    for t in data.get("tabs", []):
        if t.get("type", "").lower() not in ("chords", ""):
            continue  # only chord tabs are fetchable from Firestore
        results.append({
            "tab_id": f"{ID_PREFIX}{t['id']}",
            "song_id": f"{ID_PREFIX}{t.get('song_id', 0)}",
            "song_name": t.get("song_name", ""),
            "artist_name": t.get("artist_name", ""),
            "type": t.get("type", ""),
            "version": t.get("version", 0),
            "votes": t.get("votes", 0),
            "rating": round(t.get("rating", 0.0), 2),
        })
    return results

# endregion

# region Firestore tab content

def _fs_value(field):
    """Unwrap a single Firestore typed value into a Python value."""
    if field is None:
        return None
    for key, val in field.items():
        if key == "integerValue":
            return int(val)
        if key == "doubleValue":
            return float(val)
        if key == "booleanValue":
            return bool(val)
        if key == "stringValue":
            return val
        if key == "nullValue":
            return None
    return None


def fetch_tab_content(tab_id):
    """Fetch full tab data (incl. content) from Firestore. Returns a dict or None."""
    url = (f"https://firestore.googleapis.com/v1/projects/{FIREBASE_PROJECT}"
           f"/databases/(default)/documents:runQuery?key={FIREBASE_API_KEY}")
    body = {"structuredQuery": {
        "from": [{"collectionId": "tabs"}],
        "where": {"compositeFilter": {"op": "AND", "filters": [
            {"fieldFilter": {"field": {"fieldPath": "status"}, "op": "IN",
                             "value": {"arrayValue": {"values": [
                                 {"stringValue": "approved"}, {"stringValue": "pending"}]}}}},
            {"fieldFilter": {"field": {"fieldPath": "id"}, "op": "EQUAL",
                             "value": {"stringValue": tab_id}}},
        ]}},
        "limit": 1,
    }}
    data = _request(url, headers={"Content-Type": "application/json"},
                    data=json.dumps(body).encode())
    for row in data:
        doc = row.get("document")
        if not doc:
            continue
        f = doc["fields"]
        return {
            "tab_id": _fs_value(f.get("id")) or tab_id,
            "song_id": _fs_value(f.get("song_id")) or "",
            "song_name": _fs_value(f.get("song_name")) or "",
            "artist_name": _fs_value(f.get("artist_name")) or "",
            "type": _fs_value(f.get("type")) or "Chords",
            "version": _fs_value(f.get("version")) or 0,
            "votes": _fs_value(f.get("votes")) or 0,
            "rating": round(_fs_value(f.get("rating")) or 0.0, 2),
            "capo": _fs_value(f.get("capo")) or 0,
            "tuning": _fs_value(f.get("tuning")) or "E A D G B E",
            "tonality": _fs_value(f.get("tonality_name")) or "",
            "content": _fs_value(f.get("content")) or "",
        }
    return None

# endregion

# region Firestore chord fingerings

def _fs_deep(value):
    """Recursively unwrap a Firestore typed value (scalars, arrays and maps)."""
    if not isinstance(value, dict):
        return value
    for key, val in value.items():
        if key == "arrayValue":
            return [_fs_deep(v) for v in val.get("values", [])]
        if key == "mapValue":
            return {k: _fs_deep(v) for k, v in val.get("fields", {}).items()}
        return _fs_value(value)
    return None


def _parse_variation(var):
    """Turn one Firestore variation map into a plain fingering dict.

    `frets`/`fingers` are indexed 0..n-1 where index 0 is the highest string
    (high E on a guitar); a fret of -1 means muted, 0 means open. `fret` is the
    base/position fret for voicings played up the neck. `capos` are barres.
    """
    return {
        "id": var.get("id", ""),
        "fret": int(var.get("fret", 0) or 0),
        "frets": [int(x) for x in var.get("frets", [])],
        "fingers": [int(x) for x in var.get("fingers", [])],
        "capos": [{"fret": int(c.get("fret", 0)),
                   "start": int(c.get("startString", 0)),
                   "last": int(c.get("lastString", 0)),
                   "finger": int(c.get("finger", 0))}
                  for c in var.get("listCapos", [])],
    }


def fetch_chord_variations(chord_names, instrument="guitar", tuning="E A D G B E"):
    """Fetch chord fingering charts from the public Firestore project.

    Mirrors the Android app's `chordVariations/{instrument}/{tuning}` collection.
    Returns a dict mapping each found chord name to a list of fingering dicts (see
    `_parse_variation`). Names with no chart on the server are simply absent.
    """
    names = list(dict.fromkeys(n for n in chord_names if n))  # de-dupe, keep order
    if not names:
        return {}
    base = (f"https://firestore.googleapis.com/v1/projects/{FIREBASE_PROJECT}"
            f"/databases/(default)/documents/chordVariations/{instrument}"
            f":runQuery?key={FIREBASE_API_KEY}")
    result = {}
    # Firestore IN filters take at most 30 values, so query in chunks.
    for i in range(0, len(names), 30):
        chunk = names[i:i + 30]
        body = {"structuredQuery": {
            "from": [{"collectionId": tuning}],
            "where": {"fieldFilter": {
                "field": {"fieldPath": "chord"}, "op": "IN",
                "value": {"arrayValue": {"values": [
                    {"stringValue": n} for n in chunk]}}}},
        }}
        data = _request(base, headers={"Content-Type": "application/json"},
                        data=json.dumps(body).encode())
        for row in data:
            doc = row.get("document")
            if not doc:
                continue
            f = doc["fields"]
            name = _fs_value(f.get("chord")) or doc["name"].rsplit("/", 1)[-1]
            result[name] = [_parse_variation(v) for v in _fs_deep(f.get("variations")) or []]
    return result

# endregion

# region Firestore publishing (push a user-created tab to the public server)

_FS_DOCS = (f"https://firestore.googleapis.com/v1/projects/{FIREBASE_PROJECT}"
            "/databases/(default)/documents")


def _gen_id(n=20):
    """A Firestore-style auto id (the format db.collection().document() makes)."""
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(n))


def _encode(value):
    """Encode a Python value as a Firestore typed value."""
    if isinstance(value, bool):
        return {"booleanValue": value}
    if isinstance(value, int):
        return {"integerValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, dict):
        return {"mapValue": {"fields": {k: _encode(v) for k, v in value.items()}}}
    return {"stringValue": "" if value is None else str(value)}


def _create_document(collection, doc_id, fields):
    url = f"{_FS_DOCS}/{collection}?documentId={doc_id}&key={FIREBASE_API_KEY}"
    body = {"fields": {k: _encode(v) for k, v in fields.items()}}
    return _request(url, headers={"Content-Type": "application/json"},
                    data=json.dumps(body).encode())


def _find_one_id(collection, equals, id_field):
    """Run a query for documents where all `equals` fields match; return id_field
    of the first match, or None."""
    filters = [{"fieldFilter": {"field": {"fieldPath": k}, "op": "EQUAL",
                                "value": _encode(v)}} for k, v in equals.items()]
    body = {"structuredQuery": {
        "from": [{"collectionId": collection}],
        "where": {"compositeFilter": {"op": "AND", "filters": filters}},
        "limit": 1,
    }}
    data = _request(f"{_FS_DOCS}:runQuery?key={FIREBASE_API_KEY}",
                    headers={"Content-Type": "application/json"},
                    data=json.dumps(body).encode())
    for row in data:
        doc = row.get("document")
        if doc:
            return _fs_value(doc["fields"].get(id_field))
    return None


def _ensure_artist(name):
    existing = _find_one_id("artists", {"artist_name": name}, "artist_id")
    if existing:
        return existing
    artist_id = _gen_id()
    _create_document("artists", artist_id,
                     {"artist_id": artist_id, "artist_name": name, "status": "pending"})
    return artist_id


def _ensure_song(name, artist_name, artist_id, genre):
    existing = _find_one_id("songs", {"song_name": name, "artist_name": artist_name,
                                      "artist_id": artist_id, "song_genre": genre}, "song_id")
    if existing:
        return existing
    song_id = _gen_id()
    _create_document("songs", song_id, {
        "song_id": song_id, "song_name": name, "artist_name": artist_name,
        "artist_id": artist_id, "song_genre": genre,
        "total_votes": 0, "versions_count": 0, "status": "pending"})
    return song_id


def publish_tab(song_name, artist_name, content, *, genre, difficulty="novice",
                tuning="E A D G B E", capo=0, version_description=""):
    """Publish a user-created tab to the public server (artist -> song -> tab).

    Mirrors the Android app: existing artist/song are reused by name, and the new
    tab is submitted with status "pending" for server-side moderation. Returns
    the new tab's id.
    """
    if not song_name.strip() or not artist_name.strip() or not content.strip():
        raise ApiError("Song name, artist name and content are all required to publish.")
    if not genre:
        raise ApiError("A genre is required to publish a tab.")

    artist_id = _ensure_artist(artist_name.strip())
    song_id = _ensure_song(song_name.strip(), artist_name.strip(), artist_id, genre)

    tab_id = _gen_id()
    _create_document("tabs", tab_id, {
        "id": tab_id, "song_id": song_id, "song_name": song_name.strip(),
        "artist_id": artist_id, "artist_name": artist_name.strip(),
        "song_genre": genre, "type": "Chords", "part": "", "version": 0, "votes": 0,
        "rating": 0.0, "date": int(time.time() * 1000), "status": "pending",
        "tab_access_type": "public", "tonality_name": "", "verified": 0,
        "unique_chords": "", "difficulty": difficulty, "ug_difficulty": "",
        "tuning": tuning, "capo": int(capo), "is_tab_ml": False, "versions_count": 0,
        "version_description": version_description,
        "contributor": {"user_id": "0", "username": "Unregistered"},
        "content": content,
    })
    return tab_id

# endregion
