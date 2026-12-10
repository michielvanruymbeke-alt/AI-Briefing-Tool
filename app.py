#!/usr/bin/env python3
"""
Briefing — desktop app (opens in your browser, runs entirely on this PC).

Start:            pythonw app.py            (no console window)
Desktop icon:     python app.py --make-shortcut   (run once)
"""
from __future__ import annotations

import os
import queue
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = 7861
URL = f"http://127.0.0.1:{PORT}"

# pythonw has no console: send output to a log file so nothing crashes on print/tqdm.
if sys.stdout is None or sys.stderr is None:
    _log = open(HERE / "app.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

import briefing as core  # noqa: E402

LANGS = [("English", "en"), ("Nederlands", "nl"), ("Français", "fr"), ("Deutsch", "de"),
         ("Español", "es"), ("Italiano", "it"), ("Português", "pt"), ("Dansk", "da"),
         ("Svenska", "sv"), ("Norsk", "no"), ("Suomi", "fi"), ("Polski", "pl")]
NO_PRESET = "— none —"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def presets() -> dict:
    return core.load_presets(HERE / "presets.toml")


def preset_names() -> list[str]:
    return [NO_PRESET] + [k for k in presets() if k != "defaults"]


def out_dir() -> Path:
    return Path(core.base_config(presets())["out"])


def library_choices() -> list[tuple[str, str]]:
    items = []
    for folder in core.list_briefings(out_dir()):
        topic, _, _ = core.read_script_md(folder / "script.md")
        stamp = folder.name[:15].replace("_", " ")
        date, _, hm = stamp.partition(" ")
        label = f"{date} {hm[:2]}:{hm[2:4]} — {topic}"
        if not core.find_audio(folder):
            label += "  (no audio)"
        items.append((label, str(folder)))
    return items


def sources_md(b: core.Briefing) -> str:
    if not b.sources:
        return "**Sources**\n\n_No sources listed._"
    lines = ["**Sources**", ""]
    for s in b.sources:
        title, sep, url = s.rpartition(" — ")
        if sep and url.startswith("http"):
            lines.append(f"- [{title}]({url})")
        else:
            lines.append(f"- 📄 {s}")
    return "\n".join(lines)


def run_with_log(fn, *args):
    """Run fn(log, progress, *args) in a thread; yield (log_text, result|None, error|None)."""
    q: queue.Queue = queue.Queue()
    lines: list[str] = []
    box: dict = {}

    def log(msg):
        q.put(("log", str(msg)))

    def progress(n, total):
        q.put(("progress", (n, total)))

    def worker():
        try:
            box["result"] = fn(log, progress, *args)
        except Exception as e:  # surfaced in the UI
            box["error"] = e
        finally:
            q.put(("done", None))

    threading.Thread(target=worker, daemon=True).start()
    started = time.time()
    while True:
        try:
            kind, val = q.get(timeout=1.0)
        except queue.Empty:
            elapsed = int(time.time() - started)
            tail = lines[-1] if lines else "Working"
            yield "\n".join(lines[:-1] + [f"{tail}   ({elapsed // 60}:{elapsed % 60:02d})"]), None, None
            continue
        if kind == "log":
            lines.append(val)
            yield "\n".join(lines), None, None
        elif kind == "done":
            break
    yield "\n".join(lines), box.get("result"), box.get("error")


# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #

def apply_preset(name):
    p = presets()
    cfg = core.base_config(p, None if name == NO_PRESET else name)
    if name == NO_PRESET:
        return "", "", cfg["lang"], float(cfg["minutes"])
    return cfg.get("topic", ""), cfg.get("focus", ""), cfg["lang"], float(cfg["minutes"])


SRC_ONLY = "Only my sources"
SRC_WEB = "My sources + web for gaps"


def generate(topic, focus, lang, minutes, voice, script_only, listener, exaggeration, cfg_weight, speed,
             preset, sources, source_mode):
    import gradio as gr
    topic = (topic or "").strip()
    if not topic:
        raise gr.Error("Type a question or topic first.")
    cfg = core.base_config(presets(), None if preset == NO_PRESET else preset)
    cfg.update(lang=lang, minutes=minutes, focus=focus, voice=voice or cfg.get("voice"),
               exaggeration=exaggeration, cfg_weight=cfg_weight, speed=speed,
               sources=[s if isinstance(s, str) else s.name for s in (sources or [])],
               web=(source_mode == SRC_WEB))
    if listener and listener.strip():
        cfg["listener"] = listener.strip()

    def job(log, progress):
        folder, b = core.research(topic, cfg, log)
        audio = None if script_only else core.make_audio(folder, b, cfg, log, progress)
        return folder, b, audio

    for text, result, err in run_with_log(job):
        if err:
            raise gr.Error(str(err))
        if result is None:
            yield text, gr.update(), gr.update(), gr.update(), gr.update()
        else:
            folder, b, audio = result
            yield (text, str(audio) if audio else None, b.script, sources_md(b),
                   gr.update(choices=library_choices(), value=str(folder)))


def open_item(folder):
    import gradio as gr
    if not folder:
        return None, "", "", gr.update(value="en")
    f = Path(folder)
    _, lang, b = core.read_script_md(f / "script.md")
    audio = core.find_audio(f)
    return (str(audio) if audio else None, b.script, sources_md(b), gr.update(value=lang or "en"))


def rerender(folder, script_text, lang, voice, exaggeration, cfg_weight, speed):
    import gradio as gr
    if not folder:
        raise gr.Error("Pick a briefing first.")
    f = Path(folder)
    topic, _, b = core.read_script_md(f / "script.md")
    b.script = script_text.strip()
    core.write_script_md(f / "script.md", topic, b, lang)
    cfg = core.base_config(presets())
    cfg.update(lang=lang, voice=voice or cfg.get("voice"), exaggeration=exaggeration,
               cfg_weight=cfg_weight, speed=speed)

    for text, result, err in run_with_log(lambda log, progress: core.make_audio(f, b, cfg, log, progress)):
        if err:
            raise gr.Error(str(err))
        yield text, (str(result) if result else gr.update()), gr.update(choices=library_choices(), value=folder)


def open_folder(folder):
    target = Path(folder) if folder else out_dir()
    target.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(target)  # noqa: S606
    return gr_info(f"Opened {target}")


def gr_info(msg):
    import gradio as gr
    gr.Info(msg)


def quit_app():
    import gradio as gr
    gr.Info("Briefing is closing — you can close this tab.")
    threading.Timer(1.0, lambda: os._exit(0)).start()


# --------------------------------------------------------------------------- #
# UI
# --------------------------------------------------------------------------- #

CSS = """
.gradio-container {max-width: 1100px !important; margin: auto;}
#title h1 {margin-bottom: 0;}
#log textarea {font-family: ui-monospace, Consolas, monospace; font-size: 12px;}
#go {min-height: 52px; font-size: 16px;}
"""


def build_ui():
    import gradio as gr

    p = presets()
    d = core.base_config(p)
    lang_default = d["lang"]

    blocks_kw = {} if GR6() else {"theme": gr.themes.Soft(), "css": CSS}
    with gr.Blocks(title="Briefing", **blocks_kw) as ui:
        with gr.Row():
            gr.Markdown("# 🎧 Briefing\nAsk anything — Claude researches it, your GPU reads it out.",
                        elem_id="title")
            with gr.Column(scale=0, min_width=220):
                folder_btn = gr.Button("📂 Open briefings folder", size="sm")
                quit_btn = gr.Button("⏻ Quit app", size="sm", variant="stop")

        with gr.Tabs():
            # ---------------- New briefing ----------------
            with gr.Tab("New briefing"):
                with gr.Row():
                    with gr.Column(scale=3):
                        preset = gr.Dropdown(preset_names(), value=NO_PRESET, label="Preset")
                        topic = gr.Textbox(label="What should I brief you on?", lines=3,
                                           placeholder="e.g. What happened at ASML this week, and how did the market react?")
                        focus = gr.Textbox(label="Angle / extra instructions (optional)", lines=2,
                                           placeholder="e.g. focus on guidance and China exposure")
                        with gr.Group():
                            sources = gr.File(label="Your sources (optional): transcripts, reports, notes",
                                              file_count="multiple", type="filepath",
                                              file_types=core.DOC_TYPES)
                            source_mode = gr.Radio([SRC_ONLY, SRC_WEB], value=SRC_ONLY, show_label=False,
                                                   info="With sources uploaded, Claude answers from them. "
                                                        "Without sources, it researches the web.")
                        with gr.Row():
                            lang = gr.Dropdown(LANGS, value=lang_default, label="Language")
                            minutes = gr.Slider(1, 15, value=float(d["minutes"]), step=1, label="Length (minutes)")
                        script_only = gr.Checkbox(label="Script only (no audio)", value=False)
                        go = gr.Button("Generate briefing", variant="primary", elem_id="go")
                    with gr.Column(scale=2):
                        speed = gr.Slider(0.6, 1.3, value=float(d.get("speed", 1.0)), step=0.05,
                                          label="Speaking speed (1.0 = normal)")
                        with gr.Accordion("Voice", open=False):
                            voice = gr.Audio(sources=["upload", "microphone"], type="filepath",
                                             label="Reference voice (optional, 5–15 s of clean speech)")
                            exaggeration = gr.Slider(0.25, 1.0, value=float(d["exaggeration"]), step=0.05,
                                                     label="Expressiveness")
                            cfg_weight = gr.Slider(0.0, 1.0, value=float(d["cfg_weight"]), step=0.05,
                                                   label="Pacing (lower = slower, calmer)")
                        with gr.Accordion("Advanced", open=False):
                            listener = gr.Textbox(label="Who is listening?", value=d["listener"], lines=2)
                        log = gr.Textbox(label="Progress", lines=10, max_lines=10, interactive=False,
                                         elem_id="log", autoscroll=True)
                player = gr.Audio(label="Your briefing", type="filepath", interactive=False)
                with gr.Row():
                    script_view = gr.Textbox(label="Script", lines=12, interactive=False, scale=3)
                    sources_view = gr.Markdown(label="Sources")

            # ---------------- Library ----------------
            with gr.Tab("Library"):
                with gr.Row():
                    item = gr.Dropdown(library_choices(), label="Past briefings", scale=4)
                    refresh = gr.Button("↻ Refresh", scale=0, min_width=100)
                lib_player = gr.Audio(label="Audio", type="filepath", interactive=False)
                with gr.Row():
                    with gr.Column(scale=3):
                        lib_script = gr.Textbox(label="Script — edit and re-render if you like", lines=14)
                    with gr.Column(scale=2):
                        lib_lang = gr.Dropdown(LANGS, value=lang_default, label="Language")
                        lib_speed = gr.Slider(0.6, 1.3, value=float(d.get("speed", 1.0)), step=0.05,
                                              label="Speaking speed (1.0 = normal)")
                        rerender_btn = gr.Button("Save & re-render audio", variant="primary")
                        lib_log = gr.Textbox(label="Progress", lines=6, interactive=False, elem_id="log")
                        lib_sources = gr.Markdown()

        # ---------------- Wiring ----------------
        preset.change(apply_preset, preset, [topic, focus, lang, minutes])
        go.click(generate,
                 [topic, focus, lang, minutes, voice, script_only, listener, exaggeration, cfg_weight, speed,
                  preset, sources, source_mode],
                 [log, player, script_view, sources_view, item])
        item.change(open_item, item, [lib_player, lib_script, lib_sources, lib_lang])
        refresh.click(lambda: gr.update(choices=library_choices()), None, item)
        rerender_btn.click(rerender, [item, lib_script, lib_lang, voice, exaggeration, cfg_weight, lib_speed],
                           [lib_log, lib_player, item])
        folder_btn.click(lambda: open_folder(None), None, None)
        quit_btn.click(quit_app, None, None)
    return ui


# --------------------------------------------------------------------------- #
# Launch + shortcut
# --------------------------------------------------------------------------- #

def GR6() -> bool:
    import gradio as gr
    return int(gr.__version__.split(".")[0]) >= 6


def already_running() -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def make_shortcut() -> None:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(\"$d\\Briefing.lnk\");"
        f"$s.TargetPath='{pyw}';"
        f"$s.Arguments='\"{HERE / 'app.py'}\"';"
        f"$s.WorkingDirectory='{HERE}';"
        "$s.IconLocation=\"$env:SystemRoot\\System32\\SndVol.exe,0\";"
        "$s.Description='Researched audio briefings';"
        "$s.Save();"
        "Write-Output \"$d\\Briefing.lnk\""
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
    print(res.stdout.strip() or res.stderr.strip())


def main() -> None:
    if "--make-shortcut" in sys.argv:
        make_shortcut()
        return
    if already_running():
        webbrowser.open(URL)
        return
    import gradio as gr
    ui = build_ui()
    kw = dict(server_name="127.0.0.1", server_port=PORT, inbrowser="--no-browser" not in sys.argv,
              show_error=True, allowed_paths=[str(out_dir())])
    if GR6():
        kw.update(theme=gr.themes.Soft(), css=CSS)
    ui.queue().launch(**kw)


def _fatal_popup(exc: BaseException) -> None:
    """Without a console, show startup errors in a Windows message box instead of failing silently."""
    import traceback
    traceback.print_exc()
    msg = str(exc)
    if "toml" in type(exc).__module__.lower() or "TOML" in type(exc).__name__:
        msg = f"presets.toml has a typo:\n\n{exc}\n\nTip: preset names with spaces need quotes, e.g. [\"My preset\"]."
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"Briefing could not start.\n\n{msg}\n\nDetails: {HERE / 'app.log'}",
                                         "Briefing", 0x10)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        _fatal_popup(e)
        sys.exit(1)
