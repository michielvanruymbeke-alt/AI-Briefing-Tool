#!/usr/bin/env python3
"""
briefing.py — ask a question, get a researched, spoken audio briefing.

Pipeline:
  1. Claude researches the topic on the web and writes a script meant to be heard
     (via the Claude Code CLI on your subscription, or the Anthropic API).
  2. Chatterbox (open-source, runs locally on your GPU) reads it out.
  3. You get   briefings/<date>_<topic>/briefing.mp3   plus script.md with sources.

Examples:
  python briefing.py "What happened in semiconductors this week?"
  python briefing.py "ASML Q3 results and guidance" --minutes 4
  python briefing.py "Nieuws over de Belgische huizenmarkt" --lang nl
  python briefing.py --preset markets
  python briefing.py --from-script briefings/2026-10-28_0915_asml/script.md --voice me.wav
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Don't flash console windows for child processes when run from the desktop app.
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}
WORDS_PER_MINUTE = 150

LANG_NAMES = {
    "en": "English", "nl": "Dutch (Flemish-friendly, natural spoken Dutch)", "fr": "French",
    "de": "German", "es": "Spanish", "it": "Italian", "pt": "Portuguese", "da": "Danish",
    "sv": "Swedish", "no": "Norwegian", "fi": "Finnish", "pl": "Polish", "el": "Greek",
    "tr": "Turkish", "ru": "Russian", "ar": "Arabic", "he": "Hebrew", "hi": "Hindi",
    "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "ms": "Malay", "sw": "Swahili",
}

# Small spoken-word replacements the TTS otherwise stumbles on.
SPOKEN_SYMBOLS = {
    "en": {"%": " percent", "&": " and ", "€": " euro ", "$": " dollar ", "+/-": " plus or minus "},
    "nl": {"%": " procent", "&": " en ", "€": " euro ", "$": " dollar ", "+/-": " plus of min "},
}


# --------------------------------------------------------------------------- #
# 1. Prompt
# --------------------------------------------------------------------------- #

PROMPT_TEMPLATE = """You are preparing a spoken audio briefing for {listener}.

Topic / question: {topic}
{focus_block}Today's date: {today}

{research_step}

Step 2 — Write the briefing as a script that will be READ ALOUD by a text-to-speech voice.
Target length: about {words} words (roughly {minutes} minutes of audio).

Rules for the script:
- Language: {language}.
- Start with one sentence that states the single most important takeaway.
- Then cover the key points in order of importance, signposting out loud
  ("First, ...", "Second, ...", "Finally, ...").
- Written for the ear: short, clear sentences. No markdown, headings, bullet points,
  tables, emojis, URLs or citation markers.
- Write numbers the way a person would say them: "about four point two billion euros",
  "up three percent", "the third quarter". Spell out uncommon abbreviations on first use.
- Attribute in passing where it matters ("according to the company", "Reuters reports",
  "in the third-quarter call, the CFO said").
- Separate sections with a single blank line.
- End with a one- or two-sentence bottom line.
- Never invent facts. If something is unclear or unconfirmed, say so plainly.

Output EXACTLY this format and nothing else (no preamble, no commentary):
===SCRIPT===
<the script>
===SOURCES===
- <source title> — <url, or the document name for uploaded documents>
"""

RESEARCH_WEB = """Step 1 — Research. Use web search to find current, reliable information on this topic.
Prefer primary and recent sources (company releases, filings, earnings-call transcripts,
regulators, reputable financial and trade press). Go deep rather than broad: specific
figures, guidance and management comments beat generic background. Check figures against
more than one source where you can."""

RESEARCH_DOCS_ONLY = """Step 1 — Read the {n} document(s) in <documents> above. They are your ONLY source:
do not search the web and do not fill gaps from general knowledge. Answer the question from
what the documents actually say, and be specific: figures, guidance, management comments
(paraphrased or briefly quoted) and how things changed between documents. If the documents
don't answer part of the question, say so plainly in the briefing."""

