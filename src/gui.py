import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tkinter import filedialog, messagebox, ttk

import pycountry

from src.constants import OUTPUT_FORMATS
from src.extractor import check_ffmpeg, list_subtitle_streams
from src.queue_manager import QueueEntry, QueueManager

_STATUS_ICONS = {"pending": "⏳", "running": "▶", "done": "✓", "error": "✗"}
_STATUS_COLORS = {"done": "green", "error": "red", "running": "blue", "pending": ""}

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

        self._build_ui()
        self._poll()

    def _build_ui(self) -> None:
        toolbar = ttk.Frame(self, padding=4)
        toolbar.pack(fill=tk.X)

        ttk.Button(toolbar, text="Add Directory", command=self._add_directory).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Remove Selected", command=self._remove_selected).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        ttk.Label(toolbar, text="Lang:").pack(side=tk.LEFT)
        self._lang_var = tk.StringVar(value=_LANG_BY_CODE.get("ja", _LANG_LABELS[0]))
        ttk.Combobox(
            toolbar,
            textvariable=self._lang_var,
            values=_LANG_LABELS,
            state="readonly",
            width=24,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        ttk.Label(toolbar, text="Format:").pack(side=tk.LEFT)
        self._format_var = tk.StringVar(value=OUTPUT_FORMATS[0])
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

        list_frame = ttk.LabelFrame(self, text="Queue", padding=4)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        sb = ttk.Scrollbar(list_frame)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._listbox = tk.Listbox(list_frame, yscrollcommand=sb.set, selectmode=tk.EXTENDED, font=("Consolas", 9))
        self._listbox.pack(fill=tk.BOTH, expand=True)
        sb.config(command=self._listbox.yview)

        bottom = ttk.Frame(self, padding=4)
        bottom.pack(fill=tk.X)

        ttk.Button(bottom, text="Load Queue", command=self._load_queue).pack(side=tk.LEFT, padx=2)
        ttk.Button(bottom, text="Save Queue", command=self._save_queue).pack(side=tk.LEFT, padx=2)
        self._start_btn = ttk.Button(bottom, text="Start Translation", command=self._start)
        self._start_btn.pack(side=tk.RIGHT, padx=2)

        prog_frame = ttk.Frame(self, padding=(8, 0, 8, 6))
        prog_frame.pack(fill=tk.X)
        self._progress_var = tk.DoubleVar()
        ttk.Progressbar(prog_frame, variable=self._progress_var, maximum=100).pack(fill=tk.X)
        self._status_var = tk.StringVar(value="Ready")
        ttk.Label(prog_frame, textvariable=self._status_var).pack(anchor=tk.W)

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

    def _refresh(self) -> None:
        self._listbox.delete(0, tk.END)
        for entry in self._manager.entries:
            icon = _STATUS_ICONS.get(entry.status, "?")
            self._listbox.insert(tk.END, f"{icon}  {entry.input_file}  →  {entry.output_file}")
            color = _STATUS_COLORS.get(entry.status, "")
            if color:
                self._listbox.itemconfig(tk.END, fg=color)

    def _add_directory(self) -> None:
        directory = filedialog.askdirectory(title="Select directory containing subtitle or video files")
        if not directory:
            return
        lang = _LANG_BY_LABEL.get(self._lang_var.get(), "ja")
        fmt = self._format_var.get() or OUTPUT_FORMATS[0]
        added = self._manager.add_directory(directory, target_lang=lang, output_format=fmt)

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
            messagebox.showwarning("No files found", f"No .srt or video files found in:\n{directory}")
            self._status_var.set("No files found")

    def _remove_selected(self) -> None:
        for index in reversed(self._listbox.curselection()):
            self._manager.remove_by_index(index)
        self._refresh()

    def _load_queue(self) -> None:
        path = filedialog.askopenfilename(title="Load queue", filetypes=[("JSON", "*.json"), ("All", "*.*")])
        if not path:
            return
        self._manager.queue_file = Path(path)
        self._manager.load()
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
        self._start_btn.state(["disabled"])
        self._progress_var.set(0)

        def run() -> None:
            def on_progress(entry: QueueEntry, done: int, total: int) -> None:
                self._msg_queue.put(("progress", entry, done, total))

            self._manager.run(on_progress=on_progress)
            self._msg_queue.put(("done", None, len(self._manager.entries), len(self._manager.entries)))

        threading.Thread(target=run, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                msg = self._msg_queue.get_nowait()
                kind, entry, done, total = msg
                if kind == "progress":
                    self._progress_var.set(done / total * 100 if total else 0)
                    self._status_var.set(f"[{done}/{total}] {entry.input_file}")
                    self._refresh()
                elif kind == "done":
                    self._progress_var.set(100)
                    self._status_var.set(f"Done — {done} file(s) translated.")
                    self._start_btn.state(["!disabled"])
                    self._refresh()
        except Empty:
            pass
        self.after(100, self._poll)


def run_gui() -> None:
    App().mainloop()
