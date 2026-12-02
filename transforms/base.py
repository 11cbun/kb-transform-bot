"""Plug-in contract. Each transform is a package in transforms/<key>/ exposing TRANSFORM."""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl


@dataclass
class Result:
    output: Path
    summary: str
    warnings: list[str] = field(default_factory=list)
    lines: list = field(default_factory=list)
    missing: dict = field(default_factory=dict)  # things a person must answer before import
    extra: list = field(default_factory=list)    # more output files, posted after `output`


class Transform:
    key: str = ""
    title: str = ""
    inputs: dict[str, str] = {}  # role -> human description
    sticky: set[str] = set()      # roles reused from the last upload if not resent

    def classify(self, path: Path) -> str | None:
        raise NotImplementedError

    def run(self, files: dict[str, Path], out_dir: Path, memory: dict | None = None) -> Result:
        raise NotImplementedError

    def help_missing(self, missing: dict) -> str:
        return "Some information is missing:\n" + "\n".join(f"{k} {v}" for k, v in missing.items())

    def apply_answers(self, text: str, files: dict, memory: dict) -> tuple[dict, list[str]]:
        return {}, []

    def instructions(self) -> str:
        parts = [f"*{self.title}*", "", "Drop these files in the Input topic:"]
        for role, desc in self.inputs.items():
            extra = " (only when it changes, the last one is reused)" if role in self.sticky else ""
            parts.append(f"• {desc}{extra}")
        parts += ["", "The finished import file appears in Output. Check any warnings before importing."]
        return "\n".join(parts)


def export_type(path) -> str | None:
    """'Items' / 'Clients' / ... from an accounting-system export (row 2, col B)."""
    try:
        ws = openpyxl.load_workbook(path, read_only=True).active
        row = list(next(ws.iter_rows(min_row=2, max_row=2, values_only=True)))
        for i, v in enumerate(row[:3]):  # some exports start in column B
            if v == "Export Type:" and i + 1 < len(row):
                return str(row[i + 1]).strip()
    except Exception:
        pass
    return None


def load_all() -> dict[str, Transform]:
    import transforms
    out = {}
    for m in pkgutil.iter_modules(transforms.__path__):
        if m.ispkg:
            mod = importlib.import_module(f"transforms.{m.name}")
            t = getattr(mod, "TRANSFORM", None)
            if t:
                out[t.key] = t
    return out
