"""Data models for Vietnamese Tax Code Lookup."""
from dataclasses import dataclass, field, asdict
from typing import Dict, Any


STATUS_FOUND = 'found'
STATUS_NOT_FOUND = 'not_found'
STATUS_PROVIDER_ERROR = 'provider_error'

HINT_LEGACY_PERSONAL = 'legacy_possible'


@dataclass
class TaxLookupResult:
    """Standardized tax lookup result object."""

    tax_code: str
    company_name: str = ''
    address: str = ''
    representative: str = ''
    status: str = STATUS_NOT_FOUND  # found | not_found | provider_error
    source: str = ''               # vietqr | esgoo | gdt | gdt_public | gdt_personal
    tax_status: str = ''           # provider label, e.g. "NNT đang hoạt động"
    hint: str = ''
    personal_register_queried: bool = False
    personal_data: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """Convert to standard dictionary."""
        return asdict(self)
