"""Provider contracts and explicit billing state for pilot requests."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ProviderPage:
    items: list[dict[str, Any]] = field(default_factory=list)
    http_status: int | None = None
    billed_amount: float | None = None
    charged: bool | None = None
    currency: str = "USD"
    unavailable_fields: dict[str, str] = field(default_factory=dict)
    response_shape: dict[str, Any] = field(default_factory=dict)


class ProviderError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int | None = None,
        billed_amount: float | None = None,
        charged: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.billed_amount = billed_amount
        self.charged = charged


class ChannelRadarProvider(Protocol):
    provider_id: str

    def search_accounts(self, query: str) -> ProviderPage: ...

    def search_videos(self, query: str, *, limit: int = 10) -> ProviderPage: ...

    def list_account_videos(self, account_ref: str, *, limit: int = 10) -> ProviderPage: ...