RESEARCH_DOCS_WEB = """Step 1 — The {n} document(s) in <documents> above are your PRIMARY source. Base the
briefing on them and be specific: figures, guidance, management comments and how things
changed between documents. Use web search only to fill clear gaps the documents can't cover
(for example consensus expectations, the share-price reaction or a peer's latest numbers),
and say out loud when something comes from outside the documents."""


def build_prompt(topic: str, focus: str, lang: str, minutes: float, listener: str,
                 docs: list[tuple[str, str]] | None = None, web: bool = True) -> str:
    focus_block = f"Angle / extra instructions: {focus}\n" if focus else ""
    docs_block = ""
    if docs:
        parts = [f'<document index="{i}" name="{name}">\n{text}\n</document>'
                 for i, (name, text) in enumerate(docs, 1)]
        docs_block = "<documents>\n" + "\n".join(parts) + "\n</documents>\n\n"
        step = (RESEARCH_DOCS_WEB if web else RESEARCH_DOCS_ONLY).format(n=len(docs))
    else:
        step = RESEARCH_WEB
    # Long documents go first, the instructions and question last.
    return docs_block + PROMPT_TEMPLATE.format(
        research_step=step,
        listener=listener,
        topic=topic,
        focus_block=focus_block,
        today=dt.date.today().strftime("%A %d %B %Y"),
        words=int(minutes * WORDS_PER_MINUTE),
        minutes=minutes,
        language=LANG_NAMES.get(lang, lang),
    )


# --------------------------------------------------------------------------- #
# 1b. Your own documents as sources
# --------------------------------------------------------------------------- #

DOC_TYPES = [".txt", ".md", ".pdf", ".docx", ".html", ".htm", ".csv", ".json"]
MAX_SOURCE_CHARS = 600_000   # ~150k tokens: plenty for several long transcripts


def read_document(path: str | Path) -> str:
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise RuntimeError("PDF support needs one extra package: pip install pypdf") from e
        text = "\n\n".join((page.extract_text() or "") for page in PdfReader(str(p)).pages)
        if not text.strip():
            raise RuntimeError(f"{p.name}: no text found — is it a scanned PDF? Try a text version.")
        return text
    if ext == ".docx":
        try:
            import docx
        except ImportError as e:
            raise RuntimeError("Word support needs one extra package: pip install python-docx") from e
        d = docx.Document(str(p))
        parts = [para.text for para in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        return "\n".join(parts)
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if ext in (".html", ".htm"):
        import html as _html
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
        text = _html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"[ \t]+", " ", text).strip()


def load_documents(paths: list, log=print) -> list[tuple[str, str]]:
    docs, total = [], 0
    for path in paths or []:
        p = Path(path)
        text = read_document(p)
        total += len(text)
        log(f"Source: {p.name} ({len(text.split()):,} words)")
        docs.append((p.name, text))
    if total > MAX_SOURCE_CHARS:
        raise RuntimeError(f"The sources are too long together ({total:,} characters, max about "
                           f"{MAX_SOURCE_CHARS:,}). Use fewer or shorter documents.")
    return docs


# --------------------------------------------------------------------------- #
# 2. Claude backends
# --------------------------------------------------------------------------- #

def find_exe(name: str, *candidates: str) -> str | None:
    """Find a program on PATH, or in the usual install folders.

    Apps started from a desktop icon don't always see PATH changes made by
    installers that ran in the same session, so check known locations too.
    """
    found = shutil.which(name)
    if found:
        return found
    import glob
    for pattern in candidates:
        for hit in glob.glob(os.path.expandvars(os.path.expanduser(pattern))):
            if os.path.isfile(hit):
                return hit
    return None


def claude_exe() -> str | None:
    return find_exe("claude", "~/.local/bin/claude.exe", "%APPDATA%/npm/claude.cmd",
                    "%LOCALAPPDATA%/Microsoft/WinGet/Links/claude.exe")


def ffmpeg_exe() -> str | None:
    return find_exe("ffmpeg", "%LOCALAPPDATA%/Microsoft/WinGet/Links/ffmpeg.exe",
                    "%LOCALAPPDATA%/Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin/ffmpeg.exe")


