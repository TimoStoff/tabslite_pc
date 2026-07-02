"""Tkinter user interface for TabsLite PC."""

import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import api, fonts, pdf, tabparser
from .storage import FAVORITES_ID, Store

_NAMED_FONTS = ("TkDefaultFont", "TkTextFont", "TkFixedFont", "TkMenuFont",
                "TkHeadingFont", "TkTooltipFont", "TkCaptionFont",
                "TkSmallCaptionFont", "TkIconFont")

CHORD_COLOR = "#1565C0"

# Favorites sort options: label -> sort key ("song" / "artist" / None for the
# order songs were added). Insertion order sets the dropdown order.
_SORT_MODES = {"Song name": "song", "Artist": "artist", "Added order": None}
_SORT_DEFAULT = "Song name"

# Semitone index of each chord root, for ordering a chord sheet chromatically.
_CHORD_SEMITONE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4,
                   "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9,
                   "A#": 10, "Bb": 10, "B": 11}


def _chord_sort_key(name):
    root = name[:2] if name[:2] in _CHORD_SEMITONE else name[:1]
    return (_CHORD_SEMITONE.get(root, 99), name)


class App:
    def __init__(self, root):
        self.root = root
        self.store = Store()
        root.title("TabsLite PC")
        root.geometry("1100x720")

        self.mode = None              # 'search' | 'favorites' | 'playlists'
        self.results = []             # current search results (search mode)
        self.current_tab = None       # displayed tab dict (with content)
        self.current_entry_id = None  # playlist entry backing the view, or None
        self.transpose = 0
        self.capo = 0

        self._setup_fonts()
        self._build_toolbar()
        self._build_panes()
        self._build_statusbar()
        self.show_favorites()
        self._download_empty_tabs()  # resume any downloads left from a previous run

    def _setup_fonts(self):
        """Use a monospace font that renders accented characters everywhere."""
        self.font_options = fonts.available_families()
        saved = self.store.get_setting("font")
        family = saved if saved in self.font_options else self.font_options[0]
        self._apply_font(family)

    def _apply_font(self, family):
        self.mono_family = family
        for name in _NAMED_FONTS:
            try:
                tkfont.nametofont(name).configure(family=family)
            except tk.TclError:
                pass
        ttk.Style().configure("Treeview", font=(family, 10))
        if hasattr(self, "text"):  # live update when changed from the dropdown
            self.text.configure(font=(family, 11))
            self.text.tag_configure("chord", foreground=CHORD_COLOR, font=(family, 11, "bold"))
            self.text.tag_configure("header", foreground="#333333", font=(family, 11, "bold"))

    def _on_font_change(self, _event=None):
        family = self.font_var.get()
        self._apply_font(family)
        self.store.set_setting("font", family)

    # region layout

    def _build_toolbar(self):
        bar = ttk.Frame(self.root, padding=(6, 6))
        bar.pack(side=tk.TOP, fill=tk.X)
        self.search_var = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.search_var, width=40)
        entry.pack(side=tk.LEFT)
        entry.bind("<Return>", lambda e: self.do_search())
        ttk.Button(bar, text="Search", command=self.do_search).pack(side=tk.LEFT, padx=(4, 12))
        ttk.Button(bar, text="Favorites", command=self.show_favorites).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Playlists", command=self.show_playlists).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="New Tab", command=self.new_tab).pack(side=tk.LEFT, padx=2)

        self.font_var = tk.StringVar(value=self.mono_family)
        font_box = ttk.Combobox(bar, textvariable=self.font_var, values=self.font_options,
                                state="readonly", width=18)
        font_box.pack(side=tk.RIGHT)
        font_box.bind("<<ComboboxSelected>>", self._on_font_change)
        ttk.Label(bar, text="Font:").pack(side=tk.RIGHT, padx=(0, 4))

    def _build_panes(self):
        panes = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        panes.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        left = ttk.Frame(panes, width=340)
        left.pack_propagate(False)
        self.list_title = ttk.Label(left, text="", font=("TkDefaultFont", 10, "bold"))
        self.list_title.pack(side=tk.TOP, anchor=tk.W, padx=6, pady=(6, 2))

        self.sort_bar = ttk.Frame(left)  # packed/unpacked per mode (favorites only)
        ttk.Label(self.sort_bar, text="Sort:").pack(side=tk.LEFT, padx=(6, 2))
        saved_sort = self.store.get_setting("fav_sort")
        self.sort_var = tk.StringVar(
            value=saved_sort if saved_sort in _SORT_MODES else _SORT_DEFAULT)
        sort_box = ttk.Combobox(self.sort_bar, textvariable=self.sort_var,
                                values=list(_SORT_MODES), state="readonly", width=14)
        sort_box.pack(side=tk.LEFT)
        sort_box.bind("<<ComboboxSelected>>", self._on_sort_change)

        self.tree = ttk.Treeview(left, show="tree", selectmode="extended")
        self.tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.left_buttons = ttk.Frame(left, padding=(6, 4))
        self.left_buttons.pack(side=tk.BOTTOM, fill=tk.X)
        panes.add(left, weight=0)

        right = ttk.Frame(panes)
        self._build_viewer(right)
        panes.add(right, weight=1)

    def _build_viewer(self, parent):
        head = ttk.Frame(parent, padding=(8, 6))
        head.pack(side=tk.TOP, fill=tk.X)
        self.song_label = ttk.Label(head, text="", font=("TkDefaultFont", 14, "bold"))
        self.song_label.pack(side=tk.TOP, anchor=tk.W)
        self.artist_label = ttk.Label(head, text="", foreground="#555555")
        self.artist_label.pack(side=tk.TOP, anchor=tk.W)

        controls = ttk.Frame(parent, padding=(8, 0))
        controls.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(controls, text="Capo:").pack(side=tk.LEFT)
        ttk.Button(controls, text="-", width=2, command=lambda: self.change_capo(-1)).pack(side=tk.LEFT)
        self.capo_label = ttk.Label(controls, text="0", width=3, anchor=tk.CENTER)
        self.capo_label.pack(side=tk.LEFT)
        ttk.Button(controls, text="+", width=2, command=lambda: self.change_capo(1)).pack(side=tk.LEFT)

        ttk.Label(controls, text="   Transpose:").pack(side=tk.LEFT)
        ttk.Button(controls, text="-", width=2, command=lambda: self.change_transpose(-1)).pack(side=tk.LEFT)
        self.transpose_label = ttk.Label(controls, text="0", width=3, anchor=tk.CENTER)
        self.transpose_label.pack(side=tk.LEFT)
        ttk.Button(controls, text="+", width=2, command=lambda: self.change_transpose(1)).pack(side=tk.LEFT)
        ttk.Button(controls, text="Reset", command=self.reset_transpose).pack(side=tk.LEFT, padx=(2, 12))

        self.fav_button = ttk.Button(controls, text="♥ Favorite", command=self.toggle_favorite)
        self.fav_button.pack(side=tk.LEFT, padx=2)
        ttk.Button(controls, text="+ Playlist", command=self.add_to_playlist_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(controls, text="Export PDF", command=self.export_current_pdf).pack(side=tk.LEFT, padx=2)
        self.edit_button = ttk.Button(controls, text="Edit", command=self.edit_current)
        self.edit_button.pack(side=tk.LEFT, padx=2)
        self.push_button = ttk.Button(controls, text="Push to Web", command=self.push_current)
        self.push_button.pack(side=tk.LEFT, padx=2)

        body = ttk.Frame(parent)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=6)
        self.text = tk.Text(body, wrap="none", font=(self.mono_family, 11), borderwidth=0,
                            background="#fcfcfc", spacing1=0, spacing3=0)
        yscroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.text.yview)
        xscroll = ttk.Scrollbar(body, orient=tk.HORIZONTAL, command=self.text.xview)
        self.text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)
        xscroll.pack(side=tk.BOTTOM, fill=tk.X)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.text.tag_configure("chord", foreground=CHORD_COLOR, font=(self.mono_family, 11, "bold"))
        self.text.tag_configure("header", foreground="#333333", font=(self.mono_family, 11, "bold"))
        self.text.configure(state=tk.DISABLED)

    def _build_statusbar(self):
        self.status = tk.StringVar(value="Ready")
        ttk.Label(self.root, textvariable=self.status, relief=tk.SUNKEN,
                  anchor=tk.W, padding=(6, 2)).pack(side=tk.BOTTOM, fill=tk.X)

    # endregion

    # region helpers

    def _async(self, work, done):
        def runner():
            try:
                result, err = work(), None
            except Exception as ex:  # noqa: BLE001 - surfaced to the user
                result, err = None, ex
            self.root.after(0, lambda: done(result, err))
        threading.Thread(target=runner, daemon=True).start()

    def _set_left_buttons(self, specs):
        for child in self.left_buttons.winfo_children():
            child.destroy()
        cols = 3
        for i in range(cols):
            self.left_buttons.columnconfigure(i, weight=1)
        for i, (text, cmd) in enumerate(specs):
            ttk.Button(self.left_buttons, text=text, command=cmd).grid(
                row=i // cols, column=i % cols, padx=1, pady=1, sticky="ew")

    def _clear_tree(self):
        self.tree.delete(*self.tree.get_children())

    # endregion

    # region search

    def do_search(self):
        query = self.search_var.get().strip()
        if not query:
            return
        self.mode = "search"
        self.sort_bar.pack_forget()
        self.list_title.config(text=f'Search: "{query}"')
        self._set_left_buttons([])
        self._clear_tree()
        self.status.set("Searching…")

        def done(results, err):
            if err:
                self.status.set(f"Search failed: {err}")
                return
            self.results = results
            for i, r in enumerate(results):
                label = f"{r['song_name']} — {r['artist_name']}  (v{r['version']}, ♥{r['votes']})"
                self.tree.insert("", tk.END, iid=f"r-{i}", text=label)
            self.status.set(f"{len(results)} result(s)")
        self._async(lambda: api.search(query), done)

    # endregion

    # region favorites / playlists lists

    def show_favorites(self):
        self.mode = "favorites"
        self.list_title.config(text="Favorites")
        self.sort_bar.pack(side=tk.TOP, anchor=tk.W, pady=(0, 4), before=self.tree)
        self._set_left_buttons([
            ("Remove", self.delete_selected_entries),
            ("Print", self.print_selected),
            ("Chords", self.chord_sheet_selected),
            ("JSON", lambda: self.export_playlist_json(FAVORITES_ID)),
        ])
        self._populate_entries(FAVORITES_ID)

    def _on_sort_change(self, _event=None):
        self.store.set_setting("fav_sort", self.sort_var.get())
        if self.mode == "favorites":
            self._populate_entries(FAVORITES_ID)

    def _sorted_for_favorites(self, entries):
        """Order favorites entries by the selected sort (by song or artist name,
        each with the other as a tiebreak); other orders keep the stored order."""
        key = _SORT_MODES.get(self.sort_var.get())
        if key == "song":
            return sorted(entries, key=lambda e: ((e["song_name"] or "").lower(),
                                                  (e["artist_name"] or "").lower()))
        if key == "artist":
            return sorted(entries, key=lambda e: ((e["artist_name"] or "").lower(),
                                                  (e["song_name"] or "").lower()))
        return list(entries)

    @staticmethod
    def _entry_label(e):
        if e["song_name"] or e["artist_name"]:
            return f"{e['song_name']} — {e['artist_name']}"
        return f"(not downloaded) {e['tab_id']}"

    def _populate_entries(self, playlist_id):
        self._clear_tree()
        entries = self.store.list_entries(playlist_id)
        if playlist_id == FAVORITES_ID:
            entries = self._sorted_for_favorites(entries)
        for e in entries:
            self.tree.insert("", tk.END, iid=f"e-{e['entry_id']}", text=self._entry_label(e))

    def show_playlists(self):
        self.mode = "playlists"
        self.sort_bar.pack_forget()
        self.list_title.config(text="Playlists")
        self._set_left_buttons([
            ("New", self.new_playlist),
            ("Del List", self.delete_selected_playlist),
            ("Import", self.import_playlist_json),
            ("Remove", self.delete_selected_entries),
            ("Print", self.print_selected),
            ("Chords", self.chord_sheet_selected),
            ("JSON", self.export_selected_playlist_json),
        ])
        self._clear_tree()
        for pl in self.store.list_playlists():
            node = self.tree.insert("", tk.END, iid=f"pl-{pl['id']}", text=pl["name"], open=False)
            for e in self.store.list_entries(pl["id"]):
                self.tree.insert(node, tk.END, iid=f"e-{e['entry_id']}",
                                 text=self._entry_label(e))

    def _selected_playlist_id(self):
        sel = self.tree.focus()
        if sel.startswith("pl-"):
            return int(sel[3:])
        if sel.startswith("e-"):
            parent = self.tree.parent(sel)
            if parent.startswith("pl-"):
                return int(parent[3:])
        return None

    def new_playlist(self):
        name = simpledialog.askstring("New playlist", "Playlist name:", parent=self.root)
        if name:
            self.store.create_playlist(name.strip())
            self.show_playlists()

    def delete_selected_playlist(self):
        pid = self._selected_playlist_id()
        if pid is None:
            self.status.set("Select a playlist to delete")
            return
        if pid == FAVORITES_ID:
            self.status.set("The Favorites playlist cannot be deleted")
            return
        if messagebox.askyesno("Delete playlist", "Delete this playlist?"):
            self.store.delete_playlist(pid)
            self.show_playlists()

    def _selected_entry_ids(self):
        return [int(iid[2:]) for iid in self.tree.selection() if iid.startswith("e-")]

    def delete_selected_entries(self):
        entry_ids = self._selected_entry_ids()
        if not entry_ids:
            self.status.set("Select one or more songs to remove")
            return
        where = "Favorites" if self.mode == "favorites" else "their playlist"
        if not messagebox.askyesno("Remove songs",
                                   f"Remove {len(entry_ids)} song(s) from {where}?"):
            return
        for entry_id in entry_ids:
            self.store.remove_entry(entry_id)
        if self.mode == "favorites":
            self.show_favorites()
        else:
            self.show_playlists()
        self.status.set(f"Removed {len(entry_ids)} song(s)")

    def print_selected(self):
        tabs = []
        for entry_id in self._selected_entry_ids():
            e = self.store.get_entry(entry_id)
            if e:
                capo = e["capo_override"] if e["capo_override"] is not None else e["capo"]
                tabs.append(self._effective_tab(e, e["transpose"], capo))
        if tabs:
            self._export_tabs_pdf(tabs, "tabs")
            return
        # nothing selected: fall back to the whole current playlist / favorites
        pid = self._selected_playlist_id()
        if pid is None and self.mode == "favorites":
            pid = FAVORITES_ID
        if pid is None:
            self.status.set("Select songs (or a playlist) to print")
            return
        self.export_playlist_pdf(pid)

    # region chord cheat sheet

    @staticmethod
    def _collect_chords(tabs):
        """Distinct chord names used across `tabs`, each tab's transpose applied,
        ordered chromatically by root then name."""
        names, seen = [], set()
        for t in tabs:
            content = tabparser.apply_transpose(
                tabparser.normalize(t.get("content", "")), t.get("transpose", 0))
            for ch in tabparser.chords_used(content):
                if ch not in seen:
                    seen.add(ch)
                    names.append(ch)
        names.sort(key=_chord_sort_key)
        return names

    def _chord_sheet_for_tabs(self, tabs, title):
        names = self._collect_chords(tabs)
        if not names:
            self.status.set("No chords found in the selected songs")
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf",
                                            initialfile="chords.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        self.status.set(f"Fetching {len(names)} chord chart(s)…")

        def done(variations, err):
            if err:
                self.status.set(f"Couldn't fetch chord charts: {err}")
                return
            entries = [{"name": n, "variation": (variations.get(n) or [None])[0]}
                       for n in names]
            try:
                pdf.export_chord_sheet(entries, path, title=title)
            except Exception as ex:  # noqa: BLE001 - surfaced to the user
                self.status.set(f"Chord sheet export failed: {ex}")
                return
            missing = sum(1 for e in entries if not e["variation"])
            msg = f"Chord sheet with {len(entries)} chord(s) saved to {path}"
            if missing:
                msg += f" — {missing} had no chart on the server"
            self.status.set(msg)
        self._async(lambda: api.fetch_chord_variations(names), done)

    def chord_sheet_selected(self):
        """Build a chord cheat sheet from the selected songs, or, if none are
        selected, from the whole current playlist / favorites."""
        tabs = []
        for entry_id in self._selected_entry_ids():
            e = self.store.get_entry(entry_id)
            if e:
                tabs.append(self._effective_tab(e, e["transpose"], e["capo"]))
        if tabs:
            self._chord_sheet_for_tabs(tabs, "Chord Sheet")
            return
        pid = self._selected_playlist_id()
        if pid is None and self.mode == "favorites":
            pid = FAVORITES_ID
        if pid is None:
            self.status.set("Select songs (or a playlist) for a chord sheet")
            return
        name = next((p["name"] for p in self.store.list_playlists() if p["id"] == pid),
                    "Playlist")
        self._chord_sheet_for_tabs(self._playlist_tabs(pid), f"{name} — Chord Sheet")

    # endregion

    # endregion

    # region selection / display

    def on_select(self, _event):
        # only open a tab in the viewer when a single row is selected, so that
        # multi-selecting for Remove/Print doesn't load each tab in turn
        sel = self.tree.selection()
        if len(sel) != 1:
            return
        iid = sel[0]
        if iid.startswith("r-"):
            self._open_search_result(self.results[int(iid[2:])])
        elif iid.startswith("e-"):
            self._open_entry(int(iid[2:]))

    def _open_search_result(self, result):
        self.status.set(f"Loading {result['song_name']}…")
        cached = self.store.get_tab(result["tab_id"])
        if cached and cached["content"]:
            self._display_tab(cached, entry_id=None, transpose=0, capo=cached["capo"])
            self.status.set("Ready")
            return

        def done(tab, err):
            if err or tab is None:
                self.status.set(f"Couldn't load tab: {err or 'not found'}")
                return
            self.store.save_tab(tab)
            self._display_tab(tab, entry_id=None, transpose=0, capo=tab["capo"])
            self.status.set("Ready")
        self._async(lambda: api.fetch_tab_content(result["tab_id"]), done)

    def _open_entry(self, entry_id):
        e = self.store.get_entry(entry_id)
        if not e:
            return
        capo = e["capo_override"] if e["capo_override"] is not None else e["capo"]
        if not e["content"] and not e["custom"]:
            # imported stub - download the content now
            self.status.set("Loading…")

            def done(tab, err):
                if tab:
                    self.store.save_tab(tab)
                    fresh = self.store.get_entry(entry_id)
                    capo2 = fresh["capo_override"] if fresh["capo_override"] is not None else fresh["capo"]
                    self._display_tab(fresh, entry_id, fresh["transpose"], capo2)
                    self.status.set("Ready")
                else:
                    self._display_tab(e, entry_id, e["transpose"], capo)
                    self.status.set(f"Tab unavailable: {err or 'not found'}")
            self._async(lambda: api.fetch_tab_content(e["tab_id"]), done)
            return
        self._display_tab(e, entry_id=entry_id, transpose=e["transpose"], capo=capo)

    def _display_tab(self, tab, entry_id, transpose, capo):
        self.current_tab = tab
        self.current_entry_id = entry_id
        self.transpose = transpose
        self.capo = capo
        self.song_label.config(text=tab.get("song_name", ""))
        self.artist_label.config(text=tab.get("artist_name", ""))
        is_custom = tab.get("custom", 0)
        state = ["!disabled"] if is_custom else ["disabled"]
        self.edit_button.state(state)
        self.push_button.state(state)
        self._refresh_view()

    def _refresh_view(self):
        self.capo_label.config(text=str(self.capo))
        self.transpose_label.config(text=f"{self.transpose:+d}" if self.transpose else "0")
        self.fav_button.config(
            text="♥ Favorited" if (self.current_tab and self.store.is_favorite(self.current_tab["tab_id"]))
            else "♡ Favorite")
        self._render_text()

    def _render_text(self):
        self.text.configure(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        if not self.current_tab:
            self.text.configure(state=tk.DISABLED)
            return
        for line in tabparser.render(self.current_tab.get("content", ""), self.transpose):
            if line["kind"] == "blank":
                self.text.insert(tk.END, "\n")
            elif line["kind"] == "header":
                self.text.insert(tk.END, line["text"] + "\n", "header")
            else:
                if line["chord"]:
                    self.text.insert(tk.END, line["chord"] + "\n", "chord")
                self.text.insert(tk.END, line["lyric"] + "\n")
        self.text.configure(state=tk.DISABLED)

    # endregion

    # region capo / transpose / favorite

    def _persist_entry(self):
        if self.current_entry_id is not None:
            capo_override = self.capo
            self.store.update_entry(self.current_entry_id, transpose=self.transpose, capo=capo_override)

    def change_capo(self, delta):
        if not self.current_tab:
            return
        self.capo = max(0, min(12, self.capo + delta))
        self._persist_entry()
        self._refresh_view()

    def change_transpose(self, delta):
        if not self.current_tab:
            return
        self.transpose = (self.transpose + delta) % 12
        if self.transpose > 6:
            self.transpose -= 12
        self._persist_entry()
        self._refresh_view()

    def reset_transpose(self):
        if not self.current_tab:
            return
        self.transpose = 0
        self._persist_entry()
        self._refresh_view()

    def toggle_favorite(self):
        if not self.current_tab:
            return
        tab_id = self.current_tab["tab_id"]
        if self.store.is_favorite(tab_id):
            self.store.set_favorite(tab_id, False)
        else:
            self.store.set_favorite(tab_id, True, transpose=self.transpose, capo=self.capo)
        self._refresh_view()
        if self.mode == "favorites":
            self.show_favorites()

    # endregion

    # region playlist membership

    def add_to_playlist_dialog(self):
        if not self.current_tab:
            return
        playlists = [p for p in self.store.list_playlists() if p["id"] != FAVORITES_ID]
        win = tk.Toplevel(self.root)
        win.title("Add to playlist")
        win.transient(self.root)
        ttk.Label(win, text="Choose a playlist:").pack(anchor=tk.W, padx=10, pady=(10, 4))
        listbox = tk.Listbox(win, height=8, width=40)
        for p in playlists:
            listbox.insert(tk.END, p["name"])
        listbox.pack(padx=10, fill=tk.BOTH, expand=True)

        def add_new():
            name = simpledialog.askstring("New playlist", "Playlist name:", parent=win)
            if name:
                playlists.append({"id": self.store.create_playlist(name.strip()), "name": name})
                listbox.insert(tk.END, name)

        def confirm():
            sel = listbox.curselection()
            if sel:
                pid = playlists[sel[0]]["id"]
                self.store.add_to_playlist(pid, self.current_tab["tab_id"],
                                           transpose=self.transpose, capo=self.capo)
                self.status.set(f"Added to {playlists[sel[0]]['name']}")
                win.destroy()
        btns = ttk.Frame(win, padding=8)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="New playlist", command=add_new).pack(side=tk.LEFT)
        ttk.Button(btns, text="Add", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(btns, text="Cancel", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    # endregion

    # region create / edit tabs

    def new_tab(self):
        self._tab_editor()

    def edit_current(self):
        if self.current_tab and self.current_tab.get("custom"):
            self._tab_editor(self.current_tab)

    def _tab_editor(self, tab=None):
        win = tk.Toplevel(self.root)
        win.title("Edit tab" if tab else "New tab")
        win.transient(self.root)
        win.geometry("640x560")
        form = ttk.Frame(win, padding=10)
        form.pack(fill=tk.BOTH, expand=True)

        ttk.Label(form, text="Song name:").grid(row=0, column=0, sticky=tk.W)
        song_var = tk.StringVar(value=tab.get("song_name", "") if tab else "")
        ttk.Entry(form, textvariable=song_var, width=50).grid(row=0, column=1, sticky=tk.EW, pady=2)
        ttk.Label(form, text="Artist:").grid(row=1, column=0, sticky=tk.W)
        artist_var = tk.StringVar(value=tab.get("artist_name", "") if tab else "")
        ttk.Entry(form, textvariable=artist_var, width=50).grid(row=1, column=1, sticky=tk.EW, pady=2)
        ttk.Label(form, text="Capo:").grid(row=2, column=0, sticky=tk.W)
        capo_var = tk.IntVar(value=tab.get("capo", 0) if tab else 0)
        ttk.Spinbox(form, from_=0, to=12, textvariable=capo_var, width=5).grid(row=2, column=1, sticky=tk.W, pady=2)

        ttk.Label(form, text="Content (write chords in [brackets], section labels on their own line "
                             "like [Verse]):").grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=(8, 2))
        editor = tk.Text(form, wrap="none", font=tkfont.nametofont("TkFixedFont"), height=18)
        editor.grid(row=4, column=0, columnspan=2, sticky=tk.NSEW)
        if tab:
            editor.insert("1.0", tabparser.to_editable(tab.get("content", "")))
        form.rowconfigure(4, weight=1)
        form.columnconfigure(1, weight=1)

        def save():
            song = song_var.get().strip()
            if not song:
                messagebox.showwarning("Missing info", "Song name is required", parent=win)
                return
            content = tabparser.to_internal(editor.get("1.0", tk.END).rstrip("\n"))
            if tab:
                self.store.update_custom_tab(tab["tab_id"], song, artist_var.get().strip(),
                                             content, capo_var.get())
                refreshed = self.store.get_tab(tab["tab_id"])
                self._display_tab(refreshed, self.current_entry_id, self.transpose, self.capo)
            else:
                tab_id = self.store.create_custom_tab(song, artist_var.get().strip(),
                                                      content, capo_var.get())
                self.store.set_favorite(tab_id, True)
                self.show_favorites()
                self.status.set(f"Created '{song}' (added to Favorites)")
            win.destroy()
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text="Save", command=save).pack(side=tk.RIGHT)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    # endregion

    # region publish to web

    GENRES = [("Rock", "rock"), ("Pop", "pop"), ("Folk", "folk"), ("Country", "country"),
              ("Blues", "blues"), ("Jazz", "jazz"), ("Metal", "metal"),
              ("Classical", "classical"), ("Electronic", "electronic"), ("Hip Hop", "hip hop"),
              ("R&B Funk & Soul", "r&b funk & soul"), ("Reggae & Ska", "reggae & ska"),
              ("Religious", "religious music"), ("Soundtrack", "soundtrack"),
              ("New Age", "new age"), ("Disco", "disco"), ("Darkwave", "darkwave"),
              ("Comedy", "comedy"), ("Experimental", "experimental"), ("World", "world music")]
    TUNINGS = [("Standard", "E A D G B E"), ("Drop D", "D A D G B E"),
               ("Celtic", "D A D G A D"), ("Open G", "D G D G B D"),
               ("Open D", "D A D F# A D"), ("Half Step Down", "D# G# C# F# A# D#"),
               ("Double Drop D", "D A D G B D"), ("Open C", "C G C G C E")]
    DIFFICULTIES = ["novice", "intermediate", "advanced"]

    def push_current(self):
        tab = self.current_tab
        if not tab or not tab.get("custom"):
            return
        if not (tab.get("song_name") and tab.get("artist_name")):
            messagebox.showwarning("Missing info",
                                   "A song name and artist name are required to publish.",
                                   parent=self.root)
            return

        win = tk.Toplevel(self.root)
        win.title("Push to Web")
        win.transient(self.root)
        win.grab_set()
        frm = ttk.Frame(win, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frm, text=f"Publish “{tab['song_name']}” by {tab['artist_name']}",
                  font=("TkDefaultFont", 11, "bold")).grid(row=0, column=0, columnspan=2,
                                                           sticky=tk.W, pady=(0, 8))

        ttk.Label(frm, text="Genre:").grid(row=1, column=0, sticky=tk.W, pady=3)
        genre = tk.StringVar(value=self.GENRES[0][0])
        ttk.Combobox(frm, textvariable=genre, values=[g[0] for g in self.GENRES],
                     state="readonly", width=22).grid(row=1, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="Difficulty:").grid(row=2, column=0, sticky=tk.W, pady=3)
        difficulty = tk.StringVar(value="novice")
        ttk.Combobox(frm, textvariable=difficulty, values=self.DIFFICULTIES,
                     state="readonly", width=22).grid(row=2, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="Tuning:").grid(row=3, column=0, sticky=tk.W, pady=3)
        tuning = tk.StringVar(value=self.TUNINGS[0][0])
        ttk.Combobox(frm, textvariable=tuning, values=[t[0] for t in self.TUNINGS],
                     state="readonly", width=22).grid(row=3, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="Version note:").grid(row=4, column=0, sticky=tk.W, pady=3)
        note = tk.StringVar()
        ttk.Entry(frm, textvariable=note, width=24).grid(row=4, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="This submits the tab to the public TabsLite server for "
                            "moderation. It cannot be undone from here.",
                  wraplength=320, foreground="#777777").grid(row=5, column=0, columnspan=2,
                                                            sticky=tk.W, pady=(8, 0))

        def confirm():
            genre_value = dict(self.GENRES)[genre.get()]
            tuning_value = dict(self.TUNINGS)[tuning.get()]
            win.destroy()
            if not messagebox.askyesno("Publish tab",
                                       "Submit this tab to the public server now?",
                                       parent=self.root):
                return
            self.status.set("Publishing…")

            def work():
                return api.publish_tab(
                    tab["song_name"], tab["artist_name"], tab.get("content", ""),
                    genre=genre_value, difficulty=difficulty.get(),
                    tuning=tuning_value, capo=self.capo, version_description=note.get().strip())

            def done(tab_id, err):
                if err:
                    self.status.set("Publish failed")
                    messagebox.showerror("Publish failed", str(err), parent=self.root)
                    return
                self.status.set(f"Published as {tab_id} (pending moderation)")
                messagebox.showinfo("Published",
                                    "Your tab was submitted to the public server and is "
                                    "pending moderation before it appears in search.\n\n"
                                    f"Server tab id: {tab_id}", parent=self.root)
            self._async(work, done)

        bar = ttk.Frame(win, padding=8)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text="Publish", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    # endregion

    # region PDF / JSON export

    def _ask_pdf_options(self):
        win = tk.Toplevel(self.root)
        win.title("PDF options")
        win.transient(self.root)
        win.grab_set()
        frm = ttk.Frame(win, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frm, text="Orientation:").grid(row=0, column=0, sticky=tk.W, pady=3)
        orient = tk.StringVar(value="portrait")
        ttk.Combobox(frm, textvariable=orient, values=["portrait", "landscape"],
                     state="readonly", width=12).grid(row=0, column=1, pady=3)
        ttk.Label(frm, text="Font size:").grid(row=1, column=0, sticky=tk.W, pady=3)
        size = tk.IntVar(value=9)
        size_box = ttk.Spinbox(frm, from_=6, to=16, textvariable=size, width=5)
        size_box.grid(row=1, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="Columns per page:").grid(row=2, column=0, sticky=tk.W, pady=3)
        cols = tk.IntVar(value=1)
        cols_box = ttk.Spinbox(frm, from_=1, to=4, textvariable=cols, width=5)
        cols_box.grid(row=2, column=1, sticky=tk.W, pady=3)

        autofit = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="Autofit font & columns to page",
                        variable=autofit, command=lambda: toggle_autofit()).grid(
                            row=3, column=0, columnspan=2, sticky=tk.W, pady=(8, 2))

        ttk.Label(frm, text="Autofit min font:").grid(row=4, column=0, sticky=tk.W, pady=3)
        af_min = tk.IntVar(value=pdf._AUTOFIT_MIN)
        af_min_box = ttk.Spinbox(frm, from_=4, to=16, textvariable=af_min, width=5)
        af_min_box.grid(row=4, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="Autofit max font:").grid(row=5, column=0, sticky=tk.W, pady=3)
        af_max = tk.IntVar(value=pdf._AUTOFIT_MAX)
        af_max_box = ttk.Spinbox(frm, from_=4, to=16, textvariable=af_max, width=5)
        af_max_box.grid(row=5, column=1, sticky=tk.W, pady=3)
        ttk.Label(frm, text="Autofit max columns:").grid(row=6, column=0, sticky=tk.W, pady=3)
        af_cols = tk.IntVar(value=pdf._AUTOFIT_MAX_COLS)
        af_cols_box = ttk.Spinbox(frm, from_=1, to=4, textvariable=af_cols, width=5)
        af_cols_box.grid(row=6, column=1, sticky=tk.W, pady=3)

        def toggle_autofit():
            on = autofit.get()
            for box in (size_box, cols_box):
                box.config(state="disabled" if on else "normal")
            for box in (af_min_box, af_max_box, af_cols_box):
                box.config(state="normal" if on else "disabled")
        toggle_autofit()  # autofit fields start disabled (autofit off by default)

        result = {}

        def ok():
            result.update(orientation=orient.get(), font_size=size.get(),
                          columns=cols.get(), autofit=autofit.get(),
                          autofit_min=af_min.get(), autofit_max=af_max.get(),
                          autofit_max_cols=af_cols.get())
            win.destroy()
        bar = ttk.Frame(win, padding=8)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text="Export", command=ok).pack(side=tk.RIGHT)
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side=tk.RIGHT, padx=4)
        self.root.wait_window(win)
        return result or None

    def _effective_tab(self, tab, transpose, capo):
        out = dict(tab)
        out["transpose"] = transpose
        out["capo"] = capo
        return out

    def _export_tabs_pdf(self, tabs, default_name):
        """Shared PDF export: ask options, pick a path, write, report."""
        if not tabs:
            self.status.set("Nothing to export")
            return
        opts = self._ask_pdf_options()
        if not opts:
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf",
                                            initialfile=f"{default_name}.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        pdf.export(tabs, path, **opts)
        missing = sum(1 for t in tabs if not t.get("content"))
        msg = f"Exported {len(tabs)} tab(s) to {path}"
        if missing:
            msg += f" — {missing} not downloaded yet; open them first for full content"
        self.status.set(msg)

    def export_current_pdf(self):
        if not self.current_tab:
            return
        tab = self._effective_tab(self.current_tab, self.transpose, self.capo)
        self._export_tabs_pdf([tab], self.current_tab.get("song_name", "tab"))

    def _playlist_tabs(self, playlist_id):
        entries = self.store.list_entries(playlist_id)
        if playlist_id == FAVORITES_ID:
            entries = self._sorted_for_favorites(entries)
        tabs = []
        for e in entries:
            capo = e["capo_override"] if e["capo_override"] is not None else e["capo"]
            tabs.append(self._effective_tab(e, e["transpose"], capo))
        return tabs

    def export_playlist_pdf(self, playlist_id):
        self._export_tabs_pdf(self._playlist_tabs(playlist_id), "playlist")

    def export_playlist_json(self, playlist_id):
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            filetypes=[("JSON", "*.json")])
        if not path:
            return
        self.store.export_playlist_to_file(playlist_id, path)
        self.status.set(f"Saved {path}")

    def export_selected_playlist_json(self):
        pid = self._selected_playlist_id()
        if pid is None:
            self.status.set("Select a playlist first")
            return
        self.export_playlist_json(pid)

    def import_playlist_json(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            summary = self.store.import_from_file(path)
        except Exception as ex:  # noqa: BLE001
            messagebox.showerror("Import failed", str(ex), parent=self.root)
            return
        self.show_playlists()
        self.status.set(f"Imported {summary['added']} tab(s) into "
                        f"{summary['playlists']} playlist(s)")
        self._download_empty_tabs()

    def _download_empty_tabs(self):
        """Fetch content for imported tab stubs in the background."""
        if getattr(self, "_downloading", False):
            return
        ids = self.store.list_empty_tab_ids()
        if not ids:
            return
        self._downloading = True
        total = len(ids)

        def work():
            fetched = []
            for i, tab_id in enumerate(ids):
                try:
                    tab = api.fetch_tab_content(tab_id)
                    if tab:
                        fetched.append(tab)
                except Exception:  # noqa: BLE001 - skip unavailable tabs
                    pass
                self.root.after(0, lambda i=i: self.status.set(f"Downloading tabs… {i + 1}/{total}"))
            return fetched

        def done(fetched, err):
            self._downloading = False
            for tab in fetched or []:
                self.store.save_tab(tab)
            self.status.set(f"Downloaded {len(fetched or [])} of {total} tab(s)")
            if self.mode == "favorites":
                self.show_favorites()
            elif self.mode == "playlists":
                self.show_playlists()
        self._async(work, done)

    # endregion


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
