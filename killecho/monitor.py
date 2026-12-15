import logging
import threading
import time
from collections.abc import Callable

import keyboard

from .detection import MatchResult, ScreenMatcher
from .input import ChatSender
from .messages import MessagePool


class DetectionGate:
    """Turn repeated template matches into one event per icon appearance."""

    def __init__(self, cooldown_seconds: float, clear_frames: int) -> None:
        self.cooldown_seconds = cooldown_seconds
        self.clear_frames = clear_frames
        self.latched = False
        self.clear_count = 0
        self.last_triggered_at = float("-inf")

    def update(self, detected: bool, now: float) -> bool:
        if detected:
            self.clear_count = 0
            if self.latched:
                return False
            self.latched = True
            if now - self.last_triggered_at < self.cooldown_seconds:
                return False
            self.last_triggered_at = now
            return True

        self.clear_count += 1
        if self.clear_count >= self.clear_frames:
            self.latched = False
        return False


class KillMonitor(threading.Thread):
    def __init__(
        self,
        matcher: ScreenMatcher,
        message_pool: MessagePool,
        sender: ChatSender,
        poll_interval: float,
        cooldown_seconds: float,
        clear_frames: int,
        emergency_hotkey: str,
        on_scan: Callable[[MatchResult], None],
        on_message: Callable[[str], None],
        on_error: Callable[[Exception], None],
        on_stopped: Callable[[], None],
        logger: logging.Logger,
    ) -> None:
        super().__init__(name="KillEchoMonitor", daemon=True)
        self.matcher = matcher
        self.message_pool = message_pool
        self.sender = sender
        self.poll_interval = poll_interval
        self.emergency_hotkey = emergency_hotkey
        self.on_scan = on_scan
        self.on_message = on_message
        self.on_error = on_error
        self.on_stopped = on_stopped
        self.logger = logger
        self.stop_event = threading.Event()
        self.gate = DetectionGate(cooldown_seconds, clear_frames)

    def request_stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        hotkey_handle = None
        last_scan_update = 0.0
        try:
            hotkey_handle = keyboard.add_hotkey(self.emergency_hotkey, self.request_stop, suppress=False)
            self.logger.info("Monitor started")
            while not self.stop_event.wait(self.poll_interval):
                result = self.matcher.scan()
                now = time.monotonic()
                if now - last_scan_update >= 0.75:
                    self.on_scan(result)
                    last_scan_update = now
                if self.gate.update(result.detected, now):
                    message = self.message_pool.next_message()
                    self.sender.send(message)
                    self.logger.info("Message sent for detected event")
                    self.on_message(message)
        except Exception as error:
            self.logger.exception("Monitor failed")
            self.on_error(error)
        finally:
            if hotkey_handle is not None:
                try:
                    keyboard.remove_hotkey(hotkey_handle)
                except (KeyError, ValueError):
                    pass
            self.logger.info("Monitor stopped")
            self.on_stopped()
