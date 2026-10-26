import * as path from 'node:path';
import { describe, expect, it } from 'vitest';

import {
    PC_SETUP_WIZARD_VERSION,
    findLunaExe,
    firefoxCandidates,
    isSettingsTab,
    isWingetPackage,
    mergeLunaConfig,
    parseSetupChecks,
    shouldShowPcSetup,
    wingetInstallArgs,
} from './pc_setup_core';

describe('pc_setup_core', () => {
    it('only installs the verified winget packages', () => {
        expect(isWingetPackage('anki')).toBe(true);
        expect(isWingetPackage('firefox')).toBe(true);
        expect(isWingetPackage('Anki.Anki')).toBe(false);
        expect(isWingetPackage('toString')).toBe(false);
        const args = wingetInstallArgs('anki');
        expect(args.slice(0, 4)).toEqual(['install', '--id', 'Anki.Anki', '--exact']);
        expect(wingetInstallArgs('firefox')).toContain('Mozilla.Firefox');
    });

    it('opens only the allowed settings tabs', () => {
        expect(isSettingsTab('advanced')).toBe(true);
        expect(isSettingsTab('ai')).toBe(true);
        expect(isSettingsTab('profiles')).toBe(false);
    });

    it('lists Firefox install locations from the environment', () => {
        const env = { ProgramFiles: 'C:\\PF', LOCALAPPDATA: 'C:\\L' };
        expect(firefoxCandidates(env)).toEqual([
            path.join('C:\\PF', 'Mozilla Firefox', 'firefox.exe'),
            path.join('C:\\L', 'Mozilla Firefox', 'firefox.exe'),
        ]);
    });

    it('keeps only well-formed setup check rows', () => {
        const checks = parseSetupChecks({
            checks: [
                { id: 'a', title: 'A', status: 'ok', detail: 'd', fix: '' },
                { id: 'b', status: 'bogus' },
                null,
                { id: 'c', title: 'C', status: 'fail' },
            ],
        });
        expect(checks.map((c) => c.id)).toEqual(['a', 'c']);
        expect(checks[1]).toEqual({ id: 'c', title: 'C', status: 'fail', detail: '', fix: '' });
        expect(() => parseSetupChecks({ error: 'x' })).toThrow();
    });

    it('merges the standard Luna keys deeply and keeps everything else', () => {
        const existing = {
            fontsize: 20,
            networktcpport: 1234,
            sourcestatus2: { texthook: { use: false }, ocr: { use: true, interval: 3 }, mssr: { path: 'x', use: true } },
        };
        const standard = {
            networktcpport: 2333,
            network_websocket: 1,
            sourcestatus2: { texthook: { use: true }, ocr: { use: false }, mssr: { use: false } },
        };
        expect(mergeLunaConfig(existing, standard)).toEqual({
            fontsize: 20,
            networktcpport: 2333,
            network_websocket: 1,
            sourcestatus2: { texthook: { use: true }, ocr: { use: false, interval: 3 }, mssr: { path: 'x', use: false } },
        });
        expect(existing.networktcpport).toBe(1234);
    });

    it('finds LunaTranslator.exe at the top of the extracted folder or one level down', () => {
        const root = path.join('C:', 'GSM', 'LunaTranslator');
        const nested = path.join(root, 'LunaTranslator_x64', 'LunaTranslator.exe');
        expect(findLunaExe(root, () => ['LunaTranslator_x64'], (f) => f === nested)).toBe(nested);
        const direct = path.join(root, 'LunaTranslator.exe');
        expect(findLunaExe(root, () => [], (f) => f === direct)).toBe(direct);
        expect(findLunaExe(root, () => ['x'], () => false)).toBeNull();
    });

    it('shows the wizard once, on private builds only', () => {
        expect(shouldShowPcSetup(true, 0)).toBe(true);
        expect(shouldShowPcSetup(true, 1)).toBe(true);
        expect(shouldShowPcSetup(true, PC_SETUP_WIZARD_VERSION)).toBe(false);
        expect(shouldShowPcSetup(false, 0)).toBe(false);
    });
});
