from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr, Field
from sqlalchemy import URL

class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore', hide_input_in_errors=True)
    postgres_user: str = 'birthday'
    postgres_password: SecretStr
    postgres_db: str = 'birthday'
    postgres_host: str = 'db'
    postgres_port: int = 5432

    @property
    def database_url(self):
        return URL.create('postgresql+asyncpg', username=self.postgres_user,
                          password=self.postgres_password.get_secret_value(),
                          host=self.postgres_host, port=self.postgres_port,
                          database=self.postgres_db)


class Settings(DatabaseSettings):
    bot_token: SecretStr
    admin_telegram_ids: list[int] = Field(default_factory=list)
    birthdai_proxy_secret: SecretStr = SecretStr('')
    miniapp_enabled: bool = False
    miniapp_url: str = ''
    miniapp_session_minutes: int = Field(default=30, ge=1, le=30)
    miniapp_display_name: str = 'Промасинжиниринг'
    miniapp_bot_username: str = Field(default='', pattern=r'^(?:[A-Za-z0-9_]{5,32})?$')
    timezone: str = 'Europe/Minsk'
