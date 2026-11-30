from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173"
    sampler_enabled: bool = True
    # Phase 12: empty/unset -> no MQTT subscriber, no retained config publish.
    # e.g. mqtt://mosquitto:1883 when the "mqtt" Compose profile is running.
    mqtt_broker_url: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()