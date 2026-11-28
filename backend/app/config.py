"""Application configuration and NSE Nifty 50 stock universe definitions."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

NIFTY50_SYMBOLS: dict[str, str] = {
    "RELIANCE.NS": "Reliance Industries",
    "TCS.NS": "Tata Consultancy Services",
    "HDFCBANK.NS": "HDFC Bank",
    "INFY.NS": "Infosys",
    "ICICIBANK.NS": "ICICI Bank",
    "HINDUNILVR.NS": "Hindustan Unilever",
    "BHARTIARTL.NS": "Bharti Airtel",
    "ITC.NS": "ITC Limited",
    "KOTAKBANK.NS": "Kotak Mahindra Bank",
    "LT.NS": "Larsen & Toubro",
    "AXISBANK.NS": "Axis Bank",
    "SBIN.NS": "State Bank of India",
    "BAJFINANCE.NS": "Bajaj Finance",
    "ASIANPAINT.NS": "Asian Paints",
    "MARUTI.NS": "Maruti Suzuki",
    "TITAN.NS": "Titan Company",
    "SUNPHARMA.NS": "Sun Pharma",
    "NESTLEIND.NS": "Nestle India",
    "TATAMOTORS.NS": "Tata Motors",
    "WIPRO.NS": "Wipro",
    "ULTRACEMCO.NS": "UltraTech Cement",
    "M&M.NS": "Mahindra & Mahindra",
    "HCLTECH.NS": "HCL Technologies",
    "POWERGRID.NS": "Power Grid Corp",
    "NTPC.NS": "NTPC Limited",
    "TECHM.NS": "Tech Mahindra",
    "JSWSTEEL.NS": "JSW Steel",
    "TATASTEEL.NS": "Tata Steel",
    "INDUSINDBK.NS": "IndusInd Bank",
    "ONGC.NS": "ONGC",
    "ADANIENT.NS": "Adani Enterprises",
    "ADANIPORTS.NS": "Adani Ports",
    "COALINDIA.NS": "Coal India",
    "BPCL.NS": "BPCL",
    "GRASIM.NS": "Grasim Industries",
    "CIPLA.NS": "Cipla",
    "DRREDDY.NS": "Dr. Reddy's Labs",
    "EICHERMOT.NS": "Eicher Motors",
    "APOLLOHOSP.NS": "Apollo Hospitals",
    "DIVISLAB.NS": "Divi's Laboratories",
    "SBILIFE.NS": "SBI Life Insurance",
    "BAJAJFINSV.NS": "Bajaj Finserv",
    "TATACONSUM.NS": "Tata Consumer Products",
    "HEROMOTOCO.NS": "Hero MotoCorp",
    "BRITANNIA.NS": "Britannia Industries",
    "HINDALCO.NS": "Hindalco Industries",
    "BAJAJ-AUTO.NS": "Bajaj Auto",
    "HDFCLIFE.NS": "HDFC Life Insurance",
    "LTIM.NS": "LTIMindtree",
    "SHRIRAMFIN.NS": "Shriram Finance",
}


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables and ``.env``."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    APP_NAME: str = "NiftyAI Backend"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    GCP_PROJECT_ID: str = "niftyai-project"
    BQ_DATASET: str = "niftyai_data"
    BQ_LOCATION: str = "asia-south1"
    GOOGLE_APPLICATION_CREDENTIALS: str | None = None

    FRONTEND_URL: str = "http://localhost:3000"
    CACHE_TTL_SECONDS: int = Field(default=300, ge=0)
    FORECAST_HORIZON_DAYS: int = Field(default=84, ge=1)

    NIFTY50_SYMBOLS: dict[str, str] = Field(
        default_factory=lambda: dict(NIFTY50_SYMBOLS),
        description="Mapping of NSE Yahoo Finance ticker symbols to company names.",
    )

    @property
    def CACHE_TTL(self) -> int:
        """Alias for ``CACHE_TTL_SECONDS`` used by cache services."""
        return self.CACHE_TTL_SECONDS

    @property
    def cors_origins(self) -> list[str]:
        """Return parsed list of allowed CORS origin URLs."""
        return [
            origin.strip()
            for origin in self.FRONTEND_URL.split(",")
            if origin.strip()
        ]

    def normalize_nifty50_symbol(self, raw_symbol: str) -> str:
        """Normalize an input ticker symbol to canonical ``SYMBOL.NS`` form.

        Raises:
            ValueError: If the normalized ticker is not in ``NIFTY50_SYMBOLS``.
        """
        cleaned = raw_symbol.strip().upper()
        if not cleaned.endswith(".NS"):
            cleaned = f"{cleaned}.NS"
        if cleaned not in self.NIFTY50_SYMBOLS:
            raise ValueError(f"Unsupported symbol '{raw_symbol}': only Nifty 50 stocks are allowed.")
        return cleaned


@lru_cache
def get_settings() -> Settings:
    """Return a cached singleton :class:`Settings` instance."""
    return Settings()


settings = get_settings()
