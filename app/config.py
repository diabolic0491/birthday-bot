from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr
from sqlalchemy import URL

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    bot_token: SecretStr
    admin_telegram_ids: list[int] = []
    postgres_user: str = 'birthday'
    postgres_password: SecretStr
    postgres_db: str = 'birthday'
    postgres_host: str = 'db'
    timezone: str = 'Europe/Minsk'

    @property
    def database_url(self):
        return URL.create('postgresql+asyncpg', username=self.postgres_user,
                          password=self.postgres_password.get_secret_value(),
                          host=self.postgres_host, database=self.postgres_db)
