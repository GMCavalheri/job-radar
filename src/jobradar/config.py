"""Typed view of config/sources.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HttpConfig(_Strict):
    min_interval_seconds: float = Field(default=2.0, ge=1.0)
    timeout_seconds: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=3, ge=0, le=5)


class Toggle(_Strict):
    enabled: bool = True


class HimalayasConfig(Toggle):
    country: str = "Brazil"
    max_pages: int = Field(default=5, ge=1, le=20)
    queries: tuple[str, ...] = ()


class WeWorkRemotelyConfig(Toggle):
    feeds: tuple[str, ...] = ()


class ArbeitnowConfig(Toggle):
    max_pages: int = Field(default=3, ge=1, le=10)
    remote_only: bool = True


class SourcesSection(_Strict):
    remotive: Toggle = Toggle()
    remoteok: Toggle = Toggle()
    himalayas: HimalayasConfig = HimalayasConfig()
    weworkremotely: WeWorkRemotelyConfig = WeWorkRemotelyConfig()
    arbeitnow: ArbeitnowConfig = ArbeitnowConfig()


class Watchlist(_Strict):
    greenhouse: tuple[str, ...] = ()
    lever: tuple[str, ...] = ()
    ashby: tuple[str, ...] = ()


class TargetRoles(_Strict):
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()


class SourcesConfig(_Strict):
    http: HttpConfig = HttpConfig()
    sources: SourcesSection = SourcesSection()
    watchlist: Watchlist = Watchlist()
    target_roles: TargetRoles = TargetRoles()


def load_sources_config(path: Path) -> SourcesConfig:
    with path.open(encoding="utf-8") as handle:
        return SourcesConfig.model_validate(yaml.safe_load(handle) or {})
