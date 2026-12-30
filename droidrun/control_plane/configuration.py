"""YAML-backed settings for the local control plane."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from droidrun.config_paths import default_config_path

DEFAULT_PACKAGE_BASE_URL = "https://packages.droidrun.local/droidrun"


def default_user_config_path() -> Path:
    """Return the control-plane configuration path at the project root."""
    return default_config_path()


@dataclass(frozen=True)
class ControlPlaneConfig:
    package_root: Path
    package_base_url: str
    training_artifacts_root: Path
    signing_key_path: Path | None = None


def load_control_plane_config(
    *,
    state_dir: str | Path,
    config_path: str | Path | None = None,
) -> ControlPlaneConfig:
    """Load control-plane publisher settings from the root YAML config."""
    path = (
        Path(config_path).expanduser()
        if config_path is not None
        else default_user_config_path()
    )
    state_path = Path(state_dir).expanduser().resolve()
    defaults = ControlPlaneConfig(
        package_root=state_path / "public",
        package_base_url=DEFAULT_PACKAGE_BASE_URL,
        training_artifacts_root=state_path / "training-artifacts",
    )
    if not path.exists():
        return defaults
    try:
        with path.open("r", encoding="utf-8") as source:
            document = yaml.safe_load(source)
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(f"cannot read control-plane config {path}: {error}") from error
    if document is None:
        return defaults
    if not isinstance(document, Mapping):
        raise ValueError(f"config file must contain a mapping: {path}")
    section = document.get("control_plane")
    if section is None:
        return defaults
    if not isinstance(section, Mapping):
        raise ValueError("control_plane must be a mapping")

    raw_root: Any = section.get("package_root")
    if raw_root is None:
        package_root = defaults.package_root
    else:
        if not isinstance(raw_root, str) or not raw_root.strip():
            raise ValueError("control_plane.package_root must be a non-empty path")
        candidate = Path(raw_root).expanduser()
        if not candidate.is_absolute():
            candidate = path.parent / candidate
        package_root = candidate.resolve()

    raw_base_url: Any = section.get("package_base_url", defaults.package_base_url)
    if not isinstance(raw_base_url, str) or not raw_base_url.strip():
        raise ValueError(
            "control_plane.package_base_url must be a non-empty http:// or https:// URL"
        )

    raw_training_root: Any = section.get("training_artifacts_root")
    if raw_training_root is None:
        training_artifacts_root = defaults.training_artifacts_root
    else:
        if not isinstance(raw_training_root, str) or not raw_training_root.strip():
            raise ValueError("control_plane.training_artifacts_root must be a non-empty path")
        candidate = Path(raw_training_root).expanduser()
        if not candidate.is_absolute():
            candidate = path.parent / candidate
        training_artifacts_root = candidate.resolve()

    raw_signing_key: Any = section.get("signing_key")
    if raw_signing_key is None:
        signing_key_path = None
    else:
        if not isinstance(raw_signing_key, str) or not raw_signing_key.strip():
            raise ValueError("control_plane.signing_key must be a non-empty path")
        candidate = Path(raw_signing_key).expanduser()
        if not candidate.is_absolute():
            candidate = path.parent / candidate
        signing_key_path = candidate.resolve()

    return ControlPlaneConfig(
        package_root=package_root,
        package_base_url=raw_base_url.strip(),
        training_artifacts_root=training_artifacts_root,
        signing_key_path=signing_key_path,
    )
