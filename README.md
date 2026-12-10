# Briefing: researched audio briefings with Claude + Chatterbox

Ask a question or pick a preset. Claude researches it on the web, or in documents you upload,
and writes a script meant to be heard. Chatterbox then reads it out with a natural voice,
locally on your own PC. You get an MP3 plus the script with its sources.

- **Research** runs through Claude Code on your own Claude subscription, so there's no API bill.
  It counts toward your plan's usage limits.
- **Voice** is [Chatterbox](https://github.com/resemble-ai/chatterbox) (open source, MIT). It runs
  on your PC for free. An NVIDIA graphics card makes it fast; without one it works, but slowly.
- **Open source:** the app is the plain Python files you can read here.

## What you need

- Windows 10 or 11
- A paid Claude plan (Pro or Max)
- Ideally an NVIDIA graphics card. About 10 GB of free disk space.

---

## Install: the easy way

1. Download **Briefing-Setup.exe** from the [Releases](../../releases) page of this project.
2. Double-click it. Windows shows a blue **"Windows protected your PC"** screen, because the
   installer isn't signed with a paid certificate. Click **More info**, then **Run anyway**.
3. Click **Next**. Setup downloads Python, the voice and everything else from the official
   sources. This takes 15–30 minutes, and you can watch the progress. If it stops, run it again:
   it continues where it left off.
4. At the end, leave **Log in to Claude now** ticked and click **Finish**. In the window that
   opens, choose a theme, pick your Claude account (subscription) and sign in in the browser.
   Then type `/exit` and close the window.

Double-click **Briefing** on your desktop. Your presets and briefings are in
`Documents\Briefing`. To remove it: **Settings → Apps → Briefing → Uninstall**. Your presets
and briefings stay.

If Windows blocks the installer with no "Run anyway" option, **Smart App Control** is turned on.
It only allows signed software, so use the manual install below instead.

---

## Install manually (alternative, about 20 minutes)

### 1. Get the files

On the GitHub page, click the green **Code** button, then **Download ZIP**. Unzip it, and move
the folder to your Documents folder. Rename it to `briefing`, so it's at
`Documents\briefing`. (If you use git: `git clone` it there instead.)

### 2. Install the three tools

Open **Terminal** (or PowerShell) from the Start menu and paste these lines one at a time.
Accept any prompts.

```
winget install -e --id Anaconda.Miniconda3
winget install -e --id Gyan.FFmpeg
winget install -e --id Anthropic.ClaudeCode
```

These are Python (via Miniconda), ffmpeg for MP3 output, and Anthropic's official Claude Code.

### 3. Log in to Claude Code

Close the Terminal and open a **new** one, so it finds the new tools. Then type:

```
claude
```

Log in with your Claude account in the browser window that opens. Once you're back in the
Terminal and see Claude's prompt, type `/exit`.

### 4. Set up Python and the voice

Open **Anaconda Prompt (miniconda3)** from the Start menu and paste these lines one at a time:

```
cd %USERPROFILE%\Documents\briefing
conda create -y -n briefing -c conda-forge --override-channels python=3.11
conda activate briefing
pip install -r requirements.txt
```

The last one downloads a few GB and takes a while.

**If you have an NVIDIA card**, also run this line. Pip warns that Chatterbox wants a different
torch version, and that warning is safe to ignore:

```
pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu128
```

### 5. Create the desktop icon

Still in the same window:

```
python app.py --make-shortcut
```

That's it. Double-click **Briefing** on your desktop.

---

## Using the app

The app opens in your browser but runs entirely on your PC.

- **New briefing:** type a question or pick a preset, choose the language, length and speed,
  then press **Generate briefing**.
- **Your own documents:** upload transcripts or reports (txt, md, pdf, docx, html). Choose
  **Only my sources**, so Claude uses nothing else, or **My sources + web for gaps**.
- **Library:** replays past briefings. You can edit a script there and re-render the audio.
- **Quit app** closes it.

The first briefing after starting takes a little longer while the voice model loads. The very
first one also downloads the voice model (a few GB). Briefings are saved in the `briefings`
folder, and if something goes wrong, the details are in `app.log`.

## Presets: make it yours

On first start the app copies `presets.example.toml` to **`presets.toml`**. That file is yours:
open it in Notepad to change the defaults or add briefings you run often. For example, put
your own holdings in the "Portfolio recap" preset, or change `listener` to describe yourself.
Updates never overwrite it.

The rules for editing it:

- A preset starts with a name in square brackets. Names with spaces need quotes:
  `["My preset"]`.
- Text goes between `"..."`. Text spanning several lines goes between `"""` and `"""`.
- If the app won't start after an edit, it shows a popup with the line that has the typo.

| Setting | What it does |
|---|---|
| `topic` | The question |
| `focus` | Angle or extra instructions for the research |
| `minutes` | Target length (~150 spoken words per minute) |
| `lang` | Language of the briefing *and* the voice: `en`, `nl`, `fr`, `de` and 19 more |
| `listener` | Who it's for. This sets the depth and tone |
| `speed` | 1.0 is natural pace; 0.8 is 20% slower |
| `voice` | A 5–15 s clean recording to clone, e.g. `"voices/me.wav"` |
| `copy_to` | Also drop the MP3 into a folder synced to your phone |

## Updating

**Installed with Briefing-Setup.exe:** download the new version and run it. It only replaces
the app; your `presets.toml`, briefings and voices stay as they are.

**Installed manually:** download the ZIP again and copy its files over your `briefing` folder.
Your presets, briefings and voices aren't in the ZIP, so they stay as they are. With git: `git pull`.

---

## Command line (optional)

In Anaconda Prompt, after `cd %USERPROFILE%\Documents\briefing` and `conda activate briefing`:

```
python briefing.py "What happened at ASML's results and how did the market react?"
python briefing.py "Belgian housing market outlook" --minutes 3
python briefing.py "Wat is er gebeurd met de Europese defensie-aandelen deze week?" --lang nl
python briefing.py --preset semis
python briefing.py "Nvidia export controls latest" --no-audio      # script only
```

| Option | What it does |
|---|---|
| `--minutes 5` | Target length |
| `--lang nl` | Language of the briefing and the voice |
| `--focus "..."` | Angle or extra instructions |
| `--voice me.wav` | Clone a voice from a 5–15 s clean recording |
| `--exaggeration` / `--cfg-weight` | Voice expressiveness / pacing (defaults 0.5 / 0.5) |
| `--speed 0.8` | Slower or faster playback |
| `--copy-to "C:\Users\you\OneDrive\Briefings"` | Also copy the MP3 to a synced folder |
| `--from-script path\script.md` | Re-render audio only, e.g. after editing the text |
| `--backend api` / `--model opus` | Switch research backend / model |

`--backend api` uses the Anthropic API instead of your subscription. Set `ANTHROPIC_API_KEY`
first. This is pay-per-use, typically a few cents to a few tens of cents per briefing.

### Every morning, automatically

Open **Task Scheduler**, create a basic task, set it to daily at 07:00 and set the action to:

```
Program:   C:\Users\<you>\miniconda3\envs\briefing\python.exe
Arguments: briefing.py --preset markets --copy-to "C:\Users\<you>\OneDrive\Briefings"
Start in:  C:\Users\<you>\Documents\briefing
```

The PC needs to be awake at that time. Point a podcast or file app on your phone at the synced
folder, and the briefing is waiting when you wake up.

---

## Troubleshooting

- **"The 'claude' command was not found":** open a new Terminal and run `claude --version`.
  If that fails, repeat step 2. If it works there but not from Task Scheduler, use the API backend.
- **Briefing fails with a Claude Code error:** run `claude -p "hi"` in a Terminal. If it asks you
  to log in, run `claude` and log in again. If you've hit your plan's usage limit, wait for it to reset.
- **Script but no audio, or CUDA errors:** run with `--device cpu` to confirm everything else
  works, then repeat the NVIDIA line in step 4.
- **Check that Python sees your graphics card:**
  `python -c "import torch; print(torch.cuda.is_available())"` should print `True`.
- **MP3 missing, WAV instead:** ffmpeg isn't installed or isn't found. Repeat step 2 and restart the app.
- **Odd pronunciations of numbers or tickers:** edit the script in the Library tab and re-render.
- **Claude ignored the format:** the raw answer is saved as `raw_response.txt` in the briefing's folder.

## Voice tips

- English uses the main Chatterbox model; other languages use Chatterbox Multilingual.
- For a voice to clone, use clean speech with no music, in the **same language** as the briefing.
  Otherwise the accent carries over. If it does, try `--cfg-weight 0`.
- Speech sounds rushed? Lower `cfg_weight` to about 0.3. For livelier delivery, raise
  `exaggeration` to about 0.7.
- Chatterbox embeds an inaudible watermark in everything it generates. This is by design.

---

## Building the installer

The installer is an [NSIS](https://nsis.sourceforge.io) script in `installer/`. It installs for
the current user only (no admin rights): the app in `Documents\Briefing`, Python and its packages
in `%LOCALAPPDATA%\Briefing`, and ffmpeg and Claude Code through winget. The package versions are
pinned in `installer/lock-*.txt`. It picks the CUDA 12.8 build of PyTorch for NVIDIA cards (12.6
for older ones), or the CPU build.

To build it: put the Windows `uv.exe` from [Astral](https://github.com/astral-sh/uv/releases)
in `installer/`, then run `makensis installer/briefing.nsi`.
