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
