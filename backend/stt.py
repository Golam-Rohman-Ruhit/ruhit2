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

# Bengali-specialised model (whisper-large-v2 fine-tuned on Bengali, WER ~11%
# vs ~40-55% for multilingual Whisper). Built once with ctranslate2 and loaded
# only when it exists, so a missing model never breaks voice input.
_BENGALI_DIR = Path(__file__).resolve().parents[1] / "models" / "whisper-large-v2-bn"
_bengali_model = None
_bengali_lock = threading.Lock()


def bengali_available() -> bool:
    return (_BENGALI_DIR / "model.bin").is_file()


def _load_bengali():
    global _bengali_model
    if _bengali_model is not None:
        return _bengali_model
    with _bengali_lock:
        if _bengali_model is not None:
            return _bengali_model
        _prepare_cuda_dlls()
        from faster_whisper import WhisperModel

        for device, compute in (("cuda", "int8_float16"), ("cpu", "int8")):
            try:
                _bengali_model = WhisperModel(str(_BENGALI_DIR), device=device, compute_type=compute)
                print(f"[stt] bengali model on {device} ({compute})")
                return _bengali_model
            except Exception as exc:  # noqa: BLE001
                print(f"[stt] bengali model on {device} failed: {exc}")
    return _bengali_model

# Bias the decoder toward the assistant's own name and both scripts; without
# this, "Ruhit 2" is transcribed as "Rew it too" and the wake word never fires.
_INITIAL_PROMPT = ("রুহিত ২। Ruhit two. ডেস্কটপ ফাইল ফোল্ডার খোলো বন্ধ করো দেখাও শোনো বলো লিখো পড়ো সার্চ করো গুগল ব্রাউজার ইমেইল মেসেজ হোয়াটসঅ্যাপ আবহাওয়া আজকের খবর সময় কত মনে রাখো কাজ করো বাংলা ইংরেজি")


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
                device, compute = "cuda", "int8_float16"
        except Exception:
            pass

        # Try the requested size, then step down: a laptop GPU that cannot
        # hold large-v3 should still give usable Bengali rather than failing.
        candidates = [_model_name] + [
            size for size in ("large-v3-turbo", "medium", "small", "base") if size != _model_name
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


# Whisper routinely labels short Bengali clips as Hindi/Nepali/Marathi and then
# emits Devanagari. Content is right, script is wrong — so any Indic guess is
# resolved to the user's language (Bengali) before decoding.
_INDIC = {"bn", "hi", "ur", "as", "or", "ne", "mr", "sa", "pa", "gu", "ta", "te", "kn", "ml", "si"}
_DEFAULT_INDIC = os.environ.get("ASSISTANT_LANG", "bn")


def _decide_language(model, audio) -> Optional[str]:
    """Pick the decoding language from Whisper's audio language probe."""
    try:
        top, _prob, _all_probs = model.detect_language(audio=audio[: 16000 * 3])
    except Exception:
        return None

    if top in _INDIC:
        return _DEFAULT_INDIC if _DEFAULT_INDIC in _INDIC else "bn"
    if top == "en":
        return "en"
    return top or None


def transcribe(path: str | Path, language: Optional[str] = None) -> dict:
    """Transcribe an audio file, auto-detecting English vs Bengali."""
    model = _load()

    # Decode once: the language probe and the transcription share the array.
    audio = None
    try:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(str(path), sampling_rate=16000)
    except Exception:
        audio = None

    if language not in ("en", "bn"):
        language = _decide_language(model, audio) if audio is not None else None

    if os.environ.get("BN_MODEL", "1") == "1" and bengali_available() and language == _DEFAULT_INDIC:
        specialised = _load_bengali()
        if specialised is not None:
            model = specialised

    kwargs = {
        "vad_filter": False,  # the client already trims to speech; VAD here costs ~350 ms
        "beam_size": 2,
        "initial_prompt": _INITIAL_PROMPT,
        "condition_on_previous_text": False,
        # Whisper loves to invent text on silence/noise; these thresholds make
        # it return nothing instead of a plausible-looking hallucination.
        "temperature": 0.0,
        "no_speech_threshold": 0.6,
        "log_prob_threshold": -1.0,
        "compression_ratio_threshold": 2.4,
        # Kill the "word word word word" loop Whisper falls into on noise.
        "no_repeat_ngram_size": 3,
        "hallucination_silence_threshold": 0.5,
    }
    if language:
        kwargs["language"] = language

    segments, info = model.transcribe(audio if audio is not None else str(path), **kwargs)
    text = "".join(segment.text for segment in segments).strip()

    # Drop degenerate output: the same bigram repeated over and over is a
    # hallucination loop on noise, not speech.
    words = text.split()
    if len(words) >= 8:
        bigrams = list(zip(words, words[1:]))
        most_common = max((bigrams.count(b) for b in set(bigrams)), default=0)
        if most_common >= 5:
            print(f"[stt] dropped repetitive hallucination: {text[:60]!r}")
            text = ""

    # The decoder sometimes appends its own prompt to the transcript.
    for echo in (
        "Bengali and English conversation with a desktop assistant.",
        "Ruhit 2. Ruhit two.",
        "রুহিত ২। রুহিত দুই।",
        "রুহিত ২।",
    ):
        text = text.replace(echo, " ")
    text = " ".join(text.split())
    detected = info.language

    # The script itself is decisive: Bengali or Devanagari output both mean the
    # user spoke Bengali on this install.
    if any("ঀ" <= ch <= "৿" for ch in text):
        detected = "bn"
    elif any("ऀ" <= ch <= "ॿ" for ch in text) and _DEFAULT_INDIC == "bn":
        detected = "bn"

    return {
        "text": text,
        "language": detected,
        "language_probability": round(float(info.language_probability or 0.0), 3),
    }
