import random
from pathlib import Path
from typing import Protocol


DEFAULT_MAX_MESSAGE_LENGTH = 220
MESSAGE_ORDERS = ("random", "sequential")


class MessageFileError(ValueError):
    pass


class RandomSource(Protocol):
    def shuffle(self, values: list[str]) -> None: ...


def load_messages(path: Path, max_length: int = DEFAULT_MAX_MESSAGE_LENGTH) -> list[str]:
    if not path.is_file():
        raise MessageFileError(f"Message file not found: {path}")

    try:
        raw_lines = path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError as error:
        raise MessageFileError(f"Message file must be UTF-8: {path}") from error

    messages: list[str] = []
    seen: set[str] = set()
    for line_number, raw_line in enumerate(raw_lines, start=1):
        message = raw_line.strip().lstrip("\ufeff")
        if not message or message in seen:
            continue
        if len(message) > max_length:
            raise MessageFileError(
                f"Line {line_number} in {path.name} is {len(message)} characters; "
                f"the configured limit is {max_length}."
            )
        seen.add(message)
        messages.append(message)

    if not messages:
        raise MessageFileError(f"Message file has no non-empty messages: {path}")
    return messages


class MessagePool:
    """Return messages in the configured order and reload the file after edits."""

    def __init__(
        self,
        path: Path,
        max_length: int = DEFAULT_MAX_MESSAGE_LENGTH,
        order: str = "random",
        random_source: RandomSource | None = None,
    ) -> None:
        if order not in MESSAGE_ORDERS:
            raise ValueError(f"Message order must be one of: {', '.join(MESSAGE_ORDERS)}.")
        self.path = path
        self.max_length = max_length
        self.order = order
        self.random_source = random_source or random
        self.messages: list[str] = []
        self.remaining: list[str] = []
        self.sequential_index = 0
        self.last_message: str | None = None
        self._signature: tuple[int, int] | None = None
        self._reload()

    def _file_signature(self) -> tuple[int, int]:
        stat = self.path.stat()
        return stat.st_mtime_ns, stat.st_size

    def _reload(self) -> None:
        self.messages = load_messages(self.path, self.max_length)
        self.remaining = []
        self.sequential_index = 0
        self._signature = self._file_signature()

    def _reload_if_changed(self) -> None:
        if self._file_signature() != self._signature:
            self._reload()

    def _refill(self) -> None:
        self.remaining = self.messages.copy()
        self.random_source.shuffle(self.remaining)
        if len(self.remaining) > 1 and self.remaining[-1] == self.last_message:
            self.remaining[0], self.remaining[-1] = self.remaining[-1], self.remaining[0]

    def next_message(self) -> str:
        self._reload_if_changed()
        if self.order == "sequential":
            message = self.messages[self.sequential_index]
            self.sequential_index = (self.sequential_index + 1) % len(self.messages)
            self.last_message = message
            return message
        if not self.remaining:
            self._refill()
        message = self.remaining.pop()
        self.last_message = message
        return message


# Backward-compatible import for integrations built against KillEcho 1.0.
RandomMessagePool = MessagePool
