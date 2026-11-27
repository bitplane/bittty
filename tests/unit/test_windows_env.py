"""The environment block winpty is handed when spawning a child."""

from bittty.pty.windows import environment_block


def test_environment_is_null_separated_key_value_pairs():
    env = {"PATH": "/bin", "USER": "test", "HOME": "/home/test"}

    block = environment_block(env)

    assert block == "PATH=/bin\0USER=test\0HOME=/home/test\0"
    assert dict(part.split("=", 1) for part in block.rstrip("\0").split("\0")) == env


def test_empty_environment_is_an_empty_block():
    assert environment_block({}) == ""


def test_values_with_special_characters_pass_through_unchanged():
    env = {"PATH": "C:\\Program Files;C:\\Windows", "TEMP": "C:\\Temp\\with spaces"}

    assert environment_block(env) == "PATH=C:\\Program Files;C:\\Windows\0TEMP=C:\\Temp\\with spaces\0"
