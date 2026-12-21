from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Diet(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet
    allergens: list[str]
    city: str = Field(min_length=1)
    budget: int = Field(gt=0, description="Budget in rupees")


class EvalTokenResponse(BaseModel):
    token: str = Field(min_length=1)
