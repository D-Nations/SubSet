import re

TAG_RE = re.compile(r"<[^>]+>")
FULL_ITALIC_RE = re.compile(r"^\s*<i>(.*)</i>\s*$", re.DOTALL)
END_PUNCTUATION = {".", "!", "?", '"', "”"}

QUEUE_STATUS_PENDING = "pending"
QUEUE_STATUS_RUNNING = "running"
QUEUE_STATUS_DONE = "done"
QUEUE_STATUS_ERROR = "error"

SOURCE_TYPE_SRT = "srt"
SOURCE_TYPE_VIDEO = "video"

DEFAULT_TARGET_LANG = "ja"
DEFAULT_SOURCE_LANG = "en"
DEFAULT_QUEUE_FILE = "queue.json"

PROVIDERS: dict[str, tuple[str, str, str]] = {
    #              (api_key_env,          model_env,          default_model)
    "openai": ("OPENAI_API_KEY", "OPENAI_MODEL", "openai:gpt-4o-mini"),
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "anthropic:claude-haiku-4-5-20251001"),
    "gemini": ("GOOGLE_API_KEY", "GEMINI_MODEL", "google-gla:gemini-2.0-flash"),
    "groq": ("GROQ_API_KEY", "GROQ_MODEL", "groq:llama-3.3-70b-versatile"),
    "grok": ("XAI_API_KEY", "GROK_MODEL", "xai:grok-3-mini-fast"),
}

# Max output tokens for each provider's default model.
MODEL_OUTPUT_TOKENS: dict[str, int] = {
    "openai": 16384,  # gpt-4o-mini
    "anthropic": 8192,  # claude-haiku-4-5
    "gemini": 8192,  # gemini-2.0-flash
    "groq": 8192,  # llama-3.3-70b-versatile
    "grok": 8192,  # grok-3-mini-fast
}
PROVIDER_NAMES: list[str] = list(PROVIDERS)
VIDEO_EXTENSIONS: set[str] = {".mkv", ".mp4"}

DEFAULT_OUTPUT_FORMAT = "srt"
OUTPUT_FORMATS: list[str] = [DEFAULT_OUTPUT_FORMAT]

TEXT_CODECS: set[str] = {
    "subrip",
    "ass",
    "ssa",
    "webvtt",
    "mov_text",
    "text",
    "microdvd",
    "jacosub",
    "realtext",
    "sami",
}

SPECIAL_TRACK_KEYWORDS: set[str] = {
    "sdh",
    "hearing impaired",
    "hi",
    "cc",
    "closed caption",
    "commentary",
    "descriptive",
    "audio description",
}

FFMPEG_INSTALL_HINTS: dict[str, str] = {
    "win32": "winget install Gyan.FFmpeg  (or: choco install ffmpeg  /  https://ffmpeg.org/download.html)",
    "darwin": "brew install ffmpeg  (or: sudo port install ffmpeg  /  https://ffmpeg.org/download.html)",
    "linux": "sudo apt install ffmpeg  (Debian/Ubuntu)  |  sudo dnf install ffmpeg  (Fedora)  |  sudo pacman -S ffmpeg  (Arch)  |  sudo zypper install ffmpeg  (openSUSE)",
    "freebsd": "pkg install ffmpeg",
}
