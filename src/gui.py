import os
import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tkinter import filedialog, messagebox, ttk

import pycountry

from src.constants import (
    DEFAULT_OUTPUT_FORMAT,
    DEFAULT_SOURCE_LANG,
    DEFAULT_TARGET_LANG,
    OUTPUT_FORMATS,
    PROVIDERS,
    QUEUE_STATUS_DONE,
    QUEUE_STATUS_ERROR,
    QUEUE_STATUS_PENDING,
    QUEUE_STATUS_RUNNING,
    SPECIAL_TRACK_KEYWORDS,
    VIDEO_EXTENSIONS,
)
from src.models import TranslationContext
from src.extractor import check_ffmpeg, list_subtitle_streams
from src.log import LOG_FILE, setup_logging
from src.queue_manager import QueueEntry, QueueManager

_STATUS_ICONS = {QUEUE_STATUS_PENDING: "⏳", QUEUE_STATUS_RUNNING: "▶", QUEUE_STATUS_DONE: "✓", QUEUE_STATUS_ERROR: "✗"}
_STATUS_COLORS = {
    QUEUE_STATUS_DONE: "green",
    QUEUE_STATUS_ERROR: "red",
    QUEUE_STATUS_RUNNING: "blue",
    QUEUE_STATUS_PENDING: "",
}

# (display_label, alpha_2) sorted by language name
_LANGUAGES: list[tuple[str, str]] = sorted(
    (f"{lang.name} ({lang.alpha_2})", lang.alpha_2) for lang in pycountry.languages if hasattr(lang, "alpha_2")
)
_LANG_LABELS = [label for label, _ in _LANGUAGES]
_LANG_BY_LABEL = {label: code for label, code in _LANGUAGES}
_LANG_BY_CODE = {code: label for label, code in _LANGUAGES}


