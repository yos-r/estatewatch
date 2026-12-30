from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ListingKey = Annotated[str, StringConstraints(pattern=r"^[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}$")]


class SearchResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    total: int = Field(alias="@odata.count", ge=0)
    value: list["SearchHit"]


class SearchHit(BaseModel):
    model_config = ConfigDict(strict=True)

    content: "ListingContent"


class ListingContent(BaseModel):
    model_config = ConfigDict(strict=True)

    listing_key: ListingKey = Field(alias="ListingKey")
    links: list["ShortLink"] = Field(alias="ShortLinks", min_length=1)
    tenant: int = Field(alias="TenantId")
    region: int = Field(alias="MacroRegionId")
    country: str = Field(alias="ListingCountryCode")
    transaction: int = Field(alias="TransactionTypeUID")
    is_viewable: bool = Field(alias="IsViewable")
    on_hold: bool = Field(alias="OnHoldListing")
    is_regional_office: bool = Field(alias="IsRegionalOffice")

    @property
    def external_id(self) -> str:
        return str(UUID(self.listing_key))


class ShortLink(BaseModel):
    model_config = ConfigDict(strict=True)

    path: NonEmptyText = Field(alias="ShortLink")
    language: NonEmptyText = Field(alias="LanguageCode")
