"""Command line entry point."""

from agentic_larp._cli import build_parser, main
from agentic_larp._fit import fit_agents

__all__ = [
    "build_parser",
    "fit_agents",
    "main",
]
