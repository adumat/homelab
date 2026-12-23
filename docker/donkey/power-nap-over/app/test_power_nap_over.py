"""Run with: mise exec -- python3 -m unittest discover -s docker/donkey/power-nap-over/app"""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

spec = importlib.util.spec_from_file_location(
    'power_nap_over', Path(__file__).with_name('power-nap-over.py'))
pno = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pno)

OB = (pno.UPSPowerStatus.ON_BATTERY, 80.0, 'OB DISCHRG')
OB_LOW = (pno.UPSPowerStatus.ON_BATTERY, 15.0, 'OB LB DISCHRG')
OL = (pno.UPSPowerStatus.ONLINE, 80.0, 'OL CHRG')
UNKNOWN = (pno.UPSPowerStatus.UNKNOWN, 0.0, 'UNREACHABLE')

NODES = {'cp': '10.0.0.10', 'worker': '10.0.0.21'}

# Logs its arguments; a file named fail-<ip> makes calls to that node fail.
FAKE_TALOSCTL = '''#!/bin/sh
echo "$*" >> "{dir}/calls"
for ip in {ips}; do
  case " $* " in *" $ip "*) [ -e "{dir}/fail-$ip" ] && {{ echo "boom" >&2; exit 1; }} ;; esac
done
echo '{{"spec":{{"stage":"running"}}}}'
'''


class PowerNapOverTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.talosctl = self.dir / 'talosctl'
        self.talosctl.write_text(FAKE_TALOSCTL.format(dir=self.dir, ips=' '.join(NODES.values())))
        self.talosctl.chmod(0o755)

        self.now = 1000.0
        self.ups = OL
        self.down = set()
        self.power_lost_at = None
        self.woken = []
        self.output = io.StringIO()
        for ctx in (
            mock.patch.object(pno.TalosMonitor, '_setup_talosconfig',
                              lambda talos: setattr(talos, '_talosconfig_path', '/dev/null')),
            mock.patch.object(pno, 'time', SimpleNamespace(time=lambda: self.now, sleep=self.sleep)),
            contextlib.redirect_stdout(self.output),
        ):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def sleep(self, seconds):
        self.now += seconds
        if self.power_lost_at is not None and self.now >= self.power_lost_at:
            self.ups = OB

    def make(self, delay=45, wake_nodes=True):
        config = {
            'server_groups': [
                {'name': 'nas', 'priority': 1, 'boot_delay_after_group': 120, 'servers': [
                    {'name': 'nas', 'ip': '10.0.0.5', 'mac': '00:00:00:00:00:05', 'type': 'nas',
                     'auto_wake_on_crash': True}]},
                {'name': 'nodes', 'priority': 2, 'boot_delay_after_group': 90, 'servers': [
                    {'name': n, 'ip': ip, 'mac': '00:00:00:00:00:01', 'type': 'talos',
                     'auto_wake_on_crash': wake_nodes}
                    for n, ip in NODES.items()]},
            ],
            'ups': {'host': 'localhost', 'name': 'ups', 'min_charge': 50},
            'monitoring': {'check_interval': 300, 'fsd_timer_duration': 120},
            'talos': {'enabled': True, 'talosctl_path': str(self.talosctl)},
        }
        if delay is not None:
            config['monitoring']['forced_shutdown_delay'] = delay
        path = self.dir / 'config.yaml'
        path.write_text(yaml.safe_dump(config))
        app = pno.PowerNapOver(str(path))
        app.nut.get_status = lambda: self.ups
        app._ping = lambda ip: ip not in self.down
        app.notifier.send = mock.Mock()
        app._wake_server = lambda server: self.woken.append((server['name'], self.now))
        return app

    def tick(self, app, ups, advance=0):
        self.now += advance
        self.ups = ups
        app.tick()

    def shutdowns(self):
        calls = self.dir / 'calls'
        lines = calls.read_text().splitlines() if calls.exists() else []
        return sorted(line for line in lines if ' shutdown ' in line)

    def test_forces_every_talos_node_after_delay(self):
        app = self.make()
        self.tick(app, OB)
        self.tick(app, OB, 44)
        self.assertEqual(self.shutdowns(), [])
        self.tick(app, OB, 1)
        calls = self.shutdowns()
        self.assertEqual(len(calls), 2)
        for call, ip in zip(calls, NODES.values()):
            self.assertIn(f'-n {ip} -e {ip} shutdown --force --wait=false', call)

    def test_forces_only_once_per_outage(self):
        app = self.make()
        self.tick(app, OB)
        self.tick(app, OB, 50)
        self.tick(app, OB, 10)
        self.tick(app, OB, 100)
        self.assertEqual(len(self.shutdowns()), 2)

    def test_forces_even_if_a_server_was_already_down(self):
        app = self.make()
        self.down = {'10.0.0.21'}
        self.tick(app, OB)
        self.tick(app, OB, 10)
        self.assertEqual(app._state, pno.AppState.WAITING_SHUTDOWN)
        self.tick(app, OB, 40)
        self.assertEqual(len(self.shutdowns()), 2)

    def test_low_battery_forces_without_waiting(self):
        app = self.make()
        self.tick(app, OB)
        self.tick(app, OB_LOW, 5)
        self.assertEqual(len(self.shutdowns()), 2)

    def test_short_outage_does_not_force_and_restarts_the_clock(self):
        app = self.make()
        self.tick(app, OB)
        self.tick(app, OB, 40)
        self.tick(app, OL, 2)
        self.tick(app, OB, 10)
        self.tick(app, OB, 40)
        self.assertEqual(self.shutdowns(), [])
        self.tick(app, OB, 5)
        self.assertEqual(len(self.shutdowns()), 2)

    def test_does_not_force_while_ups_status_is_unknown(self):
        app = self.make()
        self.tick(app, OB)
        self.tick(app, UNKNOWN, 60)
        self.assertEqual(self.shutdowns(), [])

    def test_retries_only_the_nodes_that_failed(self):
        app = self.make()
        marker = self.dir / 'fail-10.0.0.21'
        marker.touch()
        self.tick(app, OB)
        self.tick(app, OB, 50)
        marker.unlink()
        self.tick(app, OB, 10)
        self.tick(app, OB, 10)
        calls = self.shutdowns()
        self.assertEqual(sum('10.0.0.10' in c for c in calls), 1)
        self.assertEqual(sum('10.0.0.21' in c for c in calls), 2)
        self.assertIn('boom', self.output.getvalue())

    def test_disabled_without_delay_in_config(self):
        app = self.make(delay=None)
        self.tick(app, OB)
        self.tick(app, OB_LOW, 110)
        self.assertEqual(self.shutdowns(), [])

    def test_notifies_once_naming_failed_nodes(self):
        app = self.make()
        (self.dir / 'fail-10.0.0.21').touch()
        self.tick(app, OB)
        app.notifier.send.reset_mock()
        self.tick(app, OB, 50)
        self.tick(app, OB, 10)
        sent = [c for c in app.notifier.send.call_args_list if c.args[0] == 'Forced Node Shutdown']
        self.assertEqual(len(sent), 1)
        self.assertIn('worker', sent[0].args[1].split('Failed')[1])

    def test_stage_query_targets_the_node_as_endpoint(self):
        app = self.make()
        self.assertEqual(app.talos.get_machine_stage('10.0.0.10'), 'running')
        self.assertIn('-n 10.0.0.10 -e 10.0.0.10 get', (self.dir / 'calls').read_text())

    def test_slow_version_check_does_not_disable_talos(self):
        timeout = pno.subprocess.TimeoutExpired('talosctl', 5)
        with mock.patch.object(pno.subprocess, 'run', side_effect=timeout):
            app = self.make()
        self.assertTrue(app.talos.is_available)

    def test_missing_talosctl_disables_talos(self):
        self.talosctl.unlink()
        self.assertFalse(self.make().talos.is_available)

    def test_after_a_restart_wakes_the_nas_then_the_nodes_with_delays(self):
        app = self.make()
        self.down = {'10.0.0.5', *NODES.values()}
        self.tick(app, OL)
        self.assertEqual(self.woken, [('nas', 1000), ('cp', 1120), ('worker', 1135)])
        self.assertEqual(app._state, pno.AppState.NORMAL)

    def test_does_not_wait_when_nothing_is_left_to_wake(self):
        app = self.make()
        self.down = {'10.0.0.5'}
        self.tick(app, OL)
        self.assertEqual(self.woken, [('nas', 1000)])
        self.assertEqual(self.now, 1000)

    def test_gives_woken_servers_a_full_interval_to_boot(self):
        app = self.make()
        self.down = {'10.0.0.5', '10.0.0.10'}
        self.tick(app, OL)
        self.tick(app, OL, 299)
        self.assertEqual(len(self.woken), 2)
        self.tick(app, OL, 1)
        self.assertEqual(len(self.woken), 4)

    def test_leaves_servers_without_the_flag_off(self):
        app = self.make(wake_nodes=False)
        self.down = {'10.0.0.5', *NODES.values()}
        self.tick(app, OL)
        self.assertEqual([name for name, _ in self.woken], ['nas'])

    def test_power_loss_between_wakes_stops_waking(self):
        for state in (pno.AppState.NORMAL, pno.AppState.WAKING):
            with self.subTest(state=state):
                self.woken.clear()
                app = self.make()
                app._state = state
                self.down = {'10.0.0.5', *NODES.values()}
                self.power_lost_at = self.now + 30
                self.tick(app, OL)
                self.assertEqual([name for name, _ in self.woken], ['nas'])
                self.assertEqual(app._state, pno.AppState.POWER_FAILURE)
                self.assertLessEqual(self.now, self.power_lost_at + 10)
                self.power_lost_at = None


if __name__ == '__main__':
    unittest.main()