def _alpha2_to_alpha3(code: str) -> str:
    lang = pycountry.languages.get(alpha_2=code)
    return lang.alpha_3 if lang and hasattr(lang, "alpha_3") else code


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("SubSet — Queue Manager")
        self.geometry("900x520")
        self.minsize(600, 400)

        self._manager = QueueManager()
        self._msg_queue: Queue = Queue()
        self._context = TranslationContext()
        self._file_progress: dict[str, float] = {}

        self._build_ui()
        self._poll()

    def _build_ui(self) -> None:
        toolbar = ttk.Frame(self, padding=4)
        toolbar.pack(fill=tk.X)

        ttk.Button(toolbar, text="Add Directory", command=self._add_directory).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Remove Selected", command=self._remove_selected).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Context", command=self._edit_context).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        ttk.Label(toolbar, text="Lang:").pack(side=tk.LEFT)
        self._lang_var = tk.StringVar(value=_LANG_BY_CODE.get(DEFAULT_TARGET_LANG, _LANG_LABELS[0]))
        self._lang_combo = ttk.Combobox(
            toolbar,
            textvariable=self._lang_var,
            values=_LANG_LABELS,
            width=24,
        )
        self._lang_combo.pack(side=tk.LEFT, padx=2)
        self._lang_combo.bind("<KeyRelease>", self._on_lang_key)
        self._lang_combo.bind("<<ComboboxSelected>>", self._on_lang_selected)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        ttk.Label(toolbar, text="Src:").pack(side=tk.LEFT)
        self._src_lang_var = tk.StringVar(value=_LANG_BY_CODE.get(DEFAULT_SOURCE_LANG, _LANG_LABELS[0]))
        self._src_lang_combo = ttk.Combobox(
            toolbar,
            textvariable=self._src_lang_var,
            values=_LANG_LABELS,
            width=24,
        )
        self._src_lang_combo.pack(side=tk.LEFT, padx=2)
        self._src_lang_combo.bind("<KeyRelease>", self._on_src_lang_key)
        self._src_lang_combo.bind("<<ComboboxSelected>>", self._on_src_lang_selected)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        ttk.Label(toolbar, text="Format:").pack(side=tk.LEFT)
        self._format_var = tk.StringVar(value=DEFAULT_OUTPUT_FORMAT)
        ttk.Combobox(
            toolbar,
            textvariable=self._format_var,
            values=OUTPUT_FORMATS,
            state="readonly",
            width=6,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        self._skip_if_exists_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Skip if target lang in container", variable=self._skip_if_exists_var).pack(
            side=tk.LEFT, padx=2
        )
        self._skip_special_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="Skip SDH/HI/commentary tracks", variable=self._skip_special_var).pack(
            side=tk.LEFT, padx=2
        )
        self._remux_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Remux into container", variable=self._remux_var).pack(side=tk.LEFT, padx=2)
        self._keep_source_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Keep source SRT", variable=self._keep_source_var).pack(side=tk.LEFT, padx=2)
        self._quality_pass_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Quality pass", variable=self._quality_pass_var).pack(side=tk.LEFT, padx=2)

        list_frame = ttk.LabelFrame(self, text="Queue", padding=4)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        sb = ttk.Scrollbar(list_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree = ttk.Treeview(
            list_frame,
            columns=("check", "subs", "info"),
            show="headings",
            selectmode="extended",
            yscrollcommand=sb.set,
        )
        self._tree.heading("check", text="☑", command=self._toggle_all)
        self._tree.heading("subs", text="Subs")
        self._tree.heading("info", text="")
        self._tree.column("check", width=30, minwidth=30, stretch=False, anchor=tk.CENTER)
        self._tree.column("subs", width=40, minwidth=40, stretch=False, anchor=tk.CENTER)
        self._tree.column("info", stretch=True)
        self._tree.tag_configure("done", background="#d4edda", foreground="#155724")
        self._tree.tag_configure("error", foreground="red")
        self._tree.tag_configure("running", foreground="blue")
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.bind("<ButtonRelease-1>", self._on_tree_click)
        self._tree.bind("<Double-1>", self._on_tree_double_click)
        sb.config(command=self._tree.yview)

        bottom = ttk.Frame(self, padding=4)
        bottom.pack(fill=tk.X)

        ttk.Button(bottom, text="Load Queue", command=self._load_queue).pack(side=tk.LEFT, padx=2)
        ttk.Button(bottom, text="Save Queue", command=self._save_queue).pack(side=tk.LEFT, padx=2)
        ttk.Button(bottom, text="Open Log", command=self._open_log).pack(side=tk.LEFT, padx=2)
        self._start_btn = ttk.Button(bottom, text="Start Translation", command=self._start)
        self._start_btn.pack(side=tk.RIGHT, padx=2)

        prog_frame = ttk.Frame(self, padding=(8, 0, 8, 6))
        prog_frame.pack(fill=tk.X)
        self._progress_var = tk.DoubleVar()
        ttk.Progressbar(prog_frame, variable=self._progress_var, maximum=100).pack(fill=tk.X)
        self._status_var = tk.StringVar(value="Ready")
        ttk.Label(prog_frame, textvariable=self._status_var).pack(anchor=tk.W)

    def _on_lang_key(self, event: tk.Event) -> None:
        if event.keysym in ("Return", "Escape", "Tab", "Down", "Up", "Left", "Right"):
            return
        typed = self._lang_var.get().lower()
        filtered = [label for label in _LANG_LABELS if typed in label.lower()]
        self._lang_combo["values"] = filtered or _LANG_LABELS
        if filtered:
            self._lang_combo.event_generate("<Down>")

    def _on_lang_selected(self, _event: tk.Event) -> None:
        self._lang_combo["values"] = _LANG_LABELS

    def _on_src_lang_key(self, event: tk.Event) -> None:
        if event.keysym in ("Return", "Escape", "Tab", "Down", "Up", "Left", "Right"):
            return
        typed = self._src_lang_var.get().lower()
        filtered = [label for label in _LANG_LABELS if typed in label.lower()]
        self._src_lang_combo["values"] = filtered or _LANG_LABELS
        if filtered:
            self._src_lang_combo.event_generate("<Down>")

    def _on_src_lang_selected(self, _event: tk.Event) -> None:
        self._src_lang_combo["values"] = _LANG_LABELS

    @staticmethod
    def _stream_signature(streams: list[dict]) -> tuple:
        return tuple(
            (
                s["index"],
                s.get("codec_name", ""),
                s.get("tags", {}).get("language", ""),
                s.get("tags", {}).get("title", ""),
            )
            for s in streams
        )

    def _select_stream_dialog(self, video_path: str, streams: list[dict]) -> tuple[int | None, bool]:
        """Modal dialog to pick a subtitle stream index. Returns (stream index or None to skip, apply_to_all)."""
        result: list[tuple[int | None, bool]] = [(None, False)]

        dlg = tk.Toplevel(self)
        dlg.title("Select Subtitle Track")
        dlg.resizable(False, False)
        dlg.grab_set()

        ttk.Label(dlg, text=Path(video_path).name, font=("Consolas", 9, "bold"), padding=(8, 8, 8, 2)).pack(anchor=tk.W)
        ttk.Label(dlg, text="Multiple subtitle tracks found. Choose one:", padding=(8, 0, 8, 4)).pack(anchor=tk.W)

        var = tk.IntVar(value=streams[0]["index"])
        for s in streams:
            idx = s["index"]
            lang = s.get("tags", {}).get("language", "")
            title = s.get("tags", {}).get("title", "")
            codec = s.get("codec_name", "")
            label = f"[{idx}] {codec}"
            if lang:
                label += f"  {lang}"
            if title:
                label += f"  — {title}"
            ttk.Radiobutton(dlg, text=label, variable=var, value=idx, padding=(8, 2)).pack(anchor=tk.W)

        apply_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            dlg, text="Use this selection for all files with the same tracks", variable=apply_var, padding=(8, 4)
        ).pack(anchor=tk.W)

        btn_frame = ttk.Frame(dlg, padding=8)
        btn_frame.pack(fill=tk.X)

        def on_ok() -> None:
            result[0] = (var.get(), apply_var.get())
            dlg.destroy()

        def on_skip() -> None:
            result[0] = (None, apply_var.get())
            dlg.destroy()

        ttk.Button(btn_frame, text="OK", command=on_ok).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_frame, text="Skip File", command=on_skip).pack(side=tk.LEFT)

        dlg.wait_window()
        return result[0]

    @staticmethod
    def _make_progress_bar(fraction: float, width: int = 14) -> str:
        filled = round(fraction * width)
        return f"[{'█' * filled}{'░' * (width - filled)}] {fraction:.0%}"

    def _make_info(self, entry: QueueEntry) -> str:
        icon = _STATUS_ICONS.get(entry.status, "?")
        in_path = Path(entry.input_file)
        out_path = Path(entry.output_file)
        out_display = f"...\\{out_path.name}" if out_path.parent == in_path.parent else str(out_path)

        if entry.status == QUEUE_STATUS_RUNNING:
            frac = self._file_progress.get(entry.input_file, 0.0)
            bar = self._make_progress_bar(frac)
            info = f"{icon}  {bar}  {in_path.name}  →  {out_display}"
        else:
            info = f"{icon}  {in_path.name}  →  {out_display}"

        if not entry.context.is_empty():
            context_label = entry.context.title or entry.context.episode or entry.context.genre or "context"
            info += f"  [{context_label}]"
        if entry.quality_pass:
            info += "  [QA]"
        return info

    def _update_entry_row(self, entry: QueueEntry) -> None:
        try:
            i = self._manager.entries.index(entry)
        except ValueError:
            return
        iid = str(i)
        if self._tree.exists(iid):
            self._tree.set(iid, "info", self._make_info(entry))

    def _refresh(self) -> None:
        selected = set(self._tree.selection())
        self._tree.delete(*self._tree.get_children())
        for i, entry in enumerate(self._manager.entries):
            check = "☑" if entry.enabled else "☐"
            out_path = Path(entry.output_file)
            subs = "✓" if out_path.exists() else ""
            tag = entry.status if entry.status in _STATUS_COLORS and _STATUS_COLORS[entry.status] else ""
            self._tree.insert(
                "", tk.END, iid=str(i), values=(check, subs, self._make_info(entry)), tags=(tag,) if tag else ()
            )
        for iid in selected:
            if self._tree.exists(iid):
                self._tree.selection_add(iid)

    def _open_log(self) -> None:
        import os

        os.startfile(LOG_FILE)

    def _on_tree_double_click(self, event: tk.Event) -> None:
        item = self._tree.identify_row(event.y)
        if not item:
            return
        entry = self._manager.entries[int(item)]
        if entry.status != "error" or not entry.error:
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"Error — {Path(entry.input_file).name}")
        dlg.geometry("700x300")
        dlg.grab_set()
        txt = tk.Text(dlg, wrap=tk.WORD, font=("Consolas", 9), padx=8, pady=8)
        txt.insert(tk.END, entry.error)
        txt.config(state=tk.DISABLED)
        txt.pack(fill=tk.BOTH, expand=True)
        ttk.Label(dlg, text=str(LOG_FILE), foreground="grey", padding=(8, 2)).pack(anchor=tk.W)
        ttk.Button(dlg, text="OK", command=dlg.destroy).pack(pady=6)

    def _on_tree_click(self, event: tk.Event) -> None:
        col = self._tree.identify_column(event.x)
        item = self._tree.identify_row(event.y)
        if col == "#1" and item:
            entry = self._manager.entries[int(item)]
            entry.enabled = not entry.enabled
            self._tree.set(item, "check", "☑" if entry.enabled else "☐")

    def _edit_context(self) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Translation Context")
        dlg.geometry("620x620")
        dlg.minsize(520, 480)
        dlg.grab_set()

        frame = ttk.Frame(dlg, padding=8)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)

        one_line_fields = [
            ("Title", "title"),
            ("Type", "content_type"),
            ("Genre", "genre"),
            ("Episode", "episode"),
        ]
        vars_by_field: dict[str, tk.StringVar] = {}
        for row, (label, field) in enumerate(one_line_fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, padx=(0, 6), pady=2)
            var = tk.StringVar(value=getattr(self._context, field))
            vars_by_field[field] = var
            ttk.Entry(frame, textvariable=var).grid(row=row, column=1, sticky=tk.EW, pady=2)

        text_fields = [
            ("Synopsis", "synopsis", 5),
            ("Notes", "notes", 5),
            ("Glossary", "glossary", 7),
        ]
        text_boxes: dict[str, tk.Text] = {}
        row = len(one_line_fields)
        for label, field, height in text_fields:
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.NW, padx=(0, 6), pady=(8, 2))
            box = tk.Text(frame, height=height, wrap=tk.WORD)
            box.insert("1.0", getattr(self._context, field))
            box.grid(row=row, column=1, sticky=tk.NSEW, pady=(8, 2))
            frame.rowconfigure(row, weight=1)
            text_boxes[field] = box
            row += 1

        apply_existing = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            frame,
            text="Apply to existing queue entries",
            variable=apply_existing,
        ).grid(row=row, column=1, sticky=tk.W, pady=(8, 2))
        row += 1

        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=0, columnspan=2, sticky=tk.E, pady=(8, 0))

        def read_context() -> TranslationContext:
            return TranslationContext(
                title=vars_by_field["title"].get().strip(),
                content_type=vars_by_field["content_type"].get().strip(),
                genre=vars_by_field["genre"].get().strip(),
                episode=vars_by_field["episode"].get().strip(),
                synopsis=text_boxes["synopsis"].get("1.0", tk.END).strip(),
                notes=text_boxes["notes"].get("1.0", tk.END).strip(),
                glossary=text_boxes["glossary"].get("1.0", tk.END).strip(),
            )

        def on_ok() -> None:
            self._context = read_context()
            if apply_existing.get():
                for entry in self._manager.entries:
                    entry.context = self._context
            self._refresh()
            self._status_var.set("Context updated")
            dlg.destroy()

        ttk.Button(buttons, text="Cancel", command=dlg.destroy).pack(side=tk.RIGHT, padx=4)
        ttk.Button(buttons, text="OK", command=on_ok).pack(side=tk.RIGHT)

    def _toggle_all(self) -> None:
        if not self._manager.entries:
            return
        target = not all(e.enabled for e in self._manager.entries)
        for entry in self._manager.entries:
            entry.enabled = target
        self._refresh()

    def _add_directory(self) -> None:
        directory = filedialog.askdirectory(title="Select directory containing subtitle or video files")
        if not directory:
            return
        lang = _LANG_BY_LABEL.get(self._lang_var.get(), "ja")
        fmt = self._format_var.get() or DEFAULT_OUTPUT_FORMAT
        src_lang = _LANG_BY_LABEL.get(self._src_lang_var.get(), DEFAULT_SOURCE_LANG)
        added = self._manager.add_directory(
            directory,
            target_lang=lang,
            source_lang=src_lang,
            output_format=fmt,
            context=self._context,
            quality_pass=self._quality_pass_var.get(),
        )

        video_entries = [e for e in added if e.source_type == "video"]
        if video_entries:
            try:
                check_ffmpeg()
            except RuntimeError as exc:
                messagebox.showerror("ffmpeg not found", str(exc))
                for entry in video_entries:
                    self._manager.remove_by_index(self._manager.entries.index(entry))
                self._refresh()
                return

        src_iso = _alpha2_to_alpha3(src_lang)

        to_remove: list[int] = []
        stream_cache: dict[tuple, int | None] = {}
        for entry in added:
            if entry.source_type != "video":
                continue
            streams = list_subtitle_streams(entry.input_file)
            if self._skip_if_exists_var.get():
                iso = _alpha2_to_alpha3(entry.target_lang)
                if any(s.get("tags", {}).get("language", "") in (entry.target_lang, iso) for s in streams):
                    to_remove.append(self._manager.entries.index(entry))
                    continue
            if len(streams) <= 1:
                if streams:
                    entry.subtitle_stream = streams[0]["index"]
                continue
            matching = [s for s in streams if s.get("tags", {}).get("language", "") in (src_lang, src_iso)]
            if matching:
                if self._skip_special_var.get():
                    clean = [
                        s
                        for s in matching
                        if not any(kw in s.get("tags", {}).get("title", "").lower() for kw in SPECIAL_TRACK_KEYWORDS)
                    ]
                    matching = clean or matching
                entry.subtitle_stream = matching[0]["index"]
                continue
            sig = self._stream_signature(streams)
            if sig in stream_cache:
                chosen = stream_cache[sig]
            else:
                chosen, apply_all = self._select_stream_dialog(entry.input_file, streams)
                if apply_all:
                    stream_cache[sig] = chosen
            if chosen is None:
                to_remove.append(self._manager.entries.index(entry))
            else:
                entry.subtitle_stream = chosen

        for idx in reversed(to_remove):
            self._manager.remove_by_index(idx)

        self._refresh()
        final_added = len(added) - len(to_remove)
        if final_added:
            self._status_var.set(f"Added {final_added} file(s) from {directory}")
        else:
            has_eligible = any(p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS for p in Path(directory).rglob("*"))
            if has_eligible:
                messagebox.showinfo(
                    "Already in queue", f"All video files from:\n{directory}\nare already in the queue."
                )
                self._status_var.set("Files already in queue")
            else:
                messagebox.showwarning("No files found", f"No .srt or video files found in:\n{directory}")
                self._status_var.set("No files found")

    def _remove_selected(self) -> None:
        for iid in reversed(sorted(self._tree.selection(), key=int)):
            self._manager.remove_by_index(int(iid))
        self._refresh()

    def _load_queue(self) -> None:
        path = filedialog.askopenfilename(title="Load queue", filetypes=[("JSON", "*.json"), ("All", "*.*")])
        if not path:
            return
        self._manager.queue_file = Path(path)
        self._manager.load()
        contexts = [entry.context for entry in self._manager.entries if not entry.context.is_empty()]
        if contexts:
            self._context = contexts[0]
        self._refresh()
        self._status_var.set(f"Loaded {len(self._manager.entries)} entries")

    def _save_queue(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save queue", defaultextension=".json", filetypes=[("JSON", "*.json"), ("All", "*.*")]
        )
        if not path:
            return
        self._manager.queue_file = Path(path)
        self._manager.save()
        self._status_var.set(f"Saved to {path}")

    def _start(self) -> None:
        if not self._manager.pending():
            messagebox.showinfo("Nothing to do", "No pending files in queue.")
            return
        from dotenv import load_dotenv

        load_dotenv()
        provider = os.getenv("TRANSLATOR_PROVIDER", "openai")
        if provider not in PROVIDERS:
            messagebox.showerror(
                "Unknown provider", f"TRANSLATOR_PROVIDER='{provider}' is not valid.\nValid: {', '.join(PROVIDERS)}"
            )
            return
        api_key_env = PROVIDERS[provider][0]
        if not os.getenv(api_key_env):
            messagebox.showerror(
                "API key not set", f"${api_key_env} is not set.\n\nAdd it to your .env file or environment and restart."
            )
            return
        self._start_btn.state(["disabled"])
        self._progress_var.set(0)

        def run() -> None:
            def on_progress(entry: QueueEntry, done: int, total: int) -> None:
                self._msg_queue.put(("progress", entry, done, total))

            def on_sub_progress(entry: QueueEntry, file_idx: int, file_total: int, done: int, total: int) -> None:
                self._msg_queue.put(("sub_progress", entry, done, total, file_idx, file_total))

            self._manager.run(
                on_progress=on_progress,
                on_sub_progress=on_sub_progress,
                remux=self._remux_var.get(),
                keep_source=self._keep_source_var.get(),
                quality_pass=self._quality_pass_var.get(),
            )
            self._msg_queue.put(("done", None, len(self._manager.entries), len(self._manager.entries)))

        threading.Thread(target=run, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                msg = self._msg_queue.get_nowait()
                kind = msg[0]
                if kind == "sub_progress":
                    _, entry, done, total, file_idx, file_total = msg
                    self._file_progress[entry.input_file] = done / total if total else 0.0
                    if file_total > 0 and total > 0:
                        self._progress_var.set((file_idx + done / total) / file_total * 100)
                    self._update_entry_row(entry)
                else:
                    _, entry, done, total = msg
                    if kind == "progress":
                        if entry and entry.status == QUEUE_STATUS_RUNNING:
                            self._file_progress[entry.input_file] = 0.0
                        self._progress_var.set(done / total * 100 if total else 0)
                        self._status_var.set(f"[{done}/{total}] {entry.input_file}" if entry else "")
                        self._refresh()
                    elif kind == "done":
                        self._file_progress.clear()
                        self._progress_var.set(100)
                        self._status_var.set(f"Done — {done} file(s) translated.")
                        self._start_btn.state(["!disabled"])
                        self._refresh()
        except Empty:
            pass
        self.after(100, self._poll)


def run_gui() -> None:
    setup_logging()
    App().mainloop()
