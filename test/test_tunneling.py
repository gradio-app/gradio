import sys

import pytest

from gradio import Interface, networking
from gradio.tunneling import Tunnel

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="Skipped on Windows as Windows CI doesn't support tunneling",
)


@pytest.mark.flaky
def test_setup_tunnel():
    io = Interface(lambda x: x, "number", "number")
    io.launch(show_error=True, prevent_thread_lock=True)
    share_url = networking.setup_tunnel(
        io.server_name, io.server_port, io.share_token, io.share_server_address, None
    )
    assert isinstance(share_url, str)


def test_tunnel_keeps_reading_frpc_output(tmp_path):
    # A fake frpc that keeps logging after the share URL, on stdout and stderr.
    # It can only exit if something keeps reading its output.
    frpc = tmp_path / "frpc"
    frpc.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "print('start proxy success: https://abc.gradio.live', flush=True)\n"
        "for _ in range(10_000):\n"
        "    print('x' * 100, flush=True)\n"
        "    print('y' * 100, file=sys.stderr, flush=True)\n"
    )
    frpc.chmod(0o755)
    tunnel = Tunnel("127.0.0.1", 7000, "127.0.0.1", 7860, "token", None)
    assert tunnel._start_tunnel(str(frpc)) == "https://abc.gradio.live"
    assert tunnel.proc is not None
    assert tunnel.proc.wait(timeout=30) == 0
