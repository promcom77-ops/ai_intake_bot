import hashlib
from typing import Literal
from pydantic import BaseModel, Field


class LeadIntake(BaseModel):
    full_name: str = Field(default="Unknown", description="Lead or contact name")
    company: str = Field(default="Unknown", description="Company or organization")
    email_or_handle: str = Field(default="", description="Email, phone, or social handle")
    use_case: str = Field(description="Concise summary of the requested service or project")
    budget_estimate: str = Field(default="Not specified", description="Budget or range if mentioned")
    urgency: Literal["low", "medium", "high"] = Field(default="medium")
    language: str = Field(default="en", description="ISO language code of the source intake")
    next_action: str = Field(description="Recommended next step for sales or ops")

    def dedup_key(self) -> str:
        raw = "|".join([
            self.email_or_handle.strip().lower(),
            self.company.strip().lower(),
            self.use_case.strip().lower()[:120],
        ])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]