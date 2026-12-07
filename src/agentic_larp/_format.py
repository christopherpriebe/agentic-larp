"""Pure formatters for durations and token counts."""


def format_duration(seconds: float) -> str:
    """Format seconds the way agent dashboards do.

    Args:
        seconds: A duration.

    Returns:
        ``"42s"``, ``"3m 7s"``, or ``"1h 12m"``.
    """
    whole = int(seconds)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"


def format_tokens(count: float) -> str:
    """Format a token count compactly.

    Args:
        count: A number of tokens.

    Returns:
        ``"950"``, ``"12.3k"``, or ``"1.24M"``.
    """
    if count >= 1_000_000:  # noqa: PLR2004 - one million is the unit boundary
        return f"{count / 1_000_000:.2f}M"
    if count >= 1_000:  # noqa: PLR2004 - one thousand is the unit boundary
        return f"{count / 1_000:.1f}k"
    return str(int(count))
