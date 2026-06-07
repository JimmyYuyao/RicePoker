"""RicePoker Guandan referee package."""

from .guandan_referee import GuandanReferee, analyze_play, deal, validate_game

__all__ = ["GuandanAgent", "GuandanReferee", "analyze_play", "deal", "validate_game"]


def __getattr__(name):
    if name == "GuandanAgent":
        from .guandan_agent import GuandanAgent

        return GuandanAgent
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
