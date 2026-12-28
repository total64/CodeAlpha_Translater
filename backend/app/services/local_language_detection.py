from __future__ import annotations

import re
from typing import Optional

from app.core.config import get_settings
from app.providers.base import DetectionOutput

try:
    from pathlib import Path

    import py3langid.langid as _langid_mod  # type: ignore

    _LANGID_MODEL_PATH = Path(_langid_mod.__file__).parent / _langid_mod.MODEL_FILE
    _LANGID_IDENTIFIER = _langid_mod.LanguageIdentifier.from_model_file(
        _LANGID_MODEL_PATH, norm_probs=True
    )
except Exception:
    _LANGID_IDENTIFIER = None

_TRADITIONAL_HAN_MARKERS = set("繁體臺歡迎們這為來學國書時點說經開關長見進還對過發實業譯語")
_SIMPLIFIED_HAN_MARKERS = set("简体台欢迎们这为来学国书时点说经开关长见进还对过发实业译语")

# Languages with strong function-word signatures for fast offline fallback
# (especially important for Afaan Oromo 'om', which py3langid does not cover).
_WORD_PROFILES: dict[str, set[str]] = {
    "da": {"og", "er", "det", "en", "et", "jeg", "ikke", "med", "til", "på"},
    "de": {"der", "die", "das", "und", "ist", "ein", "eine", "ich", "nicht", "mit", "hallo", "danke", "bitte", "wie", "geht", "guten"},
    "en": {
        "the", "and", "is", "are", "was", "were", "have", "has", "that", "with", "this", "you", "your", "for",
        "hello", "thanks", "thank", "please", "good", "morning", "evening", "world", "in", "on", "at",
        "as", "from", "into", "during", "across", "between", "within", "about", "after", "before",
        "their", "these", "those", "which", "who", "than", "also", "many", "more", "people", "how", "today",
    },
    "es": {
        "el", "la", "los", "las", "una", "de", "y", "es", "que", "en", "por", "para", "con",
        "hola", "gracias", "buenos", "entre", "durante", "desde", "hacia", "también", "sobre",
        "sus", "del", "al", "porque", "ellos", "estas", "este", "más", "muchos", "cómo", "estás", "días",
    },
    "fi": {"ja", "on", "että", "ei", "oli", "ovat", "minä", "sinä", "kun", "myös", "hei", "kiitos"},
    "fr": {
        "le", "la", "les", "une", "des", "et", "est", "que", "qui", "dans", "pour", "avec",
        "vous", "bonjour", "comment", "allez", "aujourd", "hui", "merci", "salut",
        "à", "de", "notre", "votre", "bienvenue", "decouvrez", "découvrez",
        "belle", "ville", "profitez", "visite", "nous", "suis", "tout", "monde",
    },
    "it": {"il", "gli", "una", "di", "e", "che", "non", "per", "con", "sono", "ciao", "grazie", "come", "stai", "buongiorno"},
    "nl": {"het", "een", "en", "is", "dat", "niet", "van", "voor", "met", "zijn", "dank", "hallo", "goedemorgen"},
    "no": {"og", "er", "det", "en", "et", "jeg", "ikke", "med", "til", "på", "hvordan", "takk"},
    "om": {
        "akkam", "jirtu", "jirta", "nagaan", "dhufte", "galatoomi", "maal", "maaltu", "jira",
        "akkamitti", "nagaa", "gaarii", "barreessaa", "afaan", "oromoo", "isaan", "isaanii",
        "akka", "hawaasa", "hawaasni", "keessa", "irratti", "kana", "kuni", "kun", "barnoota",
        "dubbachuun", "natti", "tola", "baay", "dhuguma", "har", "ganama", "bishaan", "mana",
        "biyya", "fayyaa", "qabxii", "amala", "madaalliin", "dhuunfaa", "gurguddoo", "waliigaltee",
        "tasgabbii", "miiraa", "hunda", "fayyadama", "fayyadamuun", "deeggaran", "addunyaa",
    },
    "pl": {"jest", "nie", "się", "że", "jak", "oraz", "dla", "przez", "czy", "cześć", "dziękuję"},
    "pt": {"os", "as", "uma", "de", "e", "é", "que", "não", "para", "com", "obrigado", "olá", "você", "bom", "dia"},
    "ro": {"este", "sunt", "și", "în", "pentru", "care", "cu", "la", "nu", "mulțumesc", "bună"},
    "so": {"waa", "iyo", "oo", "ka", "ku", "soo", "dhawaada", "subax", "wanaagsan", "sideen", "caawin", "karaa", "maanta", "mahadsanid", "nabad"},
    "sw": {"na", "ya", "kwa", "ni", "wa", "habari", "asubuhi", "karibu", "kwenye", "asante", "hujambo", "sana", "letu", "zetu"},
    "tl": {"ang", "ng", "sa", "mga", "magandang", "umaga", "salamat", "kamusta", "aming", "iyon", "ito", "po", "naman"},
    "id": {"yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan", "selamat", "pagi", "terima", "kasih", "tidak"},
    "tr": {"ve", "bir", "bu", "için", "ile", "değil", "çok", "nasıl", "merhaba", "ben", "teşekkür"},
    "vi": {"là", "của", "và", "các", "trong", "không", "cho", "với", "xin", "chào", "cảm", "ơn"},
    "ha": {"da", "na", "ne", "ce", "ba", "sannu", "ina", "kwana", "yaya", "nagode", "lafiya"},
    "yo": {"ni", "ti", "awọn", "ṣe", "pẹlu", "ẹ", "kaaro", "bawo", "ọjọ", "o", "dara"},
    "ig": {"na", "nke", "bụ", "maka", "ndi", "ndị", "kedu", "daalụ", "ụtụtụ", "ọma"},
    "ru": {"и", "в", "не", "на", "что", "это", "как", "для", "они", "привет", "спасибо"},
    "uk": {"і", "ї", "є", "не", "це", "що", "як", "для", "привіт", "вони", "дякую"},
}

