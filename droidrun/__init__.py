"""Droidrun package with lazy legacy exports.

The deterministic control plane must be able to start without importing the
legacy LLM Agent, Macro, MCP or driver stack. Existing package-level SDK names
remain available through ``__getattr__`` for backwards compatibility.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
import logging
from pathlib import Path
import tomllib
from typing import TYPE_CHECKING, Any


try:
    __version__ = version("droidrun")
except PackageNotFoundError:
    try:
        project = Path(__file__).resolve().parents[1] / "pyproject.toml"
        with project.open("rb") as source:
            __version__ = tomllib.load(source)["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        __version__ = "unknown"


from droidrun.log_handlers import CLILogHandler


_logger = logging.getLogger("droidrun")
_logger.addHandler(CLILogHandler())
_logger.setLevel(logging.INFO)
_logger.propagate = False


_LAZY_EXPORTS = {
    "ResultEvent": ("droidrun.agent", "ResultEvent"),
    "DroidAgent": ("droidrun.agent.droid", "DroidAgent"),
    "load_llm": ("droidrun.agent.utils.llm_picker", "load_llm"),
    "AgentConfig": ("droidrun.config_manager", "AgentConfig"),
    "AppCardConfig": ("droidrun.config_manager", "AppCardConfig"),
    "FastAgentConfig": ("droidrun.config_manager", "FastAgentConfig"),
    "CredentialsConfig": ("droidrun.config_manager", "CredentialsConfig"),
    "DeviceConfig": ("droidrun.config_manager", "DeviceConfig"),
    "DroidConfig": ("droidrun.config_manager", "DroidConfig"),
    "ExecutorConfig": ("droidrun.config_manager", "ExecutorConfig"),
    "LLMProfile": ("droidrun.config_manager", "LLMProfile"),
    "LoggingConfig": ("droidrun.config_manager", "LoggingConfig"),
    "ManagerConfig": ("droidrun.config_manager", "ManagerConfig"),
    "TelemetryConfig": ("droidrun.config_manager", "TelemetryConfig"),
    "ToolsConfig": ("droidrun.config_manager", "ToolsConfig"),
    "TracingConfig": ("droidrun.config_manager", "TracingConfig"),
    "MacroPlayer": ("droidrun.macro", "MacroPlayer"),
    "ActivityMonitorConfig": ("droidrun.monitor_config", "ActivityMonitorConfig"),
    "replay_macro_file": ("droidrun.macro", "replay_macro_file"),
    "replay_macro_folder": ("droidrun.macro", "replay_macro_folder"),
    "AndroidDriver": ("droidrun.tools", "AndroidDriver"),
    "DeviceDriver": ("droidrun.tools", "DeviceDriver"),
    "PortalDriver": ("droidrun.tools", "PortalDriver"),
    "RecordingDriver": ("droidrun.tools", "RecordingDriver"),
}

__all__ = [
    "__version__",
    "DroidAgent",
    "load_llm",
    "ResultEvent",
    "ActivityMonitorConfig",
    "DeviceDriver",
    "AndroidDriver",
    "PortalDriver",
    "RecordingDriver",
    "MacroPlayer",
    "replay_macro_file",
    "replay_macro_folder",
    "DroidConfig",
    "AgentConfig",
    "FastAgentConfig",
    "ManagerConfig",
    "ExecutorConfig",
    "AppCardConfig",
    "DeviceConfig",
    "LoggingConfig",
    "TracingConfig",
    "TelemetryConfig",
    "ToolsConfig",
    "CredentialsConfig",
    "LLMProfile",
]


def __getattr__(name: str) -> Any:
    export = _LAZY_EXPORTS.get(name)
    if export is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = export
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


if TYPE_CHECKING:
    from droidrun.agent import ResultEvent
    from droidrun.agent.droid import DroidAgent
    from droidrun.agent.utils.llm_picker import load_llm
    from droidrun.config_manager import (
        AgentConfig,
        AppCardConfig,
        CredentialsConfig,
        DeviceConfig,
        DroidConfig,
        ExecutorConfig,
        LLMProfile,
        LoggingConfig,
        ManagerConfig,
        TelemetryConfig,
        ToolsConfig,
        TracingConfig,
    )
    from droidrun.macro import MacroPlayer, replay_macro_file, replay_macro_folder
    from droidrun.monitor_config import ActivityMonitorConfig
    from droidrun.tools import AndroidDriver, DeviceDriver, PortalDriver, RecordingDriver
