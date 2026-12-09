// Pure helpers for the PC setup wizard (pc_setup.ts): no Electron, no network.
import * as path from 'node:path';

export const PC_SETUP_WIZARD_VERSION = 2;

/** winget ids verified with `winget show --id <id> --exact` (2026-10-16). */
export const WINGET_PACKAGES = {
    anki: 'Anki.Anki',
    firefox: 'Mozilla.Firefox',
} as const;
export type WingetPackage = keyof typeof WINGET_PACKAGES;

export const SETTINGS_TABS = ['advanced', 'ai', 'anki'] as const;
export type SettingsTab = (typeof SETTINGS_TABS)[number];

export const GSM_CONNECT_XPI = 'GSM-Connect-0.1.1.xpi';
export const YOMITAN_AMO_URL = 'https://addons.mozilla.org/firefox/addon/yomitan/';
export const LUNA_RELEASE = { owner: 'HIllya51', repo: 'LunaTranslator', asset: /^LunaTranslator_x64\.zip$/i };
export const LUNA_EXE = 'LunaTranslator.exe';

export interface SetupCheck {
    id: string;
    title: string;
    status: 'ok' | 'warn' | 'fail' | 'skip';
    detail: string;
    fix: string;
}

export function isWingetPackage(value: unknown): value is WingetPackage {
    return typeof value === 'string' && Object.prototype.hasOwnProperty.call(WINGET_PACKAGES, value);
}

export function isSettingsTab(value: unknown): value is SettingsTab {
    return typeof value === 'string' && (SETTINGS_TABS as readonly string[]).includes(value);
}

export function wingetInstallArgs(pkg: WingetPackage): string[] {
    return [
        'install',
        '--id',
        WINGET_PACKAGES[pkg],
        '--exact',
        '--source',
        'winget',
        '--accept-package-agreements',
        '--accept-source-agreements',
        '--disable-interactivity',
    ];
}

export function firefoxCandidates(env: NodeJS.ProcessEnv): string[] {
    return [
        env.ProgramFiles && path.join(env.ProgramFiles, 'Mozilla Firefox', 'firefox.exe'),
        env['ProgramFiles(x86)'] && path.join(env['ProgramFiles(x86)'], 'Mozilla Firefox', 'firefox.exe'),
        env.LOCALAPPDATA && path.join(env.LOCALAPPDATA, 'Mozilla Firefox', 'firefox.exe'),
    ].filter((value): value is string => Boolean(value));
}

export function findFirst(candidates: string[], exists: (file: string) => boolean): string | null {
    return candidates.find((file) => exists(file)) ?? null;
}

/** Keep only well-formed rows from /api/setup-check. */
export function parseSetupChecks(raw: unknown): SetupCheck[] {
    const checks = (raw as { checks?: unknown } | null)?.checks;
    if (!Array.isArray(checks)) {
        throw new Error('Unexpected reply from /api/setup-check.');
    }
    return checks
        .filter((c): c is Record<string, unknown> => Boolean(c) && typeof c === 'object')
        .filter((c) => typeof c.id === 'string' && ['ok', 'warn', 'fail', 'skip'].includes(String(c.status)))
        .map((c) => ({
            id: String(c.id),
            title: String(c.title ?? ''),
            status: c.status as SetupCheck['status'],
            detail: String(c.detail ?? ''),
            fix: String(c.fix ?? ''),
        }));
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
    return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

/** Deep-merge the standard keys into Luna's config; every other key is left as it is. */
export function mergeLunaConfig(
    existing: Record<string, unknown>,
    standard: Record<string, unknown>,
): Record<string, unknown> {
    const merged: Record<string, unknown> = { ...existing };
    for (const [key, value] of Object.entries(standard)) {
        merged[key] =
            isPlainObject(value) && isPlainObject(existing[key])
                ? mergeLunaConfig(existing[key] as Record<string, unknown>, value)
                : value;
    }
    return merged;
}

/** Luna's exe inside an extracted release: at the top or one folder down. */
export function findLunaExe(
    root: string,
    listDirs: (dir: string) => string[],
    exists: (file: string) => boolean,
): string | null {
    const direct = path.join(root, LUNA_EXE);
    if (exists(direct)) return direct;
    for (const dir of listDirs(root)) {
        const nested = path.join(root, dir, LUNA_EXE);
        if (exists(nested)) return nested;
    }
    return null;
}

export function shouldShowPcSetup(privateBuild: boolean, wizardVersion: number): boolean {
    return privateBuild && wizardVersion < PC_SETUP_WIZARD_VERSION;
}
