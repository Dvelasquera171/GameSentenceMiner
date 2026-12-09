import logging
from datetime import datetime
from typing import List, Optional

from GameSentenceMiner.util.config.configuration import (
    AI_GEMINI,
    AI_GROQ,
    AI_ZAI,
    AI_GSM_CLOUD,
    AI_LM_STUDIO,
    AI_OLLAMA,
    AI_OPENAI,
    Ai,
    get_config,
    logger,
)
from GameSentenceMiner.util.text_log import GameLine

# Suppress debug logs from httpcore
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("groq._base_client").setLevel(logging.WARNING)


def _get_ai_service_components():
    from GameSentenceMiner.ai.service import AIService, snapshot_config

    return AIService, snapshot_config


def _get_character_summary_service():
    from GameSentenceMiner.ai.features.character_summary import CharacterSummaryService

    return CharacterSummaryService


# The live log only holds the replay-buffer window, so AI context is read from the database.
CONTEXT_WINDOW_SECONDS = 12 * 3600


def _clip_context(lines, current_line, game_title):
    """A saved line's context is its clip's lines and the game it was captured in, not the live log."""
    if getattr(current_line, "clip", None):
        return current_line.clip.lines, current_line.scene or game_title
    return _stored_context(lines, current_line), game_title


def _stored_context(lines, current_line):
    """Same-game lines saved around current_line plus any live line not saved yet; the live log if it was never saved."""
    line_id = getattr(current_line, "id", None)
    if not line_id:
        return lines
    try:
        from GameSentenceMiner.util.database.db import GameLinesTable

        row = GameLinesTable.get(line_id)
        if row is None or not row.game_name or row.timestamp is None:
            return lines
        timestamp = float(row.timestamp)
        rows = GameLinesTable.get_scene_lines_between(
            row.game_name, timestamp - CONTEXT_WINDOW_SECONDS, timestamp + CONTEXT_WINDOW_SECONDS
        )
    except Exception as e:
        logger.debug(f"AI context falls back to the live log: {e}")
        return lines
    stored = [
        current_line
        if saved.id == line_id
        else GameLine(
            id=saved.id,
            text=saved.line_text or "",
            time=datetime.fromtimestamp(float(saved.timestamp)),
            prev=None,
            next=None,
            scene=saved.game_name or "",
        )
        for saved in rows
    ]
    stored_ids = {line.id for line in stored}
    unsaved = [line for line in lines if line.id not in stored_ids and line.scene in ("", row.game_name)]
    return sorted(stored + unsaved, key=lambda line: line.time)


def get_ai_prompt_result(
    lines: List[GameLine],
    sentence: str,
    current_line: GameLine,
    game_title: str = "",
    force_refresh: bool = False,
    custom_prompt=None,
) -> str:
    lines, game_title = _clip_context(lines, current_line, game_title)
    try:
        config = get_config()
        AIService, snapshot_config = _get_ai_service_components()
        snapshot = snapshot_config(config.ai, config.general)
        service = AIService(config_snapshot=snapshot, logger=logger)
        return service.translate(
            lines=lines,
            sentence=sentence,
            current_line=current_line,
            game_title=game_title,
            custom_prompt=custom_prompt,
        )
    except Exception as e:
        logger.error(
            "Error caught while trying to get AI prompt result. Check logs for more details.",
            exc_info=True,
        )
        logger.debug(e, exc_info=True)
        return ""


def get_sentence_analysis(
    lines, sentence, current_line, game_title="", mode="sentence", question="", history=None, context_lines=None
) -> str:
    lines, game_title = _clip_context(lines, current_line, game_title)
    config = get_config()
    AIService, snapshot_config = _get_ai_service_components()
    service = AIService(config_snapshot=snapshot_config(config.ai, config.general), logger=logger)
    gap_seconds = 3600.0
    if context_lines == -1:
        from GameSentenceMiner.util.config.configuration import get_stats_config

        # "Whole session" uses the same gap rule as the stats and Session Review pages.
        gap_seconds = float(get_stats_config().session_gap_seconds)
    return service.analyze(
        lines,
        sentence,
        current_line,
        game_title,
        mode=mode,
        question=question,
        history=history,
        context_lines=context_lines,
        session_gap_seconds=gap_seconds,
    )


def ai_config_changed(config: Ai, current: Optional[Ai]) -> bool:
    if not current:
        return True
    if config.provider != current.provider:
        return True
    if config.provider == AI_ZAI and (
        config.zai_api_key != current.zai_api_key
        or config.zai_model != current.zai_model
        or config.zai_backup_model != current.zai_backup_model
    ):
        return True
    if config.prompt_preset != current.prompt_preset:
        return True
    if config.provider == AI_GEMINI and (
        config.gemini_api_key != current.gemini_api_key
        or config.gemini_model != current.gemini_model
        or config.gemini_backup_model != current.gemini_backup_model
    ):
        return True
    if config.provider == AI_GROQ and (
        config.groq_api_key != current.groq_api_key
        or config.groq_model != current.groq_model
        or config.groq_backup_model != current.groq_backup_model
    ):
        return True
    if config.provider == AI_OPENAI and (
        config.open_ai_api_key != current.open_ai_api_key
        or config.open_ai_model != current.open_ai_model
        or config.open_ai_backup_model != current.open_ai_backup_model
        or config.open_ai_url != current.open_ai_url
    ):
        return True
    if config.provider == AI_GSM_CLOUD and (
        config.gsm_cloud_access_token != current.gsm_cloud_access_token
        or config.gsm_cloud_models != current.gsm_cloud_models
        or config.gsm_cloud_api_url != current.gsm_cloud_api_url
    ):
        return True
    if config.provider == AI_OLLAMA and (
        config.ollama_url != current.ollama_url
        or config.ollama_model != current.ollama_model
        or config.ollama_backup_model != current.ollama_backup_model
    ):
        return True
    if config.provider == AI_LM_STUDIO and (
        config.lm_studio_url != current.lm_studio_url
        or config.lm_studio_model != current.lm_studio_model
        or config.lm_studio_backup_model != current.lm_studio_backup_model
        or config.lm_studio_api_key != current.lm_studio_api_key
    ):
        return True
    if config.custom_prompt != current.custom_prompt:
        return True
    if config.custom_full_prompt != current.custom_full_prompt:
        return True
    if config.use_canned_translation_prompt != current.use_canned_translation_prompt:
        return True
    if config.use_canned_context_prompt != current.use_canned_context_prompt:
        return True
    if config.temperature != current.temperature:
        return True
    if config.max_output_tokens != current.max_output_tokens:
        return True
    if config.top_p != current.top_p:
        return True
    return config.study_model != current.study_model


def generate_character_summary(character_data: dict) -> Optional[str]:
    if not character_data:
        return None

    config = get_config()
    AIService, snapshot_config = _get_ai_service_components()
    CharacterSummaryService = _get_character_summary_service()
    snapshot = snapshot_config(config.ai, config.general)
    service = AIService(config_snapshot=snapshot, logger=logger)
    summary_service = CharacterSummaryService(logger=logger)
    return summary_service.generate_from_vndb(character_data, service)
