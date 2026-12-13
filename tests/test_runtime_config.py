import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app_core.runtime_config import CONFIG_KEYS, load_runtime_env, save_runtime_env

class RuntimeConfigTests(unittest.TestCase):
    def test_saves_only_whitelisted_values_private_atomic_file(self):
        with tempfile.TemporaryDirectory() as td:
            env = {"MINIS_TV_IP":"10.2.3.4", "MINIS_TV_MQTT_PASSWORD":"fixture-not-secret", "AWS_SECRET_ACCESS_KEY":"not-saved"}
            path = save_runtime_env(env, td)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(set(json.loads(path.read_text())), {"MINIS_TV_IP", "MINIS_TV_MQTT_PASSWORD"})

    def test_load_restores_wifi_and_private_credentials(self):
        with tempfile.TemporaryDirectory() as td:
            save_runtime_env({"MINIS_TV_IP":"10.2.3.4", "MINIS_TV_MQTT_USER":"fixture-user", "MINIS_TV_MQTT_PASSWORD":"fixture-pass"}, td)
            env = {}
            result = load_runtime_env(td, environ=env, discover_wifi=False)
            self.assertEqual(env["MINIS_TV_IP"], "10.2.3.4")
            self.assertEqual(result["MINIS_TV_MQTT_PASSWORD"], "fixture-pass")

    def test_current_environment_overrides_saved(self):
        with tempfile.TemporaryDirectory() as td:
            save_runtime_env({"MINIS_TV_IP":"10.2.3.4"}, td)
            env = {"MINIS_TV_IP":"10.2.3.5"}
            load_runtime_env(td, environ=env, discover_wifi=False)
            self.assertEqual(env["MINIS_TV_IP"], "10.2.3.5")

    def test_rejects_invalid_entries_and_never_fails_without_wifi(self):
        with tempfile.TemporaryDirectory() as td:
            save_runtime_env({"MINIS_TV_IP":"10.2.3.4", "MINIS_TV_HOST_IP":"10.2.3.8"}, td)
            env = {}
            with patch("app_core.runtime_config._wifi_ip", return_value=None):
                load_runtime_env(td, environ=env)
            self.assertEqual(env["MINIS_TV_IP"], "10.2.3.4")
            self.assertEqual(env['MINIS_TV_HOST_IP'],'127.0.0.1')
            path = Path(td)/"runtime-env.json"
            path.write_text('{"MINIS_TV_IP":"-bad", "UNRELATED":"x"}')
            path.chmod(0o600)
            env = {}
            load_runtime_env(td, environ=env, discover_wifi=False)
            self.assertNotIn("MINIS_TV_IP", env)

    def test_current_empty_values_do_not_erase_persisted(self):
        with tempfile.TemporaryDirectory() as td:
            save_runtime_env({"MINIS_TV_IP":"10.2.3.4"}, td)
            env = {"MINIS_TV_IP":""}
            load_runtime_env(td, environ=env, discover_wifi=False)
            self.assertEqual(env["MINIS_TV_IP"], "10.2.3.4")

if __name__ == '__main__': unittest.main()
