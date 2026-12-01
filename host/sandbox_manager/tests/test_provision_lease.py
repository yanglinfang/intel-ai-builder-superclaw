import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from sandbox_manager.broker_client import provision, provision_lease as pool
from sandbox_manager.broker_client.provision_wire import (
    ProvisionSession, ProvisionWireError, TO_BROKER, TO_OWNER,
)

class LeaseTests(unittest.TestCase):
    def setUp(self):
        pool.close()
        self.clock = patch.object(pool.time, "monotonic", return_value=100).start()
        self.timer = patch.object(pool.threading, "Timer").start()
        self.addCleanup(patch.stopall)
        self.addCleanup(pool.close)

    def lease(self, key=("broker", "owner", "paths", "acl")):
        cleanup = Mock()
        resources = ExitStack()
        resources.callback(cleanup)
        lease = pool.Lease(key, Mock(), Mock(), Mock(), resources, 1000)
        pool.keep(lease)
        return lease, cleanup

    def test_same_configuration_reuses_without_extending_deadline(self):
        lease, cleanup = self.lease()
        self.assertIs(pool.take(lease.key), lease)
        self.assertEqual(lease.deadline, 1000)
        self.assertEqual(lease.remaining, 31)
        cleanup.assert_not_called()

    def test_every_binding_change_revokes(self):
        for index in range(4):
            lease, cleanup = self.lease()
            changed = list(lease.key)
            changed[index] = "changed"
            self.assertIsNone(pool.take(tuple(changed)))
            cleanup.assert_called_once()

    def test_expiry_revokes(self):
        lease, cleanup = self.lease()
        self.clock.return_value = 1000
        self.assertIsNone(pool.take(lease.key))
        cleanup.assert_called_once()

    def test_repair_bound_revokes(self):
        lease, cleanup = self.lease()
        for _ in range(32):
            self.assertIs(pool.take(lease.key), lease)
        self.assertIsNone(pool.take(lease.key))
        cleanup.assert_called_once()

    def test_shutdown_is_idempotent(self):
        _, cleanup = self.lease()
        pool.close()
        pool.close()
        cleanup.assert_called_once()

    def test_timer_closes_idle_pipe(self):
        _, cleanup = self.lease()
        self.timer.call_args.args[1]()
        cleanup.assert_called_once()

    def test_old_timer_cannot_close_replacement(self):
        _, old_cleanup = self.lease()
        expire = self.timer.call_args.args[1]
        new, cleanup = self.lease()
        expire()
        old_cleanup.assert_called_once()
        cleanup.assert_not_called()
        self.assertIs(pool.take(new.key), new)

    def test_orchestration_reuses_without_elevation(self):
        path = Path("broker.exe")
        key = (str(path.resolve()), "owner", provision.normalized_digest({}), provision.normalized_digest({}))
        lease, _ = self.lease(key)
        with patch.object(provision, "_exchange", return_value={"ok": True}) as exchange, patch.object(provision, "_provision_session") as elevate:
            self.assertEqual(provision._run_provision_session(path, "owner", {}, {}), {"ok": True})
            elevate.assert_not_called()
            self.assertTrue(exchange.call_args.kwargs["repair"])

    def test_failed_repair_closes_and_does_not_silently_reprompt(self):
        path = Path("broker.exe")
        key = (str(path.resolve()), "owner", provision.normalized_digest({}), provision.normalized_digest({}))
        _, cleanup = self.lease(key)
        with patch.object(provision, "_exchange", side_effect=OSError("disconnected")), patch.object(provision, "_provision_session") as elevate:
            with self.assertRaises(OSError):
                provision._run_provision_session(path, "owner", {}, {})
            elevate.assert_not_called()
            cleanup.assert_called_once()

    def test_expired_lease_requires_new_provisioning(self):
        path = Path("broker.exe")
        key = (str(path.resolve()), "owner", provision.normalized_digest({}), provision.normalized_digest({}))
        _, cleanup = self.lease(key)
        self.clock.return_value = 1000
        with patch.object(provision, "_provision_session", return_value={}) as elevate:
            provision._run_provision_session(path, "owner", {}, {})
            elevate.assert_called_once()
            cleanup.assert_called_once()

class LeaseWireTests(unittest.TestCase):
    def test_frames_are_authenticated_and_directional(self):
        for op, direction in (("retain", TO_BROKER), ("retained", TO_OWNER), ("repair", TO_BROKER)):
            sender = ProvisionSession(bytes(32), "owner")
            receiver = ProvisionSession(bytes(32), "owner")
            body = sender.seal({"op": op})
            self.assertEqual(receiver.open(body, direction), {"op": op})
            with self.assertRaises(ProvisionWireError):
                receiver.open(body, direction)
            with self.assertRaises(ProvisionWireError):
                ProvisionSession(bytes(32), "other").open(body, direction)

    def test_repair_cannot_carry_a_new_plan(self):
        with self.assertRaises(ProvisionWireError):
            ProvisionSession(bytes(32), "owner").seal({"op": "repair", "acl_plan": {}})

if __name__ == "__main__":
    unittest.main()
