"""Export public contract without reading .env, tokens, connecting or starting API."""
import json
from pathlib import Path
from app.api.main import create_app
from app.config import Settings

if __name__ == '__main__':
    settings = Settings(_env_file=None, bot_token='123456:synthetic_schema_only', postgres_password='synthetic')
    schema = create_app(settings).openapi()
    Path('artifacts').mkdir(exist_ok=True)
    Path('artifacts/openapi.json').write_text(json.dumps(schema, ensure_ascii=False, indent=2))
