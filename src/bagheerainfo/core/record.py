"""Classes that only keep some values, without the dataclasses module.

Loading dataclasses (and inspect, which it uses) took a fifth of a search
for a person in Bagheera Search.
"""


class Record:
    """Base of the classes that keep some values.

    Two records are equal when they are of the same class and their values
    are. As they can be modified, they have no hash.
    """

    def __eq__(self, other):
        if other.__class__ is not self.__class__:
            return NotImplemented
        return self.__dict__ == other.__dict__

    __hash__ = None

    def __repr__(self):
        values = ", ".join(f"{name}={value!r}"
                           for name, value in self.__dict__.items())
        return f"{self.__class__.__qualname__}({values})"
