from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HR_",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # OpenRegister.de API key (free tier: 50 calls/month, Gesellschafter data)
    # Get your key at https://openregister.de/pricing
    openregister_api_key: str = ""

    # Enable OpenRegister as enrichment source
    use_openregister: bool = True

    # handelsregister.ai (optional, paid upgrade for richer data)
    api_key: str = ""

    # Controls whether paid upgrade is used when API key is set
    use_paid_upgrade: bool = True

    # Rate limit for free source (bundesAPI, queries/hour)
    free_rate_limit: int = 60

    # General
    timeout: int = 90
    log_level: str = "INFO"
    cache_ttl: int = 300