def ask_claude_cli(prompt: str, model: str | None, timeout: int, web: bool = True) -> str:
    """Claude Code in headless mode — runs on your Claude subscription, no API key."""
    exe = claude_exe()
    if not exe:
        raise RuntimeError(
            "The 'claude' command was not found. Install Claude Code "
            "(winget install -e --id Anthropic.ClaudeCode), run 'claude' once to log in, "
            "or use --backend api with an ANTHROPIC_API_KEY."
        )
    cmd = [exe, "-p", "--output-format", "text"]
    if web:
        cmd += ["--allowedTools", "WebSearch,WebFetch"]
    else:
        cmd += ["--disallowedTools", "WebSearch,WebFetch,Bash"]
    if model:
        cmd += ["--model", model]
    # Prompt goes in via stdin: avoids command-line length/quoting issues on Windows.
    res = subprocess.run(
        cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
        timeout=timeout, **NO_WINDOW,
    )
    if res.returncode != 0:
        detail = "\n".join(x for x in (res.stderr.strip(), res.stdout.strip()[-2000:]) if x)
        raise RuntimeError(f"Claude Code failed ({res.returncode}):\n{detail or '(no output)'}")
    return res.stdout


def ask_claude_api(prompt: str, model: str | None, timeout: int, web: bool = True) -> str:
    """Anthropic API with the server-side web search tool (pay per use)."""
    try:
        import anthropic
    except ImportError as e:
        raise RuntimeError("pip install anthropic   (needed for --backend api)") from e
    client = anthropic.Anthropic(timeout=timeout)
    messages = [{"role": "user", "content": prompt}]
    extra = {"tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 8}]} if web else {}
    for _ in range(5):  # web search may pause a long turn; continue it
        resp = client.messages.create(
            model=model or "claude-sonnet-5-5", max_tokens=8000,
            messages=messages, **extra,
        )
        if resp.stop_reason != "pause_turn":
            break
        messages += [{"role": "assistant", "content": resp.content}]
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


# --------------------------------------------------------------------------- #
# 3. Parsing + text prep for TTS
# --------------------------------------------------------------------------- #

@dataclass
class Briefing:
    script: str
    sources: list[str] = field(default_factory=list)


def parse_response(raw: str) -> Briefing:
    if "===SCRIPT===" in raw:
        body = raw.split("===SCRIPT===", 1)[1]
        script, _, src = body.partition("===SOURCES===")
    else:  # model ignored the format; use everything as the script
        script, src = raw, ""
    sources = [ln.strip().lstrip("-*• ").strip() for ln in src.splitlines() if ln.strip()]
    return Briefing(script=script.strip(), sources=sources)


def clean_for_speech(text: str, lang: str) -> str:
    text = re.sub(r"https?://\S+", "", text)            # URLs
    text = re.sub(r"\[\d+(?:[,\s-]+\d+)*\]", "", text)   # [1], [2, 3]
    text = re.sub(r"[*_#>`|]+", "", text)                # markdown leftovers
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)  # stray bullets
    for sym, word in SPOKEN_SYMBOLS.get(lang, SPOKEN_SYMBOLS["en"]).items():
        text = text.replace(sym, word)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([.,;:!?])", r"\1", text)
    return text.strip()


def chunk_text(text: str, max_chars: int = 280) -> list[list[str]]:
    """Split into paragraphs, each a list of chunks of whole sentences <= max_chars.

    Chatterbox is most stable on short inputs, so long passages are rendered in
    pieces and stitched together with short pauses.
    """
    paragraphs = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        sentences = re.split(r"(?<=[.!?…])\s+", para)
        pieces: list[str] = []
        for s in sentences:
            pieces += _split_long(s, max_chars)
        chunks, cur = [], ""
        for p in pieces:
            if cur and len(cur) + 1 + len(p) > max_chars:
                chunks.append(cur)
                cur = p
            else:
                cur = f"{cur} {p}".strip()
        if cur:
            chunks.append(cur)
        paragraphs.append(chunks)
    return paragraphs


