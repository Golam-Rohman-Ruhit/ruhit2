"""Offline speech-to-text with faster-whisper (GPU when available).

Running STT here (instead of the browser SpeechRecognition API) is what lets
Ruhit 2 listen continuously from the desktop app: no Chrome/Edge tab, no
Google speech endpoint, and Bengali works reliably.

WHISPER_MODEL selects the size (tiny|base|small|medium|large-v3). `large-v3` is
the default: it is the first size that transcribes Bengali reliably, and
on the RTX 3060 it runs several times faster than real time.
"""

from __future__ import annotations


import os
import threading
from pathlib import Path
from typing import Optional

_model = None
_lock = threading.Lock()
_model_name = os.environ.get("WHISPER_MODEL", "large-v3")

# Bias the decoder toward the assistant's own name and both scripts; without
# this, "Ruhit 2" is transcribed as "Rew it too" and the wake word never fires.
_INITIAL_PROMPT = (
    "Ruhit 2. Ruhit two. রুহিত ২. রুহিত দুই. "
    "Bengali and English conversation with a desktop assistant."
)


def _prepare_cuda_dlls() -> bool:
    """Expose the pip-installed cuBLAS/cuDNN DLLs to ctranslate2 on Windows.

    The ``nvidia.*`` distributions ship as namespace packages whose ``__file__``
    is None here, so the DLL directories are located on disk (relative to this
    interpreter's site-packages) and pre-loaded explicitly — ctranslate2 opens
    them by bare name and otherwise fails with "cublas64_12.dll not found".
    """
    if os.name != "nt":
        return True

    import glob
    import sysconfig

    bases = {
        sysconfig.get_paths().get("purelib", ""),
        sysconfig.get_paths().get("platlib", ""),
        str(Path(__file__).resolve().parents[1] / "Lib" / "site-packages"),
    }
    dll_dirs: list[str] = []
    for base in bases:
        if not base:
            continue
        dll_dirs.extend(glob.glob(os.path.join(base, "nvidia", "*", "bin")))

    found = False
    for dll_dir in dll_dirs:
        try:
            os.add_dll_directory(dll_dir)
        except (AttributeError, OSError):
            pass
        os.environ["PATH"] = dll_dir + os.pathsep + os.environ.get("PATH", "")
        found = True

    # Force-load the runtime so ctranslate2's later lookup succeeds.
    if found:
        import ctypes

        for dll_dir in dll_dirs:
            for name in ("cublasLt64_12.dll", "cublas64_12.dll", "cudnn64_9.dll"):
                candidate = os.path.join(dll_dir, name)
                if os.path.isfile(candidate):
                    try:
                        ctypes.WinDLL(candidate)  # noqa: F841
                    except OSError:
                        pass
    return found


def _load():
    """Load the Whisper model once, reusing any cached download."""
    global _model
    if _model is not None:
        return _model
    with _lock:
        if _model is not None:
            return _model

        _prepare_cuda_dlls()
        from faster_whisper import WhisperModel

        device, compute = "cpu", "int8"
        try:
            import ctranslate2

            if ctranslate2.get_cuda_device_count() > 0:
                device, compute = "cuda", "float16"
        except Exception:
            pass

        # Try the requested size, then step down: a laptop GPU that cannot
        # hold large-v3 should still give usable Bengali rather than failing.
        candidates = [_model_name] + [
            size for size in ("medium", "small", "base") if size != _model_name
        ]
        last_error: Exception | None = None
        for size in candidates:
            for dev, comp in ((device, compute), ("cpu", "int8")):
                try:
                    _model = WhisperModel(size, device=dev, compute_type=comp)
                    print(f"[stt] whisper {size} on {dev} ({comp})")
                    return _model
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    print(f"[stt] {size} on {dev} failed: {exc}")
        raise RuntimeError(f"no Whisper model could be loaded: {last_error}")
    return _model


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except ImportError:
        return False


def warm_up() -> None:
    """Load the model in the background so the first utterance is fast."""
    try:
        _load()
    except Exception as exc:  # pragma: no cover - best effort
        print(f"[stt] warm-up failed: {exc}")


def transcribe(path: str | Path, language: Optional[str] = None) -> dict:
    """Transcribe an audio file, auto-detecting English vs Bengali."""
    model = _load()

    kwargs = {
        "vad_filter": True,
        "beam_size": 2,
        "initial_prompt": _INITIAL_PROMPT,
        "condition_on_previous_text": False,
    }
    if language in ("en", "bn"):
        kwargs["language"] = language

    segments, info = model.transcribe(str(path), **kwargs)
    text = "".join(segment.text for segment in segments).strip()
    detected = info.language

    # Whisper often guesses a neighbouring language for short Bengali clips;
    # the script itself is decisive, so trust the characters over the label.
    if any("ঀ" <= ch <= "৿" for ch in text):
        detected = "bn"

    return {
        "text": text,
        "language": detected,
        "language_probability": round(float(info.language_probability or 0.0), 3),
    }
