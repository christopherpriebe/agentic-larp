"""The show as a flow of stages, and the registry to add your own."""

from agentic_larp._flow import (
    ABANDON,
    END,
    FLOW,
    STAGE_ENTRY_POINT_GROUP,
    ScreenStage,
    Session,
    Stage,
    run_flow,
    run_screen,
    stage_registry,
)
from agentic_larp._screensaver import run_screensaver
from agentic_larp._stages import (
    AbandonStage,
    LaunchStage,
    PlanStage,
    ReadyStage,
    ReceiptStage,
    ShipStage,
    WorkStage,
    WrapStage,
)
from agentic_larp._wall import Mode

__all__ = [
    "ABANDON",
    "END",
    "FLOW",
    "STAGE_ENTRY_POINT_GROUP",
    "AbandonStage",
    "LaunchStage",
    "Mode",
    "PlanStage",
    "ReadyStage",
    "ReceiptStage",
    "ScreenStage",
    "Session",
    "ShipStage",
    "Stage",
    "WorkStage",
    "WrapStage",
    "run_flow",
    "run_screen",
    "run_screensaver",
    "stage_registry",
]
