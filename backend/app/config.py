from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.classifier import DEFAULT_MODEL_DIR
from app.reports import SAMPLES_DIR
from app.rules import DEFAULT_RULES_DIR
from app.validation import DEFAULT_SCHEMAS_DIR

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR.parent / ".env", extra="ignore")

    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'preqa.db'}"
    rules_dir: Path = DEFAULT_RULES_DIR
    # Rules written in the web app. Inside the data folder, so they survive restarts and rebuilds.
    custom_rules_dir: Path = BACKEND_DIR / "data" / "rules"
    # The working copy rule edits go to until a release publishes them; beside CUSTOM_RULES_DIR by default.
    rule_drafts_dir: Path | None = None
    schemas_dir: Path = DEFAULT_SCHEMAS_DIR
    # Whether a reviewer may analyse a report that breaks its schema, with a reason.
    validation_override: bool = True
    # Uploaded documents and photos.
    files_dir: Path = BACKEND_DIR / "data" / "files"
    max_upload_mb: int = 15
    # The release gate: critical findings block a release until fixed or overridden with a reason.
    gate_blocks_not_run: bool = True  # a critical check that couldn't run blocks too
    override_min_reason: int = 20
    # Read the samples' scans and photos in the background at start-up, so the first Analyse is quick.
    warm_files: bool = True
    samples_dir: Path = SAMPLES_DIR
    web_origins: str = "http://localhost:3200"

    # The text classifier for `ask`: "auto" uses the local NLI model when its files are present
    # (python -m app.download_model) and the phrase matcher otherwise; "nli" or "phrases" force one.
    classifier: str = "auto"
    classifier_model_dir: Path = DEFAULT_MODEL_DIR

    # "offline" runs with no API key. Set a Claude model id (and ANTHROPIC_API_KEY) to use the model.
    preqa_model: str = "offline"
    # Other models a request may choose, comma-separated, e.g. "offline,ollama:qwen3:4b,claude-haiku-5-5".
    preqa_models: str = ""
    preqa_effort: str = "medium"
    # A model to answer when the chosen one can't be reached (spent quota, rate limit, network, missing
    # key), e.g. "ollama:qwen2.5:7b". The chosen model then rests this many minutes before it is tried again.
    preqa_fallback_model: str = ""
    preqa_fallback_minutes: float = 10
    # For PREQA_MODEL=ollama:<model>. In Docker, compose points this at the ollama service.
    ollama_url: str = "http://localhost:11434"
    ollama_num_ctx: int = 16384
    ollama_timeout_seconds: float = 900
    # For PREQA_MODEL=gemini:<model>: a Google AI Studio key. Prices are US$ per million tokens,
    # 0 on the free tier; set them if your project is billed.
    gemini_api_key: str = ""
    gemini_price_in: float = 0.0
    gemini_price_out: float = 0.0
    batch_max_rules: int = 3
    batch_max_chars: int = 24_000
    # Pause per offline batch, so the UI shows batches arriving one by one as they would from a model.
    offline_delay_seconds: float = 0.6

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.web_origins.split(",") if o.strip()]


settings = Settings()
