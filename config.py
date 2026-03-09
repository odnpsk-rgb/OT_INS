import os
from datetime import datetime
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).parent / ".env")
except Exception:
    # dotenv may not be installed; environment variables can be set in the OS
    pass


class Config:
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./reports")
    # Prefer explicit env vars for model selection (vision-capable if available)
    MODEL = os.getenv("OPENAI_VISION_MODEL") or os.getenv("OPENAI_GPT_MODEL") or "gpt-4o"
    # For Responses API newer SDKs use max_output_tokens
    MAX_TOKENS = 2000
    TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

    @staticmethod
    def get_timestamp():
        return datetime.now().strftime("%Y-%m-%d_%H%M")