def _split_long(sentence: str, max_chars: int) -> list[str]:
    if len(sentence) <= max_chars:
        return [sentence]
    out, cur = [], ""
    for part in re.split(r"(?<=[,;:])\s+", sentence):
        if len(part) > max_chars:  # no punctuation to split on: fall back to words
            words, part_chunks, w_cur = part.split(), [], ""
            for w in words:
                if w_cur and len(w_cur) + 1 + len(w) > max_chars:
                    part_chunks.append(w_cur)
                    w_cur = w
                else:
                    w_cur = f"{w_cur} {w}".strip()
            part_chunks.append(w_cur)
            if cur:
                out.append(cur)
                cur = ""
            out += part_chunks
            continue
        if cur and len(cur) + 1 + len(part) > max_chars:
            out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return out


# --------------------------------------------------------------------------- #
# 4. Chatterbox
# --------------------------------------------------------------------------- #

def pick_device(requested: str) -> str:
    import torch
    if requested != "auto":
        return requested
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


_MODELS: dict = {}


def get_model(lang: str, device: str, log=print):
    """Load Chatterbox once per (model, device) and keep it in memory."""
    device = pick_device(device)
    key = ("en" if lang == "en" else "mtl", device)
    if key not in _MODELS:
        log(f"Loading Chatterbox ({'English' if key[0] == 'en' else 'multilingual'}) on {device} …")
        if key[0] == "en":
            from chatterbox.tts import ChatterboxTTS
            _MODELS[key] = ChatterboxTTS.from_pretrained(device=device)
        else:
            from chatterbox.mtl_tts import ChatterboxMultilingualTTS
            _MODELS[key] = ChatterboxMultilingualTTS.from_pretrained(device=device)
    return _MODELS[key]


def render_audio(paragraphs: list[list[str]], out_wav: Path, lang: str, device: str,
                 voice: str | None, exaggeration: float, cfg_weight: float,
                 log=print, progress=None) -> None:
    import soundfile as sf  # installed with Chatterbox; avoids torchaudio.save changes
    import torch

    model = get_model(lang, device, log)
    gen_kw = dict(exaggeration=exaggeration, cfg_weight=cfg_weight)
    if lang != "en":
        gen_kw["language_id"] = lang
    if voice:
        gen_kw["audio_prompt_path"] = voice

    sr = model.sr
    short_pause = torch.zeros(1, int(sr * 0.25))
    long_pause = torch.zeros(1, int(sr * 0.7))
    total = sum(len(p) for p in paragraphs)
    pieces, n = [], 0
    for para in paragraphs:
        for ci, chunk in enumerate(para):
            n += 1
            log(f"[{n}/{total}] {chunk[:70]}{'…' if len(chunk) > 70 else ''}")
            if progress:
                progress(n, total)
            wav = model.generate(chunk, **gen_kw).detach().cpu()
            if wav.dim() == 1:
                wav = wav.unsqueeze(0)
            pieces.append(wav)
            pieces.append(short_pause if ci < len(para) - 1 else long_pause)
    audio = torch.cat(pieces[:-1], dim=1) if pieces else torch.zeros(1, sr)
    sf.write(str(out_wav), audio.squeeze(0).float().numpy(), sr)


def to_mp3(wav: Path, log=print, speed: float = 1.0) -> Path:
    """Convert to MP3, optionally changing speed (pitch stays natural)."""
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        log("  ffmpeg not found — keeping WAV at normal speed (install ffmpeg for MP3 + speed control)")
        return wav
    mp3 = wav.with_suffix(".mp3")
    speed = min(max(float(speed), 0.5), 2.0)
    tempo = ["-filter:a", f"atempo={speed:.2f}"] if abs(speed - 1.0) > 0.01 else []
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(wav), *tempo,
         "-codec:a", "libmp3lame", "-q:a", "3", str(mp3)],
        check=True, **NO_WINDOW,
    )
    wav.unlink()
    return mp3


# --------------------------------------------------------------------------- #
# 5. Presets, CLI, main
# --------------------------------------------------------------------------- #

