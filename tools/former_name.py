"""Up to 2.x this plugin was called Figma Flow. Installs and workspaces of that time are recognized by these names."""

DISPLAY = 'Figma Flow'
WORKSPACE = 'FigmaFlowWorkspace'


def plugin_of(name):
    """Earlier plugin name of the original. A renamed fork does not replace someone else's plugin."""
    return 'figma-flow' if name == 'draftmaru' else None
