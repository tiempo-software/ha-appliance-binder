"""Stand-in for pyspeex_noise in the local dev instance. See ../README.md."""


class AudioProcessor:
    """Never instantiated by the dev instance."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Refuse: the real library is not installed."""
        raise RuntimeError("pyspeex_noise stand-in: install the real package")