def load_presets(path: Path) -> dict:
    # First run: start from the shipped example. presets.toml is your own copy and
    # is never overwritten by updates (it's listed in .gitignore).
    example = path.with_name("presets.example.toml")
    if not path.exists() and example.exists():
        shutil.copyfile(example, path)
    if not path.exists():
        return {}
    with open(path, "rb") as f:
        return tomllib.load(f)


def slugify(text: str, n: int = 40) -> str:
    s = re.sub(r"[^\w\s-]", "", text.lower(), flags=re.U)
    return re.sub(r"[\s_-]+", "-", s).strip("-")[:n] or "briefing"


def write_script_md(path: Path, topic: str, b: Briefing, lang: str = "en") -> None:
    lines = [f"# {topic}", "", f"_{dt.datetime.now():%Y-%m-%d %H:%M} · {lang}_", "", b.script, ""]
    if b.sources:
        lines += ["## Sources", ""] + [f"- {s}" for s in b.sources] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")


def read_script_md(path: Path) -> tuple[str, str | None, Briefing]:
    """Return (topic, lang or None, briefing) from a saved script.md."""
    text = path.read_text(encoding="utf-8")
    m = re.match(r"# (.*)\n", text)
    topic = m.group(1).strip() if m else path.parent.name
    lm = re.search(r"^_.*· (\w+)_\s*$", text, flags=re.M)
    lang = lm.group(1) if lm else None
    script, _, src = text.partition("\n## Sources")
    script = re.sub(r"^# .*\n+(_.*_\n+)?", "", script).strip()
    sources = [ln[2:].strip() for ln in src.splitlines() if ln.startswith("- ")]
    return topic, lang, Briefing(script=script, sources=sources)


def research(topic: str, cfg: dict, log=print) -> tuple[Path, Briefing]:
    """Run Claude research, save script.md, return (folder, briefing)."""
    lang = cfg["lang"]
    folder = Path(cfg["out"]) / f"{dt.datetime.now():%Y-%m-%d_%H%M%S}_{slugify(topic)}"
    folder.mkdir(parents=True, exist_ok=True)
    docs = load_documents(cfg.get("sources") or [], log)
    web = bool(cfg.get("web")) if docs else True   # with documents: only them, unless web is asked for
    if docs:
        src_dir = folder / "sources"
        src_dir.mkdir(exist_ok=True)
        for path in cfg["sources"]:
            shutil.copy2(path, src_dir / Path(path).name)
    mode = "web" if not docs else ("your sources + web" if web else "your sources only")
    log(f"Researching: {topic}  ({mode}, {lang}, ~{cfg['minutes']} min)")
    prompt = build_prompt(topic, cfg.get("focus") or "", lang, float(cfg["minutes"]),
                          cfg["listener"], docs, web)
    ask = ask_claude_cli if cfg["backend"] == "cli" else ask_claude_api
    raw = ask(prompt, cfg.get("model") or None, int(cfg["timeout"]), web)
    briefing = parse_response(raw)
    if not briefing.script:
        (folder / "raw_response.txt").write_text(raw, encoding="utf-8")
        raise RuntimeError(f"Claude returned no script; raw output saved in {folder}")
    write_script_md(folder / "script.md", topic, briefing, lang)
    log(f"Script: {len(briefing.script.split())} words, {len(briefing.sources)} sources")
    return folder, briefing


def make_audio(folder: Path, briefing: Briefing, cfg: dict, log=print, progress=None) -> Path:
    lang = cfg["lang"]
    paragraphs = chunk_text(clean_for_speech(briefing.script, lang))
    log(f"Rendering audio ({sum(map(len, paragraphs))} chunks)")
    for old in ("briefing.mp3", "briefing.wav"):
        (folder / old).unlink(missing_ok=True)
    wav = folder / "briefing.wav"
    render_audio(paragraphs, wav, lang, cfg["device"], cfg.get("voice") or None,
                 float(cfg["exaggeration"]), float(cfg["cfg_weight"]), log, progress)
    audio = to_mp3(wav, log, float(cfg.get("speed", 1.0)))
    log(f"Done → {audio}")
    if cfg.get("copy_to"):
        dest = Path(os.path.expandvars(os.path.expanduser(cfg["copy_to"])))
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / f"{folder.name}{audio.suffix}"
        shutil.copy2(audio, target)
        log(f"Copied → {target}")
    return audio


