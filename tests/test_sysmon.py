"""Unit tests for pure-stdlib Linux /proc and /sys parsers and LinuxSysCollector."""

import time
import unittest

from turbo360.sysmon.collector import (
    LinuxSysCollector,
    compute_cpu_percentages,
    parse_proc_diskstats,
    parse_proc_meminfo,
    parse_proc_net_dev,
    parse_proc_pid_stat,
    parse_proc_stat,
    sort_processes,
)
from turbo360.sysmon.models import ProcessInfo


class TestSysmonParsers(unittest.TestCase):
    def test_proc_stat_and_cpu_deltas(self) -> None:
        s1 = "cpu  1000 100 300 8500 100 0 0 0 0 0\ncpu0 500 50 150 4250 50 0 0 0\n"
        s2 = "cpu  1250 150 400 9050 150 0 0 0 0 0\ncpu0 650 50 200 4550 50 0 0 0\n"
        p1 = parse_proc_stat(s1)
        p2 = parse_proc_stat(s2)

        total, user, sys_p, iowait = compute_cpu_percentages(p1["cpu"], p2["cpu"])
        # deltas: du=300, ds=100, didle=550, dio=50 -> dt=1000 -> total=(1000-600)/1000 = 40%
        self.assertAlmostEqual(total, 40.0, places=2)
        self.assertAlmostEqual(user, 30.0, places=2)
        self.assertAlmostEqual(sys_p, 10.0, places=2)
        self.assertAlmostEqual(iowait, 5.0, places=2)

        # Zero-delta & None safety
        self.assertEqual(compute_cpu_percentages(None, p2["cpu"]), (0.0, 0.0, 0.0, 0.0))
        self.assertEqual(compute_cpu_percentages(p2["cpu"], p2["cpu"]), (0.0, 0.0, 0.0, 0.0))

    def test_proc_meminfo(self) -> None:
        raw = "\n".join(
            [
                "MemTotal:       16000000 kB",
                "MemFree:         2000000 kB",
                "MemAvailable:   12000000 kB",
                "Buffers:          100000 kB",
                "Cached:          3900000 kB",
                "SwapTotal:       4000000 kB",
                "SwapFree:        3000000 kB",
            ]
        )
        m = parse_proc_meminfo(raw)
        self.assertEqual(m.total_bytes, 16000000 * 1024)
        self.assertEqual(m.used_bytes, 4000000 * 1024)
        self.assertAlmostEqual(m.pct, 25.0, places=2)
        self.assertAlmostEqual(m.swap_pct, 25.0, places=2)
        self.assertEqual(parse_proc_meminfo("").pct, 0.0)

    def test_proc_net_dev_and_diskstats(self) -> None:
        net_raw = (
            "Inter-| Receive | Transmit\n"
            " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs\n"
            "    lo: 1234 10 0 0 0 0 0 0 1234 10 0\n"
            "  wlp87s0: 987654 100 0 0 0 0 0 0 321000 50 0\n"
        )
        parsed_net = parse_proc_net_dev(net_raw)
        self.assertEqual(parsed_net["lo"], (1234, 1234))
        self.assertEqual(parsed_net["wlp87s0"], (987654, 321000))

        disk_raw = (
            "   8 0 sda 10 0 200 1 20 0 400 2 0 1 1\n"
            "   8 1 sda1 10 0 200 1 20 0 400 2 0 1 1\n"
            " 259 0 nvme0n1 5 0 100 1 10 0 300 2 0 1 1\n"
        )
        parsed_disk = parse_proc_diskstats(disk_raw)
        self.assertIn("sda", parsed_disk)
        self.assertIn("nvme0n1", parsed_disk)
        self.assertNotIn("sda1", parsed_disk)
        self.assertEqual(parsed_disk["sda"], (200 * 512, 400 * 512))

    def test_proc_pid_stat_with_spaces_and_parens(self) -> None:
        # 22 numeric fields after ') S' where index 11=utime(50), 12=stime(25), 21=rss(4096)
        after = ["S", "1", "100", "100", "0", "-1", "4194304", "10", "0", "0", "0",
                 "50", "25", "0", "0", "20", "0", "4", "0", "12345", "100000", "4096"]
        raw = "4321 (Web Content (foo)) " + " ".join(after)
        parsed = parse_proc_pid_stat(raw)
        self.assertIsNotNone(parsed)
        pid, comm, state, ticks, rss = parsed  # type: ignore[misc]
        self.assertEqual(pid, 4321)
        self.assertEqual(comm, "Web Content (foo)")
        self.assertEqual(state, "S")
        self.assertEqual(ticks, 75)
        self.assertEqual(rss, 4096)

    def test_sort_processes(self) -> None:
        p1 = ProcessInfo(10, "a", 5.0, 20.0, 200, "S", "zebra")
        p2 = ProcessInfo(2, "b", 40.0, 5.0, 50, "R", "alpha")
        self.assertEqual([p.pid for p in sort_processes([p1, p2], "cpu")], [2, 10])
        self.assertEqual([p.pid for p in sort_processes([p1, p2], "mem")], [10, 2])
        self.assertEqual([p.pid for p in sort_processes([p1, p2], "pid")], [2, 10])
        self.assertEqual([p.pid for p in sort_processes([p1, p2], "name")], [2, 10])

    def test_live_collector_two_ticks(self) -> None:
        c = LinuxSysCollector(history_len=10)
        s1 = c.sample()
        time.sleep(0.12)
        s2 = c.sample()
        self.assertGreater(s2.mem.total_bytes, 0)
        self.assertGreaterEqual(s2.cpu.core_count, 1)
        self.assertEqual(len(s1.cpu_history), 0)
        self.assertEqual(len(s2.cpu_history), 1)
        self.assertGreater(len(s2.processes), 0)
        for sensor in s2.temps:
            self.assertGreater(sensor.temp_c, 0.0)


if __name__ == "__main__":
    unittest.main()