# Map py3langid ISO codes to AbayaAI catalogue BCP 47 codes
_LANGID_CODE_MAP: dict[str, str] = {
    "zh": "zh-Hans",
    "nb": "no",
    "jw": "jv",
    "iw": "he",
}

_TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def _script_language(text: str) -> Optional[tuple[str, float]]:
    letters = [char for char in text if char.isalpha()]
    if not letters:
        return None

    script_counts: dict[str, int] = {}
    for char in letters:
        point = ord(char)
        if 0x3040 <= point <= 0x30FF:
            script = "ja"
        elif 0xAC00 <= point <= 0xD7AF:
            script = "ko"
        elif 0x4E00 <= point <= 0x9FFF:
            script = "zh-Hans"
        elif 0x1200 <= point <= 0x137F:
            script = "Ethiopic"
        elif 0x0600 <= point <= 0x06FF:
            script = "Arabic"
        elif 0x0400 <= point <= 0x052F:
            script = "Cyrillic"
        elif 0x0370 <= point <= 0x03FF:
            script = "el"
        elif 0x0590 <= point <= 0x05FF:
            script = "he"
        elif 0x0900 <= point <= 0x097F:
            script = "Devanagari"
        elif 0x0980 <= point <= 0x09FF:
            script = "bn"
        elif 0x0A00 <= point <= 0x0A7F:
            script = "pa"
        elif 0x0A80 <= point <= 0x0AFF:
            script = "gu"
        elif 0x0B00 <= point <= 0x0B7F:
            script = "or"
        elif 0x0B80 <= point <= 0x0BFF:
            script = "ta"
        elif 0x0C00 <= point <= 0x0C7F:
            script = "te"
        elif 0x0C80 <= point <= 0x0CFF:
            script = "kn"
        elif 0x0D00 <= point <= 0x0D7F:
            script = "ml"
        elif 0x0D80 <= point <= 0x0DFF:
            script = "si"
        elif 0x0E00 <= point <= 0x0E7F:
            script = "th"
        elif 0x0E80 <= point <= 0x0EFF:
            script = "lo"
        elif 0x0F00 <= point <= 0x0FFF:
            script = "bo"
        elif 0x1000 <= point <= 0x109F:
            script = "my"
        elif 0x10A0 <= point <= 0x10FF:
            script = "ka"
        elif 0x0530 <= point <= 0x058F:
            script = "hy"
        elif 0x1780 <= point <= 0x17FF:
            script = "km"
        elif 0x1400 <= point <= 0x167F:
            script = "iu"
        elif 0x2D30 <= point <= 0x2D7F:
            script = "zgh"
        elif 0xABC0 <= point <= 0xABFF:
            script = "mni-Mtei"
        elif 0x1C50 <= point <= 0x1C7F:
            script = "sat"
        elif 0x07C0 <= point <= 0x07FF:
            script = "nqo"
        elif 0x0700 <= point <= 0x074F:
            script = "syr"
        else:
            continue
        script_counts[script] = script_counts.get(script, 0) + 1

    if not script_counts:
        return None
    for language in ("ja", "ko"):
        if language in script_counts:
            return language, script_counts[language] / len(letters)

    script, count = max(script_counts.items(), key=lambda item: item[1])
    confidence = count / len(letters)
    if confidence < 0.25:
        return None

    if script == "Arabic":
        if any(char in text for char in "ٹڈڑںے"):
            return "ur", confidence
        if any(char in text for char in "پچژگ"):
            return "fa", confidence
        if any(char in text for char in "ڕڵێۆ"):
            return "ckb", confidence
        return "ar", confidence

    if script == "Cyrillic":
        if any(char in text.lower() for char in "іїєґ"):
            return "uk", confidence
        return "ru", confidence

    if script == "Ethiopic":
        # Tigrinya distinctively uses ቐ/ቘ/ቚ/ቛ/ቜ/቞/ኸ/ኹ/ኺ/ኻ/ኼ/ኽ/ኾ frequently
        if any(char in text for char in "ቐቑቒቓቔቕቖኸኹኺኻኼኽኾ"):
            return "ti", round(min(confidence, 0.9), 3)
        return "am", round(min(confidence, 0.85), 3)

    if script == "zh-Hans":
        trad_hits = sum(1 for ch in text if ch in _TRADITIONAL_HAN_MARKERS)
        simp_hits = sum(1 for ch in text if ch in _SIMPLIFIED_HAN_MARKERS)
        if trad_hits > simp_hits:
            return "zh-Hant", confidence
        return "zh-Hans", confidence

    if script == "Devanagari":
        # Let py3langid distinguish Hindi/Marathi/Nepali when available
        if _LANGID_IDENTIFIER is not None:
            try:
                lang, prob = _LANGID_IDENTIFIER.classify(text)
                if lang in ("hi", "mr", "ne") and float(prob) >= 0.45:
                    return lang, round(min(confidence, float(prob)), 3)
            except Exception:
                pass
        return "hi", round(min(confidence, 0.78), 3)

    return script, confidence