def base_config(presets: dict, preset: str | None = None) -> dict:
    cfg = {"lang": "en", "minutes": 5, "backend": "cli", "device": "auto",
           "exaggeration": 0.5, "cfg_weight": 0.5, "speed": 1.0, "out": str(HERE / "briefings"),
           "listener": "a busy professional", "timeout": 900}
    cfg.update(presets.get("defaults", {}))
    if preset:
        cfg.update(presets[preset])
    return cfg


def list_briefings(out: str | Path) -> list[Path]:
    root = Path(out)
    if not root.exists():
        return []
    return sorted((p for p in root.iterdir() if (p / "script.md").exists()), reverse=True)


def find_audio(folder: Path) -> Path | None:
    for name in ("briefing.mp3", "briefing.wav"):
        if (folder / name).exists():
            return folder / name
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Researched audio briefings: Claude + Chatterbox.")
    ap.add_argument("topic", nargs="?", help="What to brief you on (question or topic).")
    ap.add_argument("--preset", help="Named preset from presets.toml.")
    ap.add_argument("--focus", help="Angle / extra instructions for the research.")
    ap.add_argument("--lang", help="Language code, e.g. en, nl, fr (default en).")
    ap.add_argument("--minutes", type=float, help="Target length in minutes (default 5).")
    ap.add_argument("--voice", help="Reference WAV (5–15 s of clean speech) to clone a voice.")
    ap.add_argument("--backend", choices=["cli", "api"], help="cli = Claude Code subscription (default), api = Anthropic API.")
    ap.add_argument("--model", help="Claude model override (e.g. sonnet, opus, or a full model id).")
    ap.add_argument("--device", default=None, help="auto | cuda | mps | cpu (default auto).")
    ap.add_argument("--exaggeration", type=float, help="Chatterbox expressiveness (default 0.5).")
    ap.add_argument("--cfg-weight", type=float, help="Chatterbox pacing/guidance (default 0.5; lower = slower).")
    ap.add_argument("--speed", type=float, help="Playback speed, e.g. 0.8 = 20%% slower (default from presets).")
    ap.add_argument("--source", action="extend", nargs="+", dest="sources", metavar="FILE",
                    help="Your own documents to use as sources (txt, md, pdf, docx, html). "
                         "By default the briefing then uses ONLY these.")
    ap.add_argument("--web", action="store_true", default=None,
                    help="With --source: also allow web search to fill gaps.")
    ap.add_argument("--out", help="Output folder (default ./briefings).")
    ap.add_argument("--copy-to", help="Also copy the audio here (e.g. a OneDrive/Dropbox folder synced to your phone).")
    ap.add_argument("--no-audio", action="store_true", help="Only research + write the script.")
    ap.add_argument("--from-script", help="Skip research; render audio from an existing script.md.")
    ap.add_argument("--presets-file", default=str(HERE / "presets.toml"))
    args = ap.parse_args(argv)

    presets = load_presets(Path(args.presets_file))
    if args.preset and args.preset not in presets:
        avail = ", ".join(k for k in presets if k != "defaults") or "none"
        ap.error(f"preset '{args.preset}' not found (available: {avail})")
    cfg = base_config(presets, args.preset)
    for k, v in vars(args).items():
        if v is not None and k not in ("preset", "presets_file", "no_audio", "from_script"):
            cfg[k] = v

    topic = cfg.get("topic")
    if not topic and not args.from_script:
        ap.error("give a topic, a --preset, or --from-script")

    if args.from_script:
        src = Path(args.from_script)
        _, saved_lang, briefing = read_script_md(src)
        if saved_lang and args.lang is None:
            cfg["lang"] = saved_lang
        folder = src.parent
    else:
        try:
            folder, briefing = research(topic, cfg)
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 1

    if args.no_audio:
        return 0
    make_audio(folder, briefing, cfg)
    return 0

if __name__ == "__main__":
    sys.exit(main())
