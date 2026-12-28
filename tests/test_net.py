"""連線工具：傳到一半斷線要重試，最後才丟 NetError。不連網。"""
import gzip
import http.client

import pytest

from alphascope.data import net


class _Resp:
    def __init__(self, result, encoding=None):
        self.result, self.headers = result, {"Content-Encoding": encoding}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def replies(monkeypatch):
    queue = []

    class Opener:
        def open(self, req, timeout):
            return queue.pop(0)

    monkeypatch.setattr(net.urllib.request, "build_opener", lambda *h: Opener())
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    return queue


def test_connection_cut_in_the_middle_is_retried(replies):
    replies += [_Resp(http.client.IncompleteRead(b"x" * 10)), _Resp(gzip.compress(b"abc" * 50)[:-12], "gzip"), _Resp(b"ok")]
    assert net.get_bytes("https://example.test/a") == b"ok"
    assert not replies


def test_repeated_cuts_end_as_neterror(replies):
    replies += [_Resp(http.client.IncompleteRead(b"")) for _ in range(2)]
    with pytest.raises(net.NetError):
        net.get_bytes("https://example.test/a", retries=1)
