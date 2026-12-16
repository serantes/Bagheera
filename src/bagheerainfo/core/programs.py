"""Starting the other applications of the suite."""
import importlib.util
import shutil
import sys


def suite_command(package):
    """Return the program and first arguments of an application of the suite.

    The one of the current Python environment, so that it is the same version
    (another one may not know the options, or keep its data in another way);
    the one in the PATH when it is not installed there.

    Args:
        package (str): The name of its package, the same as its program.

    Returns:
        tuple[str, list[str]]: The program and its first arguments.
    """
    if importlib.util.find_spec(package) is None:
        program = shutil.which(package)
        if program:
            return program, []
    return sys.executable, ["-m", package]
