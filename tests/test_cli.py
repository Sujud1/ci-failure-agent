import pytest

from ci_failure_agent.cli import main


def test_help_and_version(capsys):
    assert main([]) == 0
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "cfa" in capsys.readouterr().out
