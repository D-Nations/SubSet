import argparse

from src.constants import DEFAULT_QUEUE_FILE, DEFAULT_TARGET_LANG, PROVIDER_NAMES
from src.models import TranslationContext
from src.queue_manager import QueueManager
from src.translation import translate_srt


def _context_from_args(args: argparse.Namespace) -> TranslationContext:
    file_context = TranslationContext.from_file(args.context_file)
    arg_context = TranslationContext(
        title=args.title or "",
        content_type=args.content_type or "",
        genre=args.genre or "",
        episode=args.episode or "",
        synopsis=args.synopsis or "",
        notes=args.notes or "",
        glossary=args.glossary or "",
    )
    return file_context.merge(arg_context)


def _cmd_translate(args: argparse.Namespace) -> None:
    translate_srt(
        args.input_file,
        args.output_file,
        target_lang=args.target_lang,
        provider=args.provider,
        model=args.model,
        context=_context_from_args(args),
        quality_pass=args.quality_pass,
    )


def _cmd_gui(_args: argparse.Namespace) -> None:
    from src.gui import run_gui

    run_gui()


def _cmd_run_queue(args: argparse.Namespace) -> None:
    from pathlib import Path

    manager = QueueManager(Path(args.queue_file))
    manager.load()
    pending = manager.pending()
    if not pending:
        print("No pending entries in queue.")
        return

    print(f"Running {len(pending)} pending file(s)...")

    def on_progress(entry, done, total):
        status = "✓" if entry.status == "done" else "✗"
        print(f"[{done}/{total}] {status} {entry.input_file}")

    manager.run(on_progress=on_progress)
    manager.save()


def main() -> None:
    parser = argparse.ArgumentParser(description="SubSet — subtitle translator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_translate = sub.add_parser("translate", help="Translate a single SRT file")
    p_translate.add_argument("input_file")
    p_translate.add_argument("output_file")
    p_translate.add_argument("--target-lang", default=DEFAULT_TARGET_LANG)
    p_translate.add_argument(
        "--provider",
        default=None,
        choices=PROVIDER_NAMES,
        help="LLM provider (default: $TRANSLATOR_PROVIDER or openai)",
    )
    p_translate.add_argument("--model", default=None, help="Override model string for the provider")
    p_translate.add_argument("--context-file", default=None, help="JSON context file or plain-text notes file")
    p_translate.add_argument("--title", default=None, help="Show or movie title")
    p_translate.add_argument("--content-type", default=None, help="Content type, such as show, movie, anime, or game")
    p_translate.add_argument("--genre", default=None, help="Genre context")
    p_translate.add_argument("--episode", default=None, help="Episode title, number, or description")
    p_translate.add_argument("--synopsis", default=None, help="Short show, movie, or episode synopsis")
    p_translate.add_argument("--notes", default=None, help="Extra translation notes")
    p_translate.add_argument("--glossary", default=None, help="Names, terms, and preferred translations")
    p_translate.add_argument(
        "--quality-pass", action="store_true", default=False, help="Run a faithfulness QA pass after translation"
    )
    p_translate.set_defaults(func=_cmd_translate)

    p_gui = sub.add_parser("gui", help="Open the queue manager GUI")
    p_gui.set_defaults(func=_cmd_gui)

    p_queue = sub.add_parser("run-queue", help="Run a saved queue file headlessly")
    p_queue.add_argument("queue_file", nargs="?", default=DEFAULT_QUEUE_FILE)
    p_queue.set_defaults(func=_cmd_run_queue)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
