from typing import Literal
from pydantic import BaseModel, Field


class RunCreate(BaseModel):
    scenario_id: str = "synthetic-single-junction-demo"
    policy: Literal["fixed_time", "rule_adaptive"] = "fixed_time"
    seed: int = Field(default=17, ge=0, le=2**31 - 1)
    frame_interval_s: int = Field(default=1, ge=1, le=60)


class AssistantQuery(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    run_id: str | None = None


class EmergencyDemo(BaseModel):
    scenario_id: str = "synthetic-three-junction-corridor"
    seed: int = Field(default=17, ge=0, le=2**31 - 1)
    frame_interval_s: int = Field(default=1, ge=1, le=60)
