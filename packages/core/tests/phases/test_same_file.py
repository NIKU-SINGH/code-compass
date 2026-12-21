import pytest

from compass_core.phases.same_file import local_names


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("def f(a, /, b, *c, d, **e):\n    pass\n", {"a", "b", "c", "d", "e"}),
        ("def f():\n    x = 1\n    for y in z:\n        pass\n", {"x", "y"}),
        ("def f():\n    import os.path\n    from m import g as h\n", {"os", "h"}),
        ("def f():\n    try:\n        pass\n    except E as err:\n        pass\n", {"err"}),
        (
            "def f():\n    def inner():\n        hidden = 1\n    class K:\n        pass\n",
            {"inner", "K"},
        ),
        ("def f():\n    [v for v in range(3)]\n    lambda w: w\n", set()),
        ("def f():\n    global g\n    g = 1\n", set()),
        ("    async def m(self):\n        with open(p) as fh:\n            pass\n", {"self", "fh"}),
        ("@dec\ndef f(a):\n    pass\n", {"a"}),
        ("not python (", set()),
    ],
)
def test_local_names(source: str, expected: set[str]) -> None:
    assert local_names(source) == frozenset(expected)
