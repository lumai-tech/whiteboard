from __future__ import annotations

from collections.abc import ItemsView, Iterator, KeysView, ValuesView
from typing import Any


class Data:
    """SUAVE-style open container supporting both attribute and dict access.

    Usage::

        d = Data(x=1, y=2)
        d["x"]          # 1
        d.x             # 1
        d.append("z", 3)
        "z" in d        # True
        list(d)         # ["x", "y", "z"]
    """

    def __init__(self, **kwargs: Any) -> None:
        self.__dict__.update(kwargs)

    def __getitem__(self, key: str) -> Any:
        return self.__dict__[key]

    def __setitem__(self, key: str, val: Any) -> None:
        self.__dict__[key] = val

    def __contains__(self, key: object) -> bool:
        return key in self.__dict__

    def __iter__(self) -> Iterator[str]:
        return iter(self.__dict__)

    def __repr__(self) -> str:
        fields = ", ".join(f"{k}={v!r}" for k, v in self.__dict__.items())
        return f"Data({fields})"

    def keys(self) -> KeysView[str]:
        return self.__dict__.keys()

    def values(self) -> ValuesView[Any]:
        return self.__dict__.values()

    def items(self) -> ItemsView[str, Any]:
        return self.__dict__.items()

    def get(self, key: str, default: Any = None) -> Any:
        return self.__dict__.get(key, default)

    def append(self, key: str, val: Any) -> None:
        """Alias for __setitem__ — preserved for SUAVE convention."""
        self.__dict__[key] = val
