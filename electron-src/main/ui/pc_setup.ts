// PC setup wizard: installs or opens what GSM cannot bundle (Anki, Firefox add-ons, LunaTranslator)
// and reads its checks from the backend's /api/setup-check, the same rows as the /setup-check page.
// Nothing here writes to Anki, and no secret (sync token, pairing key, API key) passes through it.
import axios from 'axios';
import { clipboard, ipcMain, shell, type IpcMainInvokeEvent } from 'electron';
import extract from 'extract-zip';
import { execFile, spawn } from 'node:child_process';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { getConfiguredSinglePort } from '../gsm_config.js';
import { getLunaTranslatorPath, getSetupWizardVersion, setLunaTranslatorPath, setSetupWizardVersion } from '../store.js';
import { BASE_DIR, getAssetsDir, getResourcesDir, isPrivateDistribution } from '../util.js';
import {
    GSM_CONNECT_XPI,
    LUNA_EXE,
    LUNA_RELEASE,
    PC_SETUP_WIZARD_VERSION,
    YOMITAN_AMO_URL,
    findFirst,
    findLunaExe,
    firefoxCandidates,
    isSettingsTab,
    isWingetPackage,
    mergeLunaConfig,
    parseSetupChecks,
    shouldShowPcSetup,
    wingetInstallArgs,
} from './pc_setup_core.js';

const PROGRESS_CHANNEL = 'pcSetup.progress';
const WINGET_TIMEOUT_MS = 20 * 60_000;

type Result<T = Record<string, unknown>> = ({ success: true } & T) | { success: false; error: string };

function message(error: unknown): string {
    return error instanceof Error && error.message ? error.message : String(error || 'Unknown error');
}

function progress(event: IpcMainInvokeEvent, text: string, fraction: number | null = null): void {
    if (!event.sender.isDestroyed()) event.sender.send(PROGRESS_CHANNEL, { message: text, progress: fraction });
}

export async function fetchSetupChecks() {
    const response = await axios.get(`http://127.0.0.1:${getConfiguredSinglePort()}/api/setup-check`, {
        timeout: 20_000,
    });
    return parseSetupChecks(response.data);
}

function findFirefox(): string | null {
    return findFirst(firefoxCandidates(process.env), (file) => fs.existsSync(file));
}

function openInFirefox(target: string): Result {
    const firefox = findFirefox();
    if (!firefox) return { success: false, error: 'firefox-missing' };
    spawn(firefox, [target], { detached: true, stdio: 'ignore' }).unref();
    return { success: true };
}

function wingetAvailable(): Promise<boolean> {
    return new Promise((resolve) => {
        execFile('winget', ['--version'], { windowsHide: true, timeout: 15_000 }, (error) => resolve(!error));
    });
}

async function wingetInstall(event: IpcMainInvokeEvent, pkg: unknown): Promise<Result> {
    if (!isWingetPackage(pkg)) return { success: false, error: 'unsupported-package' };
    if (process.platform !== 'win32' || !(await wingetAvailable())) return { success: false, error: 'winget-missing' };
    progress(event, `winget install ${pkg}`);
    return new Promise((resolve) => {
        execFile(
            'winget',
            wingetInstallArgs(pkg),
            { windowsHide: true, timeout: WINGET_TIMEOUT_MS, maxBuffer: 4 * 1024 * 1024 },
            (error, stdout) => {
                const tail = String(stdout || '').trim().split(/\r?\n/).slice(-3).join(' ');
                // winget exits non-zero when the package is already installed; the re-check decides.
                resolve(error ? { success: false, error: tail || message(error) } : { success: true, output: tail });
            },
        );
    });
}

function lunaStandardConfigPath(): string {
    return path.join(getResourcesDir(), 'GameSentenceMiner', 'assets', 'luna_standard_config.json');
}

function isProcessRunning(imageName: string): Promise<boolean> {
    return new Promise((resolve) => {
        execFile(
            'tasklist',
            ['/FI', `IMAGENAME eq ${imageName}`, '/FO', 'CSV', '/NH'],
            { windowsHide: true },
            (error, stdout) => resolve(!error && String(stdout).toLowerCase().includes(imageName.toLowerCase())),
        );
    });
}

export async function applyLunaStandardConfig(lunaExe = getLunaTranslatorPath()): Promise<Result<{ configPath: string; backup?: string }>> {
    if (!lunaExe || !fs.existsSync(lunaExe)) return { success: false, error: 'luna-missing' };
    if (await isProcessRunning(LUNA_EXE)) return { success: false, error: 'luna-running' };
    try {
        const standard = JSON.parse(fs.readFileSync(lunaStandardConfigPath(), 'utf8')) as Record<string, unknown>;
        const configDir = path.join(path.dirname(lunaExe), 'userconfig');
        const configPath = path.join(configDir, 'config.json');
        let existing: Record<string, unknown> = {};
        let backup: string | undefined;
        if (fs.existsSync(configPath)) {
            existing = JSON.parse(fs.readFileSync(configPath, 'utf8')) as Record<string, unknown>;
            backup = `${configPath}.gsm-backup-${Date.now()}`;
            fs.copyFileSync(configPath, backup);
        }
        fs.mkdirSync(configDir, { recursive: true });
        fs.writeFileSync(configPath, JSON.stringify(mergeLunaConfig(existing, standard), null, 4), 'utf8');
        return { success: true, configPath, backup };
    } catch (error) {
        return { success: false, error: message(error) };
    }
}

