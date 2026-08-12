"""Exception classes for vn_tax_lookup."""


class TaxLookupError(Exception):
    """Base exception for tax lookup error."""
    pass


class ProviderUnavailable(TaxLookupError):
    """Raised when a tax provider is down or returns HTTP error."""
    pass


class GdtBlockedError(ProviderUnavailable):
    """Raised when GDT edge WAF blocks or rate-limits requests."""
    pass


class GdtPublicBlockedError(ProviderUnavailable):
    """Raised when GDT public endpoint rate-limits or blocks requests."""
    pass
