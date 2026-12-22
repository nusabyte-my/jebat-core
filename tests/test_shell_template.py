"""The guarded PHP console template: renders safely, refuses unsafe input.

Run: python -m pytest tests/test_shell_template.py -q
"""

import subprocess

import pytest

from jebat.features.pentest.shell_template import render_php_console

pytestmark = pytest.mark.unit

KEY = "0123456789abcdef0123456789abcdef"


def test_renders_guards():
    php = render_php_console("10.1.2.3", KEY)
    assert "$allowedIp = '10.1.2.3';" in php
    assert f"$authKey   = '{KEY}';" in php
    assert "hash_equals($authKey, (string) ($_POST['k'] ?? ''))" in php
    assert "http_response_code(404)" in php
    assert "error_log(" in php
    assert "@cleanup" not in php  # opt-in only


def test_self_destruct_is_opt_in():
    php = render_php_console("10.1.2.3", KEY, self_destruct=True)
    assert "$cmd === '@cleanup'" in php and "unlink(__FILE__)" in php


@pytest.mark.parametrize("ip", ["not-an-ip", "", "10.1.2.3; rm -rf /", "example.com"])
def test_rejects_non_ip(ip):
    with pytest.raises(ValueError):
        render_php_console(ip, KEY)


def test_rejects_short_key():
    with pytest.raises(ValueError, match="at least"):
        render_php_console("10.1.2.3", "short")


@pytest.mark.parametrize("key", ["a'bbbbbbbbbbbbbbbbbbbbbbbbbb", "a\\bbbbbbbbbbbbbbbbbbbbbbbbbb",
                                 "a\nbbbbbbbbbbbbbbbbbbbbbbbbbb"])
def test_rejects_key_that_escapes_the_php_literal(key):
    with pytest.raises(ValueError, match="quotes"):
        render_php_console("10.1.2.3", key)


def test_rendered_file_is_valid_php(tmp_path):
    php_bin = subprocess.run(["which", "php"], capture_output=True, text=True).stdout.strip()
    if not php_bin:
        pytest.skip("php not installed")
    out = tmp_path / "console.php"
    out.write_text(render_php_console("127.0.0.1", KEY, self_destruct=True))
    check = subprocess.run(["php", "-l", str(out)], capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr
