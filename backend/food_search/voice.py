"""Voice: a spoken question -> text (Gemini hears Khmer and English), and an answer -> speech (two edge-tts
Khmer voices, female and male, that read Khmer and English).
Nothing is stored or logged: the audio is processed in memory and dropped."""
import asyncio
import hashlib
import html
import logging
import re
from collections import OrderedDict

from .config import GEMINI_API_KEY, LLM_TIMEOUT_S, STT_MODEL, VOICE_ENABLED, VOICES
from .llm import MODELS, safe_error
from .search import KHMER_RE

log = logging.getLogger("food_search.voice")

GENDERS = ("female", "male")
SPOKEN_MAX_CHARS = 350                       # a spoken answer is short: the rest stays readable as text
AUDIO_TYPES = {"audio/ogg", "audio/opus", "audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp3",
               "audio/aac", "audio/flac", "audio/aiff", "audio/mp4", "audio/x-m4a", "audio/webm"}
STT_PROMPT = ("Transcribe this voice message exactly as spoken. It is Khmer (ភាសាខ្មែរ) or English, about food or "
              "places to eat in Cambodia. Write Khmer in Khmer script and English in English, never translate. "
              "Reply with the transcript only, nothing else. If there is no speech, reply with nothing.")


def available() -> bool:
    return bool(VOICE_ENABLED)


def valid_gender(gender) -> str:
    return gender if gender in GENDERS else "female"


# ======================= speech -> text =======================

def stt_models() -> list:
    """Gemini models that may transcribe: STT_MODEL, else the Gemini models of LLM_MODELS. The full models come first:
    the "lite" one slips on Khmer (tested: "អាម៉ុក" came back as "អាមុុក")."""
    listed = [m["model"] for m in MODELS if m["provider"] == "gemini"]
    return [STT_MODEL] if STT_MODEL else sorted(listed, key=lambda m: "lite" in m.lower())[:3]


def transcribe(audio: bytes, mime: str = "audio/ogg") -> str:
    """The words in a voice message ('' = nothing heard). Raises RuntimeError when no model could be asked."""
    if not GEMINI_API_KEY or not stt_models():
        raise RuntimeError("no speech-to-text model is set up")
    mime = (mime or "audio/ogg").split(";")[0].strip().lower()
    mime = mime if mime in AUDIO_TYPES else "audio/ogg"
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=LLM_TIMEOUT_S * 3 * 1000))
    part = types.Part.from_bytes(data=audio, mime_type=mime)
    for model in stt_models():
        try:
            resp = client.models.generate_content(
                model=model, contents=[STT_PROMPT, part],
                config=types.GenerateContentConfig(temperature=0, max_output_tokens=512))
            return re.sub(r"\s+", " ", (resp.text or "").strip().strip('"“”'))[:500]
        except Exception as e:                         # busy, quota, bad audio, ...: try the next model
            log.warning("transcribe with %s failed (%s)", model, safe_error(e))
    raise RuntimeError("speech-to-text failed")


# ======================= text -> speech =======================

