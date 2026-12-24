"""Language of the current request, CLI invocation or chat turn.

Media metadata uses library.language independently. A default of Chinese also
keeps workers without a viewer and legacy records in the original language.
"""

from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
import json
import os
from pathlib import Path
import re

from .messages import MESSAGES


_LANGUAGE = ContextVar("mediaagent_language", default="zh")
SUPPORTED = ("zh", "en")


def language():
    return _LANGUAGE.get()


def msg(key, /, **fields):
    zh, en = MESSAGES[key]
    template = en if language() == "en" else zh
    return template.format(**fields) if fields else template


@contextmanager
def use_language(value):
    token = _LANGUAGE.set(value if value in SUPPORTED else "zh")
    try:
        yield
    finally:
        _LANGUAGE.reset(token)


def _supported(tag):
    match = re.fullmatch(r"(zh|en)(?:[-_][a-z0-9]{1,8})*", tag.strip(), re.I | re.ASCII)
    return match[1].lower() if match else None


def cli_language(preference="auto", env=None):
    if preference in SUPPORTED:
        return preference
    env = os.environ if env is None else env
    value = next((env[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if env.get(k)), "")
    return _supported(re.split("[.@]", value)[0]) or "zh"


def web_language(preference="auto", accept=""):
    if preference in SUPPORTED:
        return preference
    selected, best = "zh", 0
    for entry in accept.split(","):
        tag, sep, param = entry.partition(";")
        code = _supported(tag)
        if not code:
            continue
        weight = 1
        if sep:
            match = re.fullmatch(r"\s*q\s*=\s*(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)\s*", param, re.I)
            if not match:
                continue
            weight = float(match[1])
        if weight > best:
            selected, best = code, weight
    return selected


@cache
def _catalog(code):
    filename = "settings-catalog.en.json" if code == "en" else "settings-catalog.json"
    path = Path(__file__).parent / "interfaces/web/static" / filename
    return json.loads(path.read_text(encoding="utf-8"))


def settings_catalog():
    return _catalog(language())


class CatalogSection(Mapping):
    """Module-level references must look up the current viewer at access time."""

    def __init__(self, name=None):
        self.name = name

    def _data(self):
        data = settings_catalog()
        return data[self.name] if self.name else data

    def __getitem__(self, key):
        return self._data()[key]

    def __iter__(self):
        return iter(self._data())

    def __len__(self):
        return len(self._data())
