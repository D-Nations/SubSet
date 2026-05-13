import argparse

from .translation import translate_srt


def main() -> None:
    parser = argparse.ArgumentParser(description="Translate an SRT file while preserving subtitle timing.")
    parser.add_argument("input_file", nargs="?", default="subs.srt")
    parser.add_argument("output_file", nargs="?", default="subs_ja.srt")
    parser.add_argument("--target-lang", default="ja")
    args = parser.parse_args()

    translate_srt(args.input_file, args.output_file, target_lang=args.target_lang)


if __name__ == "__main__":
    main()
