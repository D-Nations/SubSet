import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from src.queue_manager import QueueEntry, QueueManager

_STATUS_ICONS = {"pending": "⏳", "running": "▶", "done": "✓", "error": "✗"}
_STATUS_COLORS = {"done": "green", "error": "red", "running": "blue", "pending": ""}


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("SubSet — Queue Manager")
        self.geometry("900x520")
        self.minsize(600, 400)

        self._manager = QueueManager()
        self._msg_queue: queue.Queue = queue.Queue()

        self._build_ui()
        self._poll()

    def _build_ui(self) -> None:
        toolbar = ttk.Frame(self, padding=4)
        toolbar.pack(fill=tk.X)

        ttk.Button(toolbar, text="Add Directory", command=self._add_directory).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Remove Selected", command=self._remove_selected).pack(side=tk.LEFT, padx=2)
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=6, fill=tk.Y)
        ttk.Label(toolbar, text="Lang:").pack(side=tk.LEFT)
        self._lang_var = tk.StringVar(value="ja")
        ttk.Entry(toolbar, textvariable=self._lang_var, width=6).pack(side=tk.LEFT, padx=2)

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

    def _refresh(self) -> None:
        self._listbox.delete(0, tk.END)
        for entry in self._manager.entries:
            icon = _STATUS_ICONS.get(entry.status, "?")
            self._listbox.insert(tk.END, f"{icon}  {entry.input_file}  →  {entry.output_file}")
            color = _STATUS_COLORS.get(entry.status, "")
            if color:
                self._listbox.itemconfig(tk.END, fg=color)

    def _add_directory(self) -> None:
        directory = filedialog.askdirectory(title="Select directory containing .srt files")
        if not directory:
            return
        lang = self._lang_var.get().strip() or "ja"
        added = self._manager.add_directory(directory, target_lang=lang)
        self._refresh()
        self._status_var.set(f"Added {len(added)} file(s) from {directory}")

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
        except queue.Empty:
            pass
        self.after(100, self._poll)


def run_gui() -> None:
    App().mainloop()
