import json

from .paths import resource_root


class Translator:
    def __init__(self) -> None:
        path = resource_root() / "locales" / "en.json"
        self.messages: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))

    def get(self, key: str, **values: object) -> str:
        message = self.messages.get(key, key)
        return message.format(**values)
