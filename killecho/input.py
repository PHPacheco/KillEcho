import time
from dataclasses import dataclass

import keyboard
import pyautogui
import pyperclip


GAMEPLAY_KEYS = ("w", "a", "s", "d", "r", "q")


def parse_hotkey(hotkey: str) -> tuple[str, ...]:
    keys = tuple(part.strip().lower() for part in hotkey.split("+") if part.strip())
    if not keys:
        raise ValueError("Hotkey cannot be empty.")
    return keys


def block_keys(keys: tuple[str, ...]) -> list[object]:
    """Temporarily suppress keys and return handles that remove only these hooks."""
    handles: list[object] = []
    try:
        for key in keys:
            handles.append(keyboard.block_key(key))
    except Exception:
        unblock_keys(handles)
        raise
    return handles


def unblock_keys(handles: list[object]) -> None:
    for handle in reversed(handles):
        try:
            keyboard.unblock_key(handle)
        except (KeyError, ValueError):
            pass


@dataclass
class ChatSender:
    hotkey: str = "shift+enter"
    open_delay: float = 0.12
    submit_delay: float = 0.25
    enter_hold_delay: float = 0.08
    after_submit_delay: float = 0.12

    def send(self, message: str) -> None:
        keys = parse_hotkey(self.hotkey)
        modifiers = {"shift", "ctrl", "alt", "win"}
        original_clipboard = pyperclip.paste()
        blocked_handles: list[object] = []
        hotkey_gameplay_keys = tuple(key for key in GAMEPLAY_KEYS if key in keys)
        other_gameplay_keys = tuple(key for key in GAMEPLAY_KEYS if key not in keys)
        try:
            # End any movement state already seen by the game. Key-up events that
            # occur while suppression is active would otherwise leave a key stuck.
            for key in GAMEPLAY_KEYS:
                pyautogui.keyUp(key)

            # Block normal gameplay keys before opening chat. If the configured
            # chat hotkey uses one of them, block that key immediately afterward
            # so the synthetic hotkey can still reach the game.
            blocked_handles.extend(block_keys(other_gameplay_keys))
            pyautogui.hotkey(*keys)
            blocked_handles.extend(block_keys(hotkey_gameplay_keys))
            time.sleep(self.open_delay)
            pyautogui.hotkey("ctrl", "a")
            pyautogui.press("backspace")
            pyperclip.copy(message)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(self.submit_delay)
            pyautogui.keyDown("enter")
            time.sleep(self.enter_hold_delay)
            pyautogui.keyUp("enter")

            # Chat is closed as soon as Enter is released. Restore gameplay
            # input before the post-submit settling delay so movement resumes
            # immediately without allowing keys into the message field.
            unblock_keys(blocked_handles)
            blocked_handles.clear()
            time.sleep(self.after_submit_delay)
        finally:
            try:
                pyperclip.copy(original_clipboard)
            finally:
                try:
                    pyautogui.keyUp("enter")
                    for key in modifiers:
                        pyautogui.keyUp(key)
                finally:
                    unblock_keys(blocked_handles)
