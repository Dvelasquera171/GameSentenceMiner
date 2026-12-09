"""Whether text is written in the configured target language's script."""

import re

from GameSentenceMiner.util.config.configuration import get_config

# Scripts a line in these target languages contains; text without them (URLs, paths, keys,
# English captions) is not a reading line.
TARGET_SCRIPTS = {
    "ja": re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f]"),
    "zh": re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]"),
    "ko": re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]"),
}


def target_language(config=None) -> str:
    config = config or get_config()
    return str(getattr(config.general, "target_language", "") or "").lower().split("-")[0]


def is_target_language_text(text: str, language: str | None = None) -> bool:
    language = target_language() if language is None else language
    script = TARGET_SCRIPTS.get(language)
    return script is None or bool(script.search(text or ""))