def speakable(text) -> str:
    """What is read aloud: no HTML, markdown, links or emoji; at most SPOKEN_MAX_CHARS, cut at a sentence end."""
    t = html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)                    # [label](url) -> label
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[*_`#>|~]+", " ", t)
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d]", " ", t)   # emoji and pictographs
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= SPOKEN_MAX_CHARS:
        return t
    cut = t[:SPOKEN_MAX_CHARS]
    end = max(cut.rfind(". "), cut.rfind("។"), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1].strip() if end > SPOKEN_MAX_CHARS // 3 else cut.rsplit(" ", 1)[0].strip()


def spoken_summary(text, names=()) -> str:
    """The sentence to speak for an answer. A bare lead ('Here's what I found for ...') gets the first place names."""
    t = speakable(text)
    names = [str(n) for n in list(names)[:3] if n]
    if names and len(t) < 170:
        t = speakable(f"{t} " + ", ".join(f"{i}. {n}" for i, n in enumerate(names, 1)))
    return t


SCRIPT_RUN_RE = re.compile(r"[\u1780-\u17ff\u19e0-\u19ff]+|[A-Za-z][A-Za-z'’\-]*|[^A-Za-z\u1780-\u17ff\u19e0-\u19ff]+")
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
NUMBER_RE = re.compile(r"(?<![\w.])(\+?0\d{1,3}(?:[ -]\d{2,4})+|\+\d[\d -]{6,}\d)(?!\d)"     # a phone number
                       r"|(?<![\w.])(\d{1,2}):(\d\d)(?!\d)"                               # a time
                       r"|\$\s?(\d+)(?:\.(\d\d))?(?!\d)"                                     # a price
                       r"|\d+(?:\.\d+)?")


def number_words(n: int) -> str:
    """42 -> 'forty-two', 1200 -> 'one thousand two hundred' (0 .. 999,999)."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return ONES[n // 100] + " hundred" + (" " + number_words(n % 100) if n % 100 else "")
    return number_words(n // 1000) + " thousand" + (" " + number_words(n % 1000) if n % 1000 else "")


def say_number(m) -> str:
    """One number as English words: '4.5' -> 'four point five', '7:30' -> 'seven thirty', '7:00' -> 'seven',
    '$5.50' -> 'five dollars fifty',
    a phone number ('012 345 678') or a long code -> digit by digit."""
    if m.group(1):
        plus = "plus " if m.group(1).startswith("+") else ""
        return plus + ", ".join(" ".join(ONES[int(d)] for d in g) for g in re.findall(r"\d+", m.group(1)))
    if m.group(2):
        h, mins = int(m.group(2)), int(m.group(3))
        return number_words(h) + ("" if not mins else " oh " + ONES[mins] if mins < 10 else " " + number_words(mins))
    if m.group(4):
        dollars, cents = int(m.group(4)), int(m.group(5) or 0)
        said = number_words(dollars) + (" dollar" if dollars == 1 else " dollars")
        return said + (" " + number_words(cents) if cents else "")
    whole, _, frac = m.group().partition(".")
    if (len(whole) > 1 and whole.startswith("0")) or len(whole) > 6:
        said = " ".join(ONES[int(d)] for d in whole)
    else:
        said = number_words(int(whole))
    return said + (" point " + " ".join(ONES[int(d)] for d in frac) if frac else "")


def spoken_text(text) -> str:
    """The text as the voice should read it. The voices are Khmer voices: they read English words well but say the
    digits of an English sentence in Khmer (tested: "10 pm" was heard as "11pm"), so the numbers in the English parts
    become English words. Digits after Khmer words stay digits and are read in Khmer."""
    out, lang = [], None
    for m in SCRIPT_RUN_RE.finditer(str(text)):
        piece = m.group()
        if KHMER_RE.match(piece):
            lang = "kh"
        elif piece[0].isascii() and piece[0].isalpha():
            lang = "en"
        elif lang != "kh":                    # numbers and marks after English, or at the start before any words
            nxt = str(text)[m.end():m.end() + 1]
            if lang == "en" or not KHMER_RE.match(nxt):
                piece = NUMBER_RE.sub(say_number, re.sub(r"(?<=\d),(?=\d{3})", "", piece))
                if piece and piece[-1].isalpha() and nxt.isascii() and nxt.isalpha():
                    piece += " "
        out.append(piece)
    return "".join(out)


_cache: "OrderedDict[str, bytes]" = OrderedDict()


async def _synth(text, voice) -> bytes:
    """The voice service sometimes returns no audio for a Khmer word glued to "?" or "។" (tested: "…អ្វី?"). The same
    text with a space before the mark, or without the final mark, is read fine, so those are tried in turn."""
    import edge_tts
    spaced = re.sub(r"(?<=\S)([?!។.]+)", r" \1", text)
    last = None
    for attempt in dict.fromkeys([text, spaced, re.sub(r"[\s?!។.]+$", "", text)]):
        audio = bytearray()
        try:
            async for chunk in edge_tts.Communicate(attempt, voice).stream():
                if chunk["type"] == "audio":
                    audio += chunk["data"]
        except edge_tts.exceptions.NoAudioReceived as e:
            last = e
            continue
        if audio:
            return bytes(audio)
    raise last or RuntimeError("no audio")


def speak(text, lang=None, gender="female") -> bytes:
    """MP3 of the text, read by the female or male voice (two Khmer voices that read Khmer and English; `lang` is
    not needed). '' text or an error -> b''. Blocking: call it from a worker thread (asyncio.to_thread)."""
    text = speakable(text)
    if not text or not available():
        return b""
    gender = valid_gender(gender)
    key = hashlib.sha1(f"{gender}|{text}".encode()).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]

    async def read_aloud():
        return await _synth(spoken_text(text), VOICES[gender])
    try:
        audio = asyncio.run(asyncio.wait_for(read_aloud(), 30))
    except Exception as e:                              # offline, the service is busy, ...
        log.warning("text-to-speech failed (%s)", safe_error(e))
        return b""
    if audio:
        _cache[key] = audio
        while len(_cache) > 50:
            _cache.popitem(last=False)
    return audio
