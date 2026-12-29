"""Loggers that load the logging module when they are first used.

Loading it took a tenth of the start of Bagheera Search, which seldom has
anything to log.
"""


class LazyLogger:
    """Stands for the logging.Logger with a name."""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, attribute):
        import logging
        return getattr(logging.getLogger(self._name), attribute)
