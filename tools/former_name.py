"""Up to 2.x this plugin was called Draftmaru. Installs and workspaces of that time are recognized by these names."""

DISPLAY = 'Draftmaru'
WORKSPACE = 'DraftmaruWorkspace'


def plugin_of(name):
    """Earlier plugin name of the original. A renamed fork does not replace someone else's plugin."""
    return 'draftmaru' if name == 'draftmaru' else None
