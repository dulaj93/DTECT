from unittest.mock import Mock, call

import pytest

from dtect.hardware import relay_board
from dtect.config import Settings
from dtect.hardware.bench import Bench


@pytest.fixture
def board(monkeypatch):
    monkeypatch.setattr(relay_board, "_SERIAL_OK", True)
    board = relay_board.SerialRelayBoard(relay_board.CommLog())
    monkeypatch.setattr(board, "_open", Mock())
    monkeypatch.setattr(board, "command", Mock())
    return board


@pytest.mark.parametrize("version", ["v4", "v5"])
def test_connection_enables_startup_relays_then_supports_result_indicators(board, version):
    board.command.side_effect = [f"OK DTECT-CTRL {version}", "OK STARTUP", "OK RESULT PASS"]

    assert board.connect("/dev/controller")
    board.set_result_indicator("PASS")

    assert board.command.call_args_list == [call("PING"), call("STARTUP"), call("RESULT PASS")]


def test_startup_relay_requires_acknowledgement(board):
    board.command.side_effect = ["OK DTECT-CTRL v4", "OK OPEN"]

    with pytest.raises(relay_board.BoardError, match="did not confirm startup relay activation"):
        board.connect("/dev/controller")


def test_older_controller_connection_reports_missing_startup_support(board):
    board.command.return_value = "OK DTECT-CTRL v3"

    assert board.connect("/dev/controller")

    board.command.assert_called_once_with("PING")
    assert any("relay 16 on A15 requires" in line["text"] for line in board.log.since())


def test_heartbeat_restores_startup_relays_after_an_in_place_reset():
    board = relay_board.SerialRelayBoard(relay_board.CommLog())
    board.ident = "DTECT-CTRL v5"
    serial_port = Mock()
    serial_port.readline.side_effect = [
        b"OK READY DTECT-CTRL v5\n", b"OK DTECT-CTRL v5\n",
        b"OK STARTUP\n", b"OK DTECT-CTRL v5\n",
    ]
    board._ser = serial_port

    board.ping()
    board.ping()

    assert serial_port.write.call_args_list == [
        call(b"PING\n"), call(b"STARTUP\n"), call(b"PING\n"),
    ]


def test_stopping_backend_opens_test_outputs_without_switching_a14_off():
    settings = Settings()
    settings.hardware.simulate = False
    bench = Bench(settings)
    bench.board = Mock()

    bench.stop()

    bench.board.open_all.assert_called_once()
    bench.board.disable_system_relay.assert_not_called()
    bench.board.close.assert_called_once()


@pytest.mark.parametrize("reply", ["OK POWERDOWN", "OK OPEN"])
def test_system_relay_must_acknowledge_powerdown(board, reply):
    board.ident = "DTECT-CTRL v5"
    board.command.return_value = reply

    if reply == "OK POWERDOWN":
        assert board.disable_system_relay()
    else:
        with pytest.raises(relay_board.BoardError, match="relay A14 is off"):
            board.disable_system_relay()
    board.command.assert_called_once_with("POWERDOWN")


@pytest.mark.parametrize("accepted", [True, False])
def test_system_poweroff_waits_for_relay_and_restores_it_if_shutdown_fails(accepted):
    settings = Settings()
    settings.hardware.simulate = False
    bench = Bench(settings)
    bench.board = Mock()
    bench.board.disable_system_relay.return_value = True
    schedule = Mock(side_effect=None if accepted else RuntimeError("OS refused shutdown"))

    def poweroff():
        with bench.system_poweroff():
            bench.board.disable_system_relay.assert_called_once()
            schedule()

    if accepted:
        poweroff()
        bench.board.enable_startup_relays.assert_not_called()
        assert bench._stop.is_set()
    else:
        with pytest.raises(RuntimeError, match="OS refused"):
            poweroff()
        bench.board.enable_startup_relays.assert_called_once()
        assert not bench._stop.is_set()
