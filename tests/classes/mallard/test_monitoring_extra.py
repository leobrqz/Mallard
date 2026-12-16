"""Unit tests for Mallard's extended retention series, low_tps rule and correlation data."""

from __future__ import annotations

import time

from app.classes.mallard import monitoring


def _row_factory(row):
    return row


def test_low_tps_rule_default_and_validation(tmp_path):
    config = monitoring.load_config(tmp_path)
    rule = config["rules"]["low_tps"]
    assert rule["enabled"] is False
    assert rule["threshold"] == 15.0
    assert rule["unit"] == "tps"
    updated, err = monitoring.validate_config_update(
        config, {"rules": {"low_tps": {"enabled": True, "threshold": 12.5}}}
    )
    assert not err and updated is not None
    assert updated["rules"]["low_tps"]["enabled"] is True
    assert updated["rules"]["low_tps"]["threshold"] == 12.5
    for bad in (0, -1, 21, "ten", True):
        updated, err = monitoring.validate_config_update(
            config, {"rules": {"low_tps": {"threshold": bad}}}
        )
        assert updated is None and err


def test_collector_handles_stopped_server_without_stats(tmp_path):
    """Background collection must not crash when a server has no runtime stats."""
    server_dir = tmp_path / "servers" / "srv"
    server_dir.mkdir(parents=True)

    class _Servers:
        @staticmethod
        def get_all_defined_servers():
            return [
                {
                    "server_id": "srv-1",
                    "server_name": "Stopped",
                    "path": str(server_dir),
                    "log_path": "logs/latest.log",
                }
            ]

        @staticmethod
        def get_server_instance_by_id(_server_id):
            raise ValueError("not loaded")

    class _Controller:
        servers = _Servers()

    class _Helper:
        @staticmethod
        def resolve_log_path(path):
            return path

    collector = monitoring.HistoryCollector(_Controller(), _Helper(), str(tmp_path))
    summary = collector.collect_once()
    assert summary["samples_written"] == 1
    history = monitoring.get_history(tmp_path, "srv-1", "15m")
    assert len(history["points"]) == 1
    assert history["points"][0]["running"] is False
    assert history["points"][0]["tps"] is None


def test_extended_history_host_history_and_correlation(tmp_path):
    now = int(time.time())
    conn = monitoring._connect(monitoring.db_path(tmp_path))
    try:
        with conn:
            conn.execute(
                """INSERT INTO server_samples(
                    ts, server_id, running, crashed, online, max_players, cpu, mem_bytes,
                    mem_percent, tps, mspt, tps_5m, tps_15m, entities, chunks,
                    jvm_mem_used_bytes, jvm_mem_max_bytes, gc_count, gc_time_ms, telemetry_source
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    now - 35, "srv", 1, 0, 2, 20, 12.5, 1024 ** 3, 25.0,
                    19.8, 4.2, 19.9, 20.0, 150, 420, 512 * 1024 * 1024,
                    2 * 1024 * 1024 * 1024, 12, 345.5, "mallard-bridge",
                ),
            )
            conn.execute(
                """INSERT INTO server_samples(
                    ts, server_id, running, crashed, online, max_players, cpu, mem_bytes,
                    mem_percent
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (now - 1, "srv", 1, 0, 1, 20, 8.0, 512 * 1024 * 1024, 12.0),
            )
            conn.execute(
                """INSERT INTO host_samples(
                    ts, cpu, mem_percent, disk_free_percent, disk_free_bytes,
                    disk_read_bps, disk_write_bps, net_sent_bps, net_recv_bps
                ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (now - 1, 11.2, 55.0, 42.5, 500000, 100.5, 200.5, 300.5, 400.5),
            )
            conn.execute(
                "INSERT INTO alert_events(ts, server_id, rule_id, kind, severity, message, value, discord_status) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (now - 10, "srv", "low_tps", "firing", "warning", "Low TPS", 9.5, "disabled"),
            )
        history = monitoring.get_history(tmp_path, "srv", "15m")
        assert len(history["points"]) == 2
        point = next(p for p in history["points"] if p["tps"] is not None)
        assert point["tps"] == 19.8 and point["mspt"] == 4.2
        assert point["tps_5m"] == 19.9 and point["tps_15m"] == 20.0
        assert point["entities"] == 150 and point["chunks"] == 420
        assert point["jvm_used_mb"] == 512.0 and point["jvm_max_mb"] == 2048.0
        assert point["gc_runs"] == 12 and point["gc_time_ms"] == 345.5
        empty = next(p for p in history["points"] if p["tps"] is None)
        assert empty["entities"] is None and empty["jvm_used_mb"] is None
        assert history["events"] and history["events"][0]["rule_id"] == "low_tps"
        assert history["last_collected"] is not None
        assert history["series_sources"]["tick"] == "mallard-bridge"
        host = monitoring.get_host_history(tmp_path, "15m")
        assert host["points"] and host["points"][0]["disk_read_bps"] == 100.5
        assert host["points"][0]["net_recv_bps"] == 400.5
        corr = monitoring.get_correlation_data(tmp_path, "srv", now - 1, 60)
        assert corr["sample"]["online"] == 1
        assert corr["before"]["ts"] == now - 35
        assert corr["events"] and corr["events"][0]["message"] == "Low TPS"
        invalid_range = None
        try:
            monitoring.get_history(tmp_path, "srv", "custom", 100, 50)
        except ValueError as exc:
            invalid_range = exc
        assert invalid_range is not None
    finally:
        conn.close()
