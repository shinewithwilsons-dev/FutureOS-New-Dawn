"""The shared Future OS look, with a safe fallback when it is not installed."""
try:
    from future_welcome import theme
except ImportError:
    theme = None

SUNRISE = "#f26b3a"


def apply(app):
    return theme.apply_app(app, None, None) if theme is not None else None
