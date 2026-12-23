"""The one error every build step raises, in a module of its own so that build.py and godot.py both import it."""


class BuildError(Exception):
    """The release could not be built; the message says why."""