async function installLuna(event: IpcMainInvokeEvent): Promise<Result<{ path: string }>> {
    // settings.ts pulls in main.ts; load it only when the download is requested.
    const { downloadZipFile, fetchLatestGitHubRelease, pickReleaseAsset } = await import('./settings.js');
    const destination = path.join(BASE_DIR, 'LunaTranslator');
    const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'gsm-luna-'));
    try {
        progress(event, 'Checking the latest LunaTranslator release…');
        const release = await fetchLatestGitHubRelease(LUNA_RELEASE.owner, LUNA_RELEASE.repo);
        const asset = pickReleaseAsset(release, LUNA_RELEASE.asset);
        if (!asset) return { success: false, error: 'luna-asset-missing' };
        const zip = path.join(temp, asset.name);
        await downloadZipFile(asset.downloadUrl, zip, ({ downloadedBytes, totalBytes }) =>
            progress(event, `Downloading ${asset.name}…`, totalBytes ? downloadedBytes / totalBytes : null),
        );
        progress(event, `Extracting to ${destination}…`);
        fs.mkdirSync(destination, { recursive: true });
        await extract(zip, { dir: destination });
        const exe = findLunaExe(
            destination,
            (dir) => fs.readdirSync(dir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name),
            (file) => fs.existsSync(file),
        );
        if (!exe) return { success: false, error: `No ${LUNA_EXE} in ${destination}` };
        setLunaTranslatorPath(exe);
        return { success: true, path: exe };
    } catch (error) {
        return { success: false, error: message(error) };
    } finally {
        fs.rmSync(temp, { recursive: true, force: true });
    }
}

function yomitanSyncDir(): string {
    return path.join(BASE_DIR, 'yomitan_sync');
}

export function registerPcSetupIPC(): void {
    ipcMain.handle('pcSetup.shouldShow', () =>
        shouldShowPcSetup(isPrivateDistribution(), getSetupWizardVersion()),
    );
    ipcMain.handle('pcSetup.markComplete', () => {
        setSetupWizardVersion(PC_SETUP_WIZARD_VERSION);
        return { success: true };
    });
    ipcMain.handle('pcSetup.getChecks', async (): Promise<Result<{ checks: unknown[] }>> => {
        try {
            return { success: true, checks: await fetchSetupChecks() };
        } catch (error) {
            return { success: false, error: message(error) };
        }
    });
    ipcMain.handle('pcSetup.wingetInstall', (event, pkg: unknown) => wingetInstall(event, pkg));
    ipcMain.handle('pcSetup.copyText', (_event, text: unknown) => {
        // Only the fixed, non-secret values the wizard shows (add-on code, relay URL).
        if (typeof text !== 'string' || text.length > 200) return { success: false, error: 'invalid' };
        clipboard.writeText(text);
        return { success: true };
    });
    ipcMain.handle('pcSetup.openAnki', async () => {
        const local = process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, 'Programs', 'Anki', 'anki.exe') : '';
        const programFiles = process.env.ProgramFiles ? path.join(process.env.ProgramFiles, 'Anki', 'anki.exe') : '';
        const exe = findFirst([local, programFiles].filter(Boolean), (file) => fs.existsSync(file));
        if (!exe) return { success: false, error: 'anki-missing' };
        const error = await shell.openPath(exe);
        return error ? { success: false, error } : { success: true };
    });
    ipcMain.handle('pcSetup.installGsmConnect', () => {
        const xpi = path.join(getAssetsDir(), 'gsm_connect', GSM_CONNECT_XPI);
        if (!fs.existsSync(xpi)) return { success: false, error: `Missing ${xpi}` };
        return openInFirefox(xpi);
    });
    ipcMain.handle('pcSetup.openYomitanPage', () => openInFirefox(YOMITAN_AMO_URL));
    ipcMain.handle('pcSetup.openYomitanSyncFolder', async () => {
        const dir = yomitanSyncDir();
        fs.mkdirSync(dir, { recursive: true });
        const error = await shell.openPath(dir);
        return error ? { success: false, error } : { success: true, path: dir };
    });
    ipcMain.handle('pcSetup.installLuna', (event) => installLuna(event));
    ipcMain.handle('pcSetup.applyLunaConfig', () => applyLunaStandardConfig());
    ipcMain.handle('pcSetup.openSettings', async (_event, tab: unknown) => {
        if (!isSettingsTab(tab)) return { success: false, error: 'invalid-tab' };
        const { sendOpenSettings } = await import('../main.js');
        sendOpenSettings({ root_tab_key: tab });
        return { success: true };
    });
    ipcMain.handle('pcSetup.openSetupCheckPage', async () => {
        await shell.openExternal(`http://localhost:${getConfiguredSinglePort()}/setup-check`);
        return { success: true };
    });
}