def _detect_via_langid(sample: str) -> Optional[DetectionOutput]:
    """Use py3langid with calibrated normalized probabilities (offline, zero rate limits)."""
    if _LANGID_IDENTIFIER is None or len(sample) < 6:
        return None
    try:
        lang, prob = _LANGID_IDENTIFIER.classify(sample)
        score = float(prob)
        if not lang or lang in ("zxx", "und"):
            return None
        if score < 0.65:
            return None
        tokens = _TOKEN_RE.findall(sample)
        if len(tokens) == 1 and len(tokens[0]) < 4:
            return None
        if len(tokens) <= 2 and all(len(t) <= 3 for t in tokens):
            return None
        mapped = _LANGID_CODE_MAP.get(lang, lang)
        if lang == "zh" and any(ch in _TRADITIONAL_HAN_MARKERS for ch in sample):
            mapped = "zh-Hant"
        return DetectionOutput(language_code=mapped, confidence=round(score, 3), provider_slug="local")
    except Exception:
        return None


def _detect_via_word_profiles(sample: str) -> Optional[DetectionOutput]:
    tokens = set(_TOKEN_RE.findall(sample.lower()))
    if not tokens:
        return None
    scores = {
        language: len(tokens.intersection(profile))
        for language, profile in _WORD_PROFILES.items()
    }
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    language, score = ranked[0]
    runner_up_score = ranked[1][1]
    if score == 0 or score == runner_up_score:
        return None

    unique_hits = [
        token
        for token in tokens
        if len(token) >= 4
        and token in _WORD_PROFILES[language]
        and all(token not in profile for other, profile in _WORD_PROFILES.items() if other != language)
    ]
    if score < 2 and not unique_hits:
        return None

    margin = score - runner_up_score
    confidence = min(0.92, 0.5 + score * 0.06 + margin * 0.05)
    if score < 2:
        confidence = min(confidence, 0.68)
    return DetectionOutput(
        language_code=language,
        confidence=round(confidence, 3),
        provider_slug="local",
    )


def detect_language_locally(text: str) -> Optional[DetectionOutput]:
    """Detect languages offline with zero network calls or rate limits.

    Priority:
      1. Distinctive Unicode script analysis (Ethiopic, Arabic/Urdu/Persian/Sorani, Cyrillic, Han,
         Japanese, Korean, Hebrew, Greek, Indic scripts, Thai, Lao, Khmer, Myanmar, Armenian, Georgian, etc.)
      2. Function-word profiles for strong multi-word hits — prioritizes Afaan Oromo ('om'),
         Somali ('so'), Swahili ('sw'), etc., which statistical models sometimes confuse with English/Italian.
      3. py3langid 97-language statistical n-gram model (when installed).
    """
    sample = text.strip()[: get_settings().max_text_length]
    if not sample:
        return None

    script_result = _script_language(sample)
    if script_result:
        code, confidence = script_result
        return DetectionOutput(
            language_code=code,
            confidence=round(confidence, 3),
            provider_slug="local",
        )

    profile_result = _detect_via_word_profiles(sample)
    if profile_result and (
        profile_result.language_code == "om"
        or (profile_result.confidence or 0) >= 0.68
    ):
        return profile_result

    langid_result = _detect_via_langid(sample)
    if langid_result:
        return langid_result

    return profile_result
