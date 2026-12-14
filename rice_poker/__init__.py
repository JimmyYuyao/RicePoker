"""RicePoker Guandan referee package."""

__all__ = ["GuandanAgent", "GuandanReferee", "analyze_play", "deal", "validate_game"]


def __getattr__(name):
    if name == "GuandanAgent":
        from .guandan_agent import GuandanAgent

        return GuandanAgent
    if name in __all__:
        from . import guandan_referee

        return getattr(guandan_referee, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
