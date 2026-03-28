"""
Pydantic models for transaction sync.
Integers on the wire (client sends integers, server converts to Decimal128 for MongoDB).
"""
from pydantic import BaseModel, Field, field_validator
from typing import Literal
from decimal import Decimal


class SplitItemModel(BaseModel):
    id: str
    category_id: str
    amount: int  # INTEGER — same unit as parent
    note: str = ""


class TransactionSyncModel(BaseModel):
    id: str
    user_id: str
    type: Literal["expense", "income", "transfer"]
    amount: int  # INTEGER — IDR: full rupiah, USD: cents
    currency: str
    native_amount: int
    native_currency: str
    exchange_rate: float
    account_id: str
    transfer_group_id: str | None = None
    category_id: str
    tags: list[str] = []
    note: str = ""
    is_split: bool = False
    parent_id: str | None = None
    split_items: list[SplitItemModel] = []
    source: Literal["manual", "ocr", "api"] = "manual"
    raw_ocr_text: str | None = None
    ocr_merchant_name: str | None = None
    ocr_confidence: float | None = None
    ocr_flagged: bool = False
    created_at: str  # ISO 8601
    updated_at: str  # ISO 8601 — LWW key
    deleted_at: str | None = None

    @field_validator("amount", "native_amount")
    @classmethod
    def must_be_reasonable(cls, v: int) -> int:
        if abs(v) > 10_000_000_000_000:  # 10 trillion IDR max
            raise ValueError(f"Amount {v} exceeds maximum allowed value")
        return v

    def to_mongo_doc(self) -> dict:
        """Convert to MongoDB document with Decimal128 amounts."""
        from bson import Decimal128
        doc = self.model_dump()
        doc["amount"]        = Decimal128(str(self.amount))
        doc["native_amount"] = Decimal128(str(self.native_amount))
        doc["_id"]           = doc.pop("id")
        for item in doc.get("split_items", []):
            item["amount"] = Decimal128(str(item["amount"]))
        return doc


class AccountSyncModel(BaseModel):
    id: str
    user_id: str
    name: str
    type: Literal["cash", "bank", "ewallet", "credit_card", "investment"]
    currency: str
    balance: int
    color: str
    icon: str
    is_active: bool = True
    created_at: str
    updated_at: str
    deleted_at: str | None = None

    def to_mongo_doc(self) -> dict:
        from bson import Decimal128
        doc = self.model_dump()
        doc["balance"] = Decimal128(str(self.balance))
        doc["_id"]     = doc.pop("id")
        return doc


class CategorySyncModel(BaseModel):
    id: str
    user_id: str
    name: str
    icon: str
    color: str
    type: Literal["expense", "income"]
    financial_type: Literal["need", "want", "investment"]
    parent_id: str | None = None
    created_at: str
    updated_at: str
    deleted_at: str | None = None

    def to_mongo_doc(self) -> dict:
        doc = self.model_dump()
        doc["_id"] = doc.pop("id")
        return doc
