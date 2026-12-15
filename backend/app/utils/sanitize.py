"""Input sanitization and canonicalization helpers."""


def normalize_email(email: str) -> str:
    """Canonicalize an email address for uniqueness and lookup."""
    return email.strip().lower()


def clean_text(value: str) -> str:
    """Trim leading/trailing whitespace and collapse internal control characters."""
    return " ".join(value.strip().split())


def clean_optional_text(value: str | None) -> str | None:
    """Normalize optional string input, converting empty strings to None."""
    if value is None:
        return None
    cleaned = clean_text(value)
    return cleaned if cleaned else None
