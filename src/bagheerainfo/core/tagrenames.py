"""
The new names of the renamed tags, in the settings of each application.

An application saves its settings whole, from what it has in memory. If a tag
is renamed in another one while it is open, its next save would bring back the
old name. So who renames a tag changes the settings file of the others and
notes the renaming there, and each application applies those that it does not
know yet before it saves.
"""
import json
import logging
import time

from .files import replace_file

logger = logging.getLogger(__name__)

# The tags renamed lately, the oldest first: [number, old name, new name].
# The numbers only go up.
TAG_RENAMES_KEY = "tag_renames"
# Enough for an application left open while many tags are renamed in another.
MAX_TAG_RENAMES = 200


def renamed_tag_value(tag, old_tag, new_tag):
    """Return the name of a tag after renaming ``old_tag``."""
    if tag == old_tag or tag.startswith(old_tag + "/"):
        return new_tag + tag[len(old_tag):]
    return tag


def renamed_tag_list(tags, old_tag, new_tag):
    """Return some tags after renaming ``old_tag``, each one only once."""
    return list(dict.fromkeys(
        renamed_tag_value(tag, old_tag, new_tag) for tag in tags))


def tag_renames(config, after=0):
    """Return the tag renames noted in a configuration.

    Args:
        config (dict): The configuration.
        after (int): Leave out those up to this number.

    Returns:
        list[tuple[int, str, str]]: The number, the old name and the new one
        of each rename, the oldest first.
    """
    noted = config.get(TAG_RENAMES_KEY)
    return [tuple(rename) for rename in (noted if isinstance(noted, list) else ())
            if isinstance(rename, (list, tuple))
            and [type(value) for value in rename] == [int, str, str]
            and rename[0] > after]


def last_tag_rename(config):
    """Return the number of the last tag rename noted; 0 without any."""
    return max((number for number, _old, _new in tag_renames(config)), default=0)


def note_tag_rename(config, old_tag, new_tag, number=None):
    """Note a tag rename in a configuration, which has it already applied.

    Args:
        config (dict): The configuration, changed in place.
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
        number (int | None): The number of the rename in another
            configuration; a new one by default.

    Returns:
        int: The number of the rename.
    """
    # The time, so that the numbers of a configuration restored from a backup
    # or started again are not used twice.
    number = max(number or time.time_ns(), last_tag_rename(config) + 1)
    renames = [list(rename) for rename in tag_renames(config)]
    config[TAG_RENAMES_KEY] = [
        *renames, [number, old_tag, new_tag]][-MAX_TAG_RENAMES:]
    return number


def unknown_tag_renames(path, config):
    """Return the renames noted in a file that a configuration does not have.

    Args:
        path (str): The file of the configuration.
        config (dict): What the application has in memory.

    Returns:
        list[tuple[int, str, str]]: As in tag_renames(); none if the file
        cannot be read (logged).
    """
    try:
        with open(path, "r", encoding="utf-8") as file:
            return tag_renames(json.load(file), last_tag_rename(config))
    except FileNotFoundError:
        return []
    except Exception:  # noqa: BLE001 - what called it goes on
        logger.warning("Could not read the configuration %s", path, exc_info=True)
        return []


def change_config_file(path, change):
    """Change a configuration file, starting from what it has now.

    Args:
        path (str): The file.
        change (Callable[[dict], None]): Receives the configuration of the
            file and changes it in place.

    Returns:
        bool: False when the file could not be read or written (logged); it
        is as it was. Without a file there is nothing to change.
    """
    try:
        with open(path, "r", encoding="utf-8") as file:
            text = file.read()
        config = json.loads(text)
        change(config)
        if config != json.loads(text):
            with replace_file(path) as file:
                json.dump(config, file, indent=4)
    except FileNotFoundError:
        return True
    except Exception:  # noqa: BLE001 - what called it goes on
        logger.warning("Could not change the configuration %s", path, exc_info=True)
        return False
    return True
