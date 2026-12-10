"""Used by the installer: download the Chatterbox voice model now, so the first briefing starts quickly."""
import sys

try:
    from chatterbox.tts import ChatterboxTTS

    ChatterboxTTS.from_pretrained("cpu")
    print("Voice model downloaded.")
except Exception as e:  # noqa: BLE001
    # Not fatal: the app downloads it on the first briefing instead.
    print(f"Voice model not downloaded yet ({e}). It will download on the first briefing.")
sys.exit(0)
