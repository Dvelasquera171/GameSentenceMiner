// Settings pushed by GSM's encrypted device sync (gsm-synced-overlay-settings).
// Each key goes through the normal setting-changed path, which normalizes,
// re-registers hotkeys and saves. Per-PC keys are refused here as well.

const PER_PC_SETTING_KEYS = new Set([
  "weburl1",
  "weburl2",
  "texthookerUrl",
  "gamepadServerPort",
  "gamepadDeviceBlacklist",
  "gamepadXinputEnabled",
  "gamepadDinputEnabled",
  "gamepadJitenApiKey",
  "gamepadJpdbApiKey",
  "gamepadYomitanApiUrl",
  "dictionaryReaderSelection",
  "enableJitenReader",
  "numpadHotkeysApplied",
  "openSettingsOnStartupDefaultOff",
  "mainBoxStartupWarningAcknowledged",
  "pushToShowEnforcedDialogDismissed",
  "dismissedFullscreenRecommendations",
  "dismissedExclusiveFullscreenRecommendations",
  "offsetX",
  "offsetY",
  "pinned",
  "overlaySettingsProfilesEnabled",
  "overlayProfileSettings",
  "overlayActiveProfileName",
]);

function syncedSettingEntries(settings, defaults, gsmOwnedKeys = []) {
  if (!settings || typeof settings !== "object" || Array.isArray(settings)) return [];
  const gsmOwned = new Set(gsmOwnedKeys);
  return Object.entries(settings).filter(
    ([key]) =>
      Object.prototype.hasOwnProperty.call(defaults, key) && !PER_PC_SETTING_KEYS.has(key) && !gsmOwned.has(key)
  );
}

function applySyncedOverlaySettings(settings, defaults, applySetting, gsmOwnedKeys = []) {
  const applied = [];
  for (const [key, value] of syncedSettingEntries(settings, defaults, gsmOwnedKeys)) {
    try {
      applySetting(key, value);
      applied.push(key);
    } catch (error) {
      console.error(`[SyncedSettings] Could not apply ${key}:`, error);
    }
  }
  return applied;
}

module.exports = { PER_PC_SETTING_KEYS, applySyncedOverlaySettings, syncedSettingEntries };
