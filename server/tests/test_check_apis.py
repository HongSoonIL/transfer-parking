from cli.check_apis import run


def test_one_failure_does_not_stop_the_rest(capsys):
    def blocked():
        raise RuntimeError("막힘")

    assert run([("가", blocked), ("나", lambda: {})]) is False
    out = capsys.readouterr().out
    assert "가: 실패: 막힘" in out and "나: 정상" in out
    assert run([("나", lambda: {})]) is True
