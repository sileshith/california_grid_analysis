"""Validated configuration: defaults < YAML < explicit dotenv < environment < CLI."""

import os
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path

import yaml
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

AUTHORITIES = ("BANC", "CISO", "IID", "LDWP", "TIDC")


@dataclass(frozen=True)
class Settings:
    workspace: Path
    authorities: tuple[str, ...] = AUTHORITIES
    timezone: str = "America/Los_Angeles"
    page_size: int = 5000
    max_pages: int = 1000
    timeout_seconds: int = 60
    retries: int = 3
    raw_path: str = "raw"
    stage_path: str = "stage"
    exports_path: str = "exports"
    database_url: str | None = field(default=None, repr=False)
    api_key: str | None = field(default=None, repr=False)

    def path(self, name):
        return (self.workspace / getattr(self, f"{name}_path")).resolve()

    def public(self):
        return {
            "workspace": str(self.workspace),
            "authorities": list(self.authorities),
            "timezone": self.timezone,
            "page_size": self.page_size,
            "max_pages": self.max_pages,
            "timeout_seconds": self.timeout_seconds,
            "retries": self.retries,
            "paths": {n: str(self.path(n)) for n in ("raw", "stage", "exports")},
            "database_configured": bool(self.database_url),
            "api_key_configured": bool(self.api_key),
        }


def _merge(base, update):
    for key, value in update.items():
        if key not in base:
            raise ValueError(f"Unknown configuration key: {key}")
        if isinstance(base[key], dict):
            if not isinstance(value, dict):
                raise ValueError(f"Expected mapping for {key}")
            _merge(base[key], value)
        else:
            base[key] = value


def load_settings(config=None, env_file=None, workspace=None, environ=None):
    values = yaml.safe_load(files("california_grid").joinpath("defaults.yaml").read_text())
    base = Path.home()
    if config:
        config = Path(config).resolve(strict=True)
        base = config.parent
        update = yaml.safe_load(config.read_text())
        if not isinstance(update, dict):
            raise ValueError("Configuration must be a YAML mapping")
        _merge(values, update)
    env = {}
    if env_file:
        path = Path(env_file).resolve(strict=True)
        env.update(
            {k: v for k, v in dotenv_values(path, interpolate=False).items() if v is not None}
        )
    env.update(os.environ if environ is None else environ)
    selected = workspace or env.get("GRID_WORKSPACE") or values["workspace"]
    root = Path(selected).expanduser()
    root = (base / root).resolve() if not root.is_absolute() else root.resolve()
    authorities = values["authorities"]
    if not isinstance(authorities, list) or tuple(authorities) != AUTHORITIES:
        raise ValueError("Phase 1 requires the five California authorities in canonical order")
    if values["timezone"] != "America/Los_Angeles":
        raise ValueError("Phase 1 delivery timezone must be America/Los_Angeles")
    for name in ("page_size", "max_pages", "timeout_seconds", "retries"):
        value = values["ingestion"][name]
        if type(value) is not int or value < (0 if name == "retries" else 1):
            raise ValueError(f"Invalid ingestion setting: {name}")
    if values["ingestion"]["page_size"] > 5000 or values["ingestion"]["retries"] > 10:
        raise ValueError("Page size exceeds 5000 or retries exceeds 10")
    for value in values["paths"].values():
        if (
            not isinstance(value, str)
            or not value.strip()
            or Path(value).is_absolute()
            or ".." in Path(value).parts
        ):
            raise ValueError("Data paths must stay inside the configured workspace")
        if not (root / value).resolve().is_relative_to(root):
            raise ValueError("Data path resolves outside the configured workspace")
    url = env.get("GRID_DATABASE_URL") or None
    if url:
        try:
            driver = make_url(url).drivername
        except Exception:
            raise ValueError("Invalid GRID_DATABASE_URL (value redacted)") from None
        if driver not in {"sqlite", "postgresql+psycopg2"}:
            raise ValueError("Use sqlite or postgresql+psycopg2 for GRID_DATABASE_URL")
    return Settings(
        workspace=root,
        authorities=tuple(authorities),
        timezone=values["timezone"],
        **values["ingestion"],
        **{f"{k}_path": v for k, v in values["paths"].items()},
        database_url=url,
        api_key=env.get("EIA_API_KEY") or None,
    )
