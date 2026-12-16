from app import cli


def test_cli_exit_code_follows_critical_flags(capsys):
    assert cli.main(["EXP-1001"]) == 0
    assert cli.main(["EXP-1002"]) == 1
    out = capsys.readouterr().out
    assert "FLAG critical EXP-001" in out


def test_cli_reads_a_report_file(tmp_path, samples):
    path = tmp_path / "report.json"
    path.write_text(samples["INC-2002"].model_dump_json())
    assert cli.main([str(path), "--json"]) == 0
