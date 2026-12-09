import { ipcMain } from 'electron';
import * as fs from 'fs';
import { getConfiguredGsmHotkeys } from '../gsm_config.js';
import { getOCRConfig } from '../store.js';
import { collectHotkeys } from './hotkeys_core.js';
import { getOverlaySettingsPath } from './overlay.js';

function readOverlaySettings(): Record<string, unknown> | null {
    try {
        return JSON.parse(fs.readFileSync(getOverlaySettingsPath(), 'utf8'));
    } catch {
        return null; // The overlay has not run yet on this PC.
    }
}

export function registerHotkeysIPC(): void {
    ipcMain.handle('settings.listHotkeys', async () =>
        collectHotkeys(
            getConfiguredGsmHotkeys(),
            getOCRConfig() as unknown as Record<string, unknown>,
            readOverlaySettings()
        )
    );
}
