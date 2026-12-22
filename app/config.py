import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Settings:
    media_dir: str = os.environ.get("MEDIA_DIR", "/media")
    drop_dir: str = os.environ.get("DROP_DIR", "/drop")
    auto_organize: bool = os.environ.get("AUTO_ORGANIZE", "true").lower() == "true"
    discvault_url: str = os.environ.get("DISCVAULT_URL", "http://192.168.86.25:8383")
    jellyfin_url: str = os.environ.get("JELLYFIN_URL", "http://192.168.86.25:8096")
    jellyfin_api_key: str = os.environ.get("JELLYFIN_API_KEY", "")
    tmdb_api_key: str = os.environ.get("TMDB_API_KEY", "")


class ConfigManager:
    def __init__(self, config_dir: str | None = None):
        self.config_dir = Path(config_dir or os.environ.get("CONFIG_DIR", "/data"))
        self.config_path = self.config_dir / "config.json"
        self.settings = self._load()

    def _load(self) -> Settings:
        if self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                defaults = asdict(Settings())
                defaults.update({k: v for k, v in raw.items() if k in defaults})
                return Settings(**defaults)
            except Exception:
                pass
        return Settings()

    def save(self, patch: dict | None = None) -> Settings:
        data = asdict(self.settings)
        if patch:
            for k, v in patch.items():
                if k in data and v is not None:
                    data[k] = str(v).strip() if isinstance(v, str) else v
        self.settings = Settings(**data)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return self.settings
