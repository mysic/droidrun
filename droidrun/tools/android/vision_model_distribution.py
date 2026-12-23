"""Resolution-driven vision model selection for the Portal reverse host."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


MAX_DISPLAY_DIMENSION = 16_384
SAFE_COMPONENTS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")


def _safe_component(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value or value in {".", ".."}:
        raise ValueError(f"{name} must be a safe identifier")
    if any(char not in SAFE_COMPONENTS for char in value):
        raise ValueError(f"{name} must be a safe identifier")
    return value


def _dimension(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not 0 < value <= MAX_DISPLAY_DIMENSION:
        raise ValueError(f"{name} must be in [1, {MAX_DISPLAY_DIMENSION}]")
    return value


@dataclass(frozen=True)
class DeviceResolution:
    width: int
    height: int

    def __post_init__(self) -> None:
        _dimension(self.width, "width")
        _dimension(self.height, "height")

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class VisionModelPackage:
    app_id: str
    model_id: str
    version: str
    engine: str
    url: str
    sha256: str
    bucket_id: str
    aspect_min: float
    aspect_max: float

    def __post_init__(self) -> None:
        _safe_component(self.app_id, "appId")
        _safe_component(self.model_id, "modelId")
        _safe_component(self.version, "version")
        _safe_component(self.bucket_id, "aspectBucket.id")
        if self.engine not in {"onnxruntime", "ncnn"}:
            raise ValueError("engine must be 'onnxruntime' or 'ncnn'")
        if not self.url.startswith(("https://", "http://")):
            raise ValueError("url must be HTTP(S)")
        if len(self.sha256) != 64 or any(char not in "0123456789abcdef" for char in self.sha256):
            raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
        if not (0.0 < self.aspect_min < self.aspect_max):
            raise ValueError("aspect bucket range must be positive and ordered")

    def matches(self, resolution: DeviceResolution) -> bool:
        return self.aspect_min <= resolution.aspect_ratio < self.aspect_max


@dataclass(frozen=True)
class VisionModelCatalog:
    supported_apps: frozenset[str]
    models: tuple[VisionModelPackage, ...]

    def models_for_resolution(
        self,
        resolution: DeviceResolution,
    ) -> tuple[VisionModelPackage, ...]:
        return tuple(
            model
            for model in self.models
            if model.app_id in self.supported_apps and model.matches(resolution)
        )

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "VisionModelCatalog":
        supported_raw = document.get("supportedApps")
        models_raw = document.get("models")
        if not isinstance(supported_raw, list) or not isinstance(models_raw, list):
            raise ValueError("Catalog must contain supportedApps and models lists")
        supported_apps = frozenset(
            _safe_component(item, "supportedApps[]") for item in supported_raw
        )
        models: list[VisionModelPackage] = []
        for index, raw in enumerate(models_raw):
            if not isinstance(raw, Mapping):
                raise ValueError(f"models[{index}] must be an object")
            bucket = raw.get("aspectBucket")
            if not isinstance(bucket, Mapping):
                raise ValueError(f"models[{index}].aspectBucket must be an object")
            try:
                aspect_min = float(bucket["aspectMin"])
                aspect_max = float(bucket["aspectMax"])
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"models[{index}].aspectBucket range is invalid") from error
            models.append(
                VisionModelPackage(
                    app_id=_safe_component(raw.get("appId"), f"models[{index}].appId"),
                    model_id=_safe_component(raw.get("modelId"), f"models[{index}].modelId"),
                    version=_safe_component(raw.get("version"), f"models[{index}].version"),
                    engine=str(raw.get("engine", "")),
                    url=str(raw.get("url", "")),
                    sha256=str(raw.get("sha256", "")),
                    bucket_id=_safe_component(
                        bucket.get("id"),
                        f"models[{index}].aspectBucket.id",
                    ),
                    aspect_min=aspect_min,
                    aspect_max=aspect_max,
                )
            )
        return cls(supported_apps=supported_apps, models=tuple(models))

    @classmethod
    def from_file(cls, path: str | Path) -> "VisionModelCatalog":
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Cannot read vision model catalog {path}: {error}") from error
        if not isinstance(document, Mapping):
            raise ValueError("Vision model catalog must be a JSON object")
        return cls.from_dict(document)


def parse_device_resolution_report(params: Mapping[str, Any]) -> DeviceResolution:
    if not isinstance(params, Mapping):
        raise ValueError("Resolution report params must be an object")
    return DeviceResolution(
        width=_dimension(params.get("width"), "width"),
        height=_dimension(params.get("height"), "height"),
    )


def resolution_success_response(request_id: str, resolution: DeviceResolution) -> dict[str, Any]:
    return {
        "id": request_id,
        "status": "success",
        "result": {
            "reported": True,
            "width": resolution.width,
            "height": resolution.height,
        },
    }


def resolution_error_response(request_id: str, message: str) -> dict[str, Any]:
    return {
        "id": request_id,
        "status": "error",
        "message": message,
    }
