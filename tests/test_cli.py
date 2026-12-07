from dzsrip.cli import main


def test_readers_list(capsys):
    assert main(["readers", "list"]) == 0
    assert capsys.readouterr().out.strip() == "kindle"


def test_readers_show(capsys):
    assert main(["readers", "show", "kindle"]) == 0
    output = capsys.readouterr().out
    assert "name: kindle" in output
    assert "content_selector: #kr-renderer" in output
    assert "next_button_name: Next page" in output


def test_readers_show_unknown_reader(capsys):
    assert main(["readers", "show", "missing"]) == 2
    assert "error:" in capsys.readouterr().err

def test_capture_test_verified_mode(monkeypatch, tmp_path):
    captured = {}

    def fake_run_capture_test(config, **kwargs):
        captured.update(kwargs)
        return True

    monkeypatch.setattr(
        "dzsrip.cli.run_capture_test",
        fake_run_capture_test,
    )

    result = main([
        "capture-test",
        "--reader",
        "kindle",
        "--mode",
        "verified",
        "--output-dir",
        str(tmp_path),
    ])

    assert result == 0
    assert captured["mode"] == "verified"
