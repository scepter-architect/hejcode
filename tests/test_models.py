"""Settings.loadModels: the models.json loader.

The app refuses to start without a well-formed model server list; these
tests pin the error paths (missing file, bad JSON, wrong shape) and the
load rules (ports in file order, default-port keep/replace).
"""

import json

import pytest

from hejcode.settings import Settings, SettingsError


def write(path, data):
	path.write_text(json.dumps(data), encoding="utf-8")
	return path


def entry(port):
	return {
		"url": f"http://localhost:{port}/v1",
		"api_key": port,
		"model_name_shard": "qwen3.8",
	}


class TestLoadModels:
	def test_missing_file_refuses(self, tmp_path):
		with pytest.raises(SettingsError) as exc:
			Settings.loadModels(tmp_path / "models.json")
		msg = str(exc.value)
		assert "models.example.json" in msg
		assert "refuses to start" in msg

	def test_invalid_json_refuses(self, tmp_path):
		p = tmp_path / "models.json"
		p.write_text("{nope", encoding="utf-8")
		with pytest.raises(SettingsError) as exc:
			Settings.loadModels(p)
		assert "not valid JSON" in str(exc.value)

	def test_wrong_shapes_refuse(self, tmp_path):
		p = tmp_path / "models.json"
        # a list instead of an object
		with pytest.raises(SettingsError):
			Settings.loadModels(write(p, []))
        # empty object
		with pytest.raises(SettingsError):
			Settings.loadModels(write(p, {}))
        # a port with a non-object entry
		with pytest.raises(SettingsError):
			Settings.loadModels(write(p, {"1234": "http://x"}))
        # an entry missing a required key
		with pytest.raises(SettingsError):
			Settings.loadModels(
				write(p, {"1234": {"url": "u", "model_name_shard": "s"}})
			)
        # blank required values
		with pytest.raises(SettingsError):
			Settings.loadModels(
				write(p, {"1234": dict(entry("1234"), model_name_shard=" ")})
			)
        # api_key must be a string (empty allowed)
		with pytest.raises(SettingsError):
			Settings.loadModels(write(p, {"1234": dict(entry("1234"), api_key=7)}))
        # attribution fields must be non-empty strings when present
		with pytest.raises(SettingsError):
			Settings.loadModels(
				write(p, {"1234": dict(entry("1234"), x_title=3)})
			)
		with pytest.raises(SettingsError):
			Settings.loadModels(
				write(p, {"1234": dict(entry("1234"), http_referer=" ")})
			)
        # empty api_key is fine (placeholder / keyless servers)
		Settings.loadModels(write(p, {"1234": dict(entry("1234"), api_key="")}))

	def test_valid_file_loads_in_order(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{
				"7000": dict(entry("7000"), x_title="hejcode"),
				"5000": entry("5000"),
			},
		)
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.loadModels(p)
			assert list(Settings.MODELS) == ["7000", "5000"]
			assert Settings.MODELS["5000"] == entry("5000")
			assert Settings.MODELS["7000"]["x_title"] == "hejcode"
            # startup default = first port in file order
			assert Settings.DEFAULT_MODEL_PORT == "7000"
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port

	def test_default_port_kept_when_still_present(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{"9999": entry("9999"), "1234": entry("1234")},
		)
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.DEFAULT_MODEL_PORT = "1234"
			Settings.loadModels(p)
            # kept: the file still has it (first-in-file would be 9999)
			assert Settings.DEFAULT_MODEL_PORT == "1234"
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port

	def test_default_port_replaced_when_absent_or_unset(self, tmp_path):
		p = write(tmp_path / "models.json", {"9999": entry("9999")})
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			for preset in ("1234", None):
				Settings.DEFAULT_MODEL_PORT = preset
				Settings.loadModels(p)
                # not in the file (or unset): fall back to the first port
				assert Settings.DEFAULT_MODEL_PORT == "9999"
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port

	def test_example_file_is_valid(self):
        # the shipped example must itself load cleanly (api_key may be
        # an empty placeholder)
		example = Settings.PROJECT_ROOT / "install" / "models.example.json"
		assert example.exists()
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.loadModels(example)
			assert Settings.MODELS
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port


class TestNicknames:
	"""The optional per-entry nickname: one word of letters, digits or
	underscores, unique across the file (and never shadowing another
	entry's key -- the exact key always wins resolution)."""

	def test_valid_nickname_loads_trimmed(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{"1234": dict(entry("1234"), nickname="  skynet  ")},
		)
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.loadModels(p)
			assert Settings.MODELS["1234"]["nickname"] == "skynet"
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port

	def test_bad_nicknames_refuse(self, tmp_path):
		p = tmp_path / "models.json"
        # not a string / blank / spaces inside / symbols
		for nick in (7, "", "sky net", "sky-net", "skynet!"):
			with pytest.raises(SettingsError):
				Settings.loadModels(
					write(p, {"1234": dict(entry("1234"), nickname=nick)})
				)

	def test_duplicate_nickname_refuses(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{
				"1234": dict(entry("1234"), nickname="skynet"),
				"1236": dict(entry("1236"), nickname="Skynet"),
			},
		)
		with pytest.raises(SettingsError) as exc:
			Settings.loadModels(p)
		assert "already taken" in str(exc.value)

	def test_nickname_shadowing_another_key_refuses(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{
				"1234": entry("1234"),
				"1236": dict(entry("1236"), nickname="1234"),
			},
		)
		with pytest.raises(SettingsError):
			Settings.loadModels(p)

	def test_nickname_equal_to_own_key_is_allowed(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{"1234": dict(entry("1234"), nickname="1234")},
		)
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.loadModels(p)
			assert Settings.MODELS["1234"]["nickname"] == "1234"
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port


class TestTemperature:
	"""The optional per-entry temperature: a number within
	Settings.TEMPERATURE_RANGE replacing the global default for that
	server alone; null/absent means the default."""

	def test_valid_temperature_loads(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{
				"1234": dict(entry("1234"), temperature=0.3),
				"1236": dict(entry("1236"), temperature=1),
			},
		)
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.loadModels(p)
			assert Settings.MODELS["1234"]["temperature"] == 0.3
			assert Settings.MODELS["1236"]["temperature"] == 1
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port

	def test_null_temperature_means_default(self, tmp_path):
		p = write(
			tmp_path / "models.json",
			{"1234": dict(entry("1234"), temperature=None)},
		)
		old, old_port = Settings.MODELS, Settings.DEFAULT_MODEL_PORT
		try:
			Settings.loadModels(p)
			assert "temperature" not in Settings.MODELS["1234"]
		finally:
			Settings.MODELS, Settings.DEFAULT_MODEL_PORT = old, old_port

	def test_bad_temperatures_refuse(self, tmp_path):
		p = tmp_path / "models.json"
		# not a number / bool / out of range (range is 0..2 inclusive)
		for temp in ("0.5", True, -0.1, 2.1):
			with pytest.raises(SettingsError) as exc:
				Settings.loadModels(
					write(p, {"1234": dict(entry("1234"), temperature=temp)})
				)
			assert "temperature" in str(exc.value)
