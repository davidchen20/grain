"""Per-user camera preferences shared by desktop and browser sessions."""

import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .menu import MenuOption


class SettingsStore:
    def __init__(self, looks, path=None):
        config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        self.path = Path(path) if path else Path(config) / "grain" / "settings.json"
        self.looks = looks
        self.saved = None

    def snapshot(self, machine):
        return {"preset": self.looks[machine.selected_preset_index],
                **{item.name: value for item, value in machine.settings.items()}}

    def load(self, machine):
        """Overlay valid preferences on a freshly initialized state machine."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as error:
            logging.warning("Cannot read %s: %s", self.path, error)
            data = {}

        if data.get("preset") in self.looks:
            machine.selected_preset_index = self.looks.index(data["preset"])
        for item in machine.settings:
            value = data.get(item.name)
            if item is MenuOption.ASPECT:
                if not isinstance(value, list) or not all(type(n) is int for n in value):
                    continue
                value = tuple(value)
            for choice in item.choices:
                if type(value) is type(choice) and value == choice:
                    machine.settings[item] = choice
                    break
        self.saved = self.snapshot(machine)

    def save_if_changed(self, machine):
        data = self.snapshot(machine)
        if data == self.saved:
            return
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                    delete=False) as stream:
                temp = Path(stream.name)
                json.dump(data, stream, indent=2)
                stream.write("\n")
            temp.replace(self.path)
            self.saved = data
        except OSError as error:
            logging.warning("Cannot save %s: %s", self.path, error)
            if temp:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
