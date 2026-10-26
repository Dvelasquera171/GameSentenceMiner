from GameSentenceMiner.util.cloud_sync import service
from GameSentenceMiner.util.cloud_sync.crypto import new_sync_key
from GameSentenceMiner.util.config.configuration import Config


def configure(monkeypatch):
    config = Config.new()
    monkeypatch.setattr(service, "get_config", config.get_config)
    monkeypatch.setattr(service, "get_master_config", lambda: config)
    monkeypatch.setattr(service, "is_gsm_cloud_preview_enabled", lambda: False)
    return config


def test_cloud_sign_in_alone_does_not_enable_sync(monkeypatch):
    config = configure(monkeypatch)
    config.get_config().ai.gsm_cloud_api_url = "https://relay.example.test"
    config.get_config().ai.gsm_cloud_access_token = "secret"
    sync = service.CloudSyncService()
    assert sync._load_runtime_config()["enabled"] is False
    assert sync.sync_once(manual=True)["status"] == "skipped"


def test_relay_works_without_preview_and_keeps_pairing_material_out_of_status(monkeypatch):
    config = configure(monkeypatch)
    advanced = config.get_config().advanced
    advanced.cloud_sync_enabled = True
    advanced.cloud_sync_key = new_sync_key()
    advanced.cloud_sync_api_url = "https://relay.example.test"
    advanced.cloud_sync_api_token = "secret-bearer-token"
    sync = service.CloudSyncService()
    status = sync.get_status()
    assert status["configured"] is True
    assert status["enabled"] is True
    assert advanced.cloud_sync_key not in str(status)
    assert advanced.cloud_sync_api_token not in str(status)
    assert sync._load_runtime_config()["device_id"] != service.CloudSyncService()._load_runtime_config()["device_id"]


def test_missing_pairing_key_never_falls_back_to_plaintext(monkeypatch):
    config = configure(monkeypatch)
    advanced = config.get_config().advanced
    advanced.cloud_sync_enabled = True
    advanced.cloud_sync_api_url = "https://relay.example.test"
    advanced.cloud_sync_api_token = "token"
    monkeypatch.setattr(
        service.requests, "post", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("plaintext upload"))
    )
    assert service.CloudSyncService().sync_once(manual=True)["status"] == "skipped"


def test_relay_client_carries_hotkeys_overlay_and_capture_settings(monkeypatch, tmp_path):
    import json

    from GameSentenceMiner.util.cloud_sync import external_settings

    config = configure(monkeypatch)
    monkeypatch.setattr(config, "save", lambda: None)
    electron, overlay = tmp_path / "electron.json", tmp_path / "overlay.json"
    electron.write_text(json.dumps({"OCR": {"manualOcrHotkey": "num1"}, "ankiPath": "C:/anki.exe"}), "utf-8")
    overlay.write_text(json.dumps({"fontSize": 44, "gamepadJpdbApiKey": "secret"}), "utf-8")
    monkeypatch.setattr(external_settings, "_electron_path", lambda: str(electron))
    monkeypatch.setattr(external_settings, "overlay_settings_path", lambda: str(overlay))
    pushed = []
    monkeypatch.setattr(service.CloudSyncService, "_push_overlay_config", staticmethod(pushed.append))
    advanced = config.get_config().advanced
    advanced.cloud_sync_enabled = True
    advanced.cloud_sync_key = new_sync_key()
    advanced.cloud_sync_api_url = "https://relay.example.test"
    advanced.cloud_sync_api_token = "token"
    advanced.cloud_sync_settings_groups = ["hotkeys", "overlay", "capture"]
    sync = service.CloudSyncService()
    client = sync._relay_client(sync._load_runtime_config())

    current = client.settings_provider()
    assert current["electron.OCR.manualOcrHotkey"] == "num1"
    assert current["overlay_app.fontSize"] == 44
    assert "secret" not in json.dumps(current) and "anki.exe" not in json.dumps(current)

    client.settings_apply({"hotkeys.play_latest_audio": "num3", "overlay.periodic": True, "overlay_app.fontSize": 50})
    assert config.get_config().hotkeys.play_latest_audio == "num3"
    assert config.get_config().overlay.periodic is True
    assert json.loads(overlay.read_text("utf-8")) == {"fontSize": 50, "gamepadJpdbApiKey": "secret"}
    assert len(pushed) == 1
