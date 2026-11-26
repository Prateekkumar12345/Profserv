import logging
import sys


def configure_logging(debug: bool = False) -> None:
    """Configure simple, consistent application logging."""
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
