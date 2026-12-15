import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .messages import DEFAULT_MAX_MESSAGE_LENGTH, MESSAGE_ORDERS
from .paths import app_data_dir

@dataclass(frozen=True)
class ScreenRegion:
    x: int
    y: int
    width: int
    height: int

    def validate(self) -> None:
        if self.x < 0 or self.y < 0:
            raise ValueError("Detection region coordinates cannot be negative.")
        if self.width < 40 or self.height < 40:
            raise ValueError("Detection region must be at least 40 x 40 pixels.")

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.width, self.height


@dataclass
class AppConfig:
    hero_slug: str = "Venator"
    use_full_screen: bool = False
    region: ScreenRegion = field(default_factory=lambda: ScreenRegion(960, 0, 960, 540))
    confidence: float = 0.75
    template_height: int = 30
    scale_min: float = 0.85
    scale_max: float = 1.30
    scale_step: float = 0.05
    cooldown_seconds: float = 4.0
    poll_interval_seconds: float = 0.35
    clear_frames: int = 2
    chat_hotkey: str = "shift+enter"
    emergency_hotkey: str = "ctrl+shift+f12"
    max_message_length: int = DEFAULT_MAX_MESSAGE_LENGTH
    message_order: str = "random"

    def validate(self) -> None:
        if not self.hero_slug:
            raise ValueError("Select a hero.")
        if not self.use_full_screen:
            self.region.validate()
        if not 0.50 <= self.confidence <= 0.99:
            raise ValueError("Confidence must be between 0.50 and 0.99.")
        if not 12 <= self.template_height <= 96:
            raise ValueError("Template height must be between 12 and 96 pixels.")
        if not 0.50 <= self.scale_min <= self.scale_max <= 2.0:
            raise ValueError("Template scale range is invalid.")
        if not 0.01 <= self.scale_step <= 0.50:
            raise ValueError("Template scale step must be between 0.01 and 0.50.")
        if self.cooldown_seconds < 0:
            raise ValueError("Cooldown cannot be negative.")
        if not 0.05 <= self.poll_interval_seconds <= 5.0:
            raise ValueError("Scan interval must be between 0.05 and 5 seconds.")
        if self.clear_frames < 1:
            raise ValueError("Clear frames must be at least 1.")
        if not self.chat_hotkey.strip():
            raise ValueError("Chat hotkey cannot be empty.")
        if self.message_order not in MESSAGE_ORDERS:
            raise ValueError(f"Message order must be one of: {', '.join(MESSAGE_ORDERS)}.")

    @classmethod
    def default_for_screen(cls, width: int, height: int) -> "AppConfig":
        region_width = max(320, round(width * 0.45))
        region_height = max(240, round(height * 0.45))
        return cls(region=ScreenRegion(max(0, width - region_width), 0, region_width, region_height))


def config_path() -> Path:
    return app_data_dir() / "config.json"


def load_config(default: AppConfig) -> AppConfig:
    path = config_path()
    if not path.is_file():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("language", None)  # Preserve settings saved before the English-only release.
        region_data = data.pop("region", None)
        if region_data:
            data["region"] = ScreenRegion(**region_data)
        # Scale limits are internal rather than user-facing. Migrate the old
        # narrow range so existing installations benefit from the detector fix.
        if data.get("scale_max") == 1.15:
            data["scale_max"] = default.scale_max
        config = AppConfig(**data)
        config.validate()
        return config
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return default


def save_config(config: AppConfig) -> None:
    config.validate()
    path = config_path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
