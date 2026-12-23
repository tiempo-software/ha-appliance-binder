"""Stand-in for pymicro_vad in the local dev instance. See ../README.md."""


class MicroVad:
    """Never instantiated by the dev instance."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Refuse: the real library is not installed."""
        raise RuntimeError("pymicro_vad stand-in: install the real package")
