"""Regression: importing hejcode.client must leave litellm's telemetry
opt-out switched off.

litellm ships with `telemetry = True` at module level (a legacy flag;
in the library-only path it is mostly inert, but it is the documented
off-switch and upstream may re-wire code through it). hejcode.client
therefore sets litellm.telemetry = False at import time, right next to
suppress_debug_info -- before any completion could run. This test pins
that: it imports the module the way main.py does and asserts the flag
is off, which also guards against a later refactor moving the
litellm import into a function body where the assignment would land
too late.
"""

import litellm

import hejcode.client  # noqa: F401  (importing is the behaviour under test)


class TestTelemetryDisabled:
	def test_client_import_disables_litellm_telemetry(self):
		assert litellm.telemetry is False, (
			"hejcode.client no longer sets litellm.telemetry = False"
		)
