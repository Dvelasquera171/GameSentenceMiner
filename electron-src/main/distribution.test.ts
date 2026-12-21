import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import {
    fetchPrivateRelease,
    isNewerVersion,
    nextPrivateVersion,
    parsePrivateRelease,
    privateReleaseBaseUrl,
    readPrivateRelease,
    resolveReleaseSource,
    stageInstaller,
    type FetchLike,
} from './distribution';

const sha512 = (data: string) => crypto.createHash('sha512').update(data).digest('hex');

describe('private distribution', () => {
    let folder: string;

    beforeEach(() => {
        folder = fs.mkdtempSync(path.join(os.tmpdir(), 'gsm-releases-'));
    });

    afterEach(() => {
        fs.rmSync(folder, { recursive: true, force: true });
    });

    function publish(version: string, contents = 'installer bytes') {
        const installer = `GameSentenceMiner-Setup-${version}.exe`;
        fs.writeFileSync(path.join(folder, installer), contents);
        const manifest = { version, installer, sha512: sha512(contents), size: Buffer.byteLength(contents) };
        fs.writeFileSync(path.join(folder, 'latest.json'), JSON.stringify(manifest));
        return manifest;
    }

    it("uses the fork's GitHub release unless a folder is configured", () => {
        const github = { kind: 'github', baseUrl: 'https://github.com/Dvelasquera171/GameSentenceMiner/releases/download/private-latest' };
        expect(privateReleaseBaseUrl()).toBe(github.baseUrl);
        expect(resolveReleaseSource('')).toEqual(github);
        expect(resolveReleaseSource(null)).toEqual(github);
        expect(resolveReleaseSource('  D:\\Releases ')).toEqual({ kind: 'folder', folder: 'D:\\Releases' });
    });

    it('reads latest.json and compares versions', () => {
        expect(readPrivateRelease(folder)).toBeNull();
        publish('2026.1008.2');
        const release = readPrivateRelease(folder)!;
        expect(release.version).toBe('2026.1008.2');
        expect(isNewerVersion(release.version, '2026.1008.1')).toBe(true);
        expect(isNewerVersion(release.version, '2026.1008.2')).toBe(false);
        expect(isNewerVersion(release.version, '2026.1009.1')).toBe(false);
    });

    it('rejects manifests that point outside the folder or are malformed', () => {
        const good = { version: '2026.1008.1', installer: 'a.exe', sha512: 'a'.repeat(128), size: 3 };
        expect(() => parsePrivateRelease({ ...good, installer: '..\\evil.exe' })).toThrow();
        expect(() => parsePrivateRelease({ ...good, installer: 'a.bat' })).toThrow();
        expect(() => parsePrivateRelease({ ...good, version: 'latest' })).toThrow();
        expect(() => parsePrivateRelease({ ...good, sha512: 'short' })).toThrow();
        expect(parsePrivateRelease(good).installer).toBe('a.exe');
    });

    it('stages the installer only when it matches latest.json', async () => {
        const manifest = publish('2026.1008.1');
        const source = { kind: 'folder', folder } as const;
        const target = path.join(folder, 'staged');
        const staged = await stageInstaller(source, parsePrivateRelease(manifest), target);
        expect(fs.readFileSync(staged, 'utf8')).toBe('installer bytes');

        fs.writeFileSync(path.join(folder, manifest.installer), 'half-synced');
        await expect(stageInstaller(source, parsePrivateRelease(manifest), target)).rejects.toThrow(/does not match/);
        expect(fs.existsSync(path.join(target, manifest.installer))).toBe(false);

        fs.rmSync(path.join(folder, manifest.installer));
        await expect(stageInstaller(source, parsePrivateRelease(manifest), target)).rejects.toThrow(/not in the releases folder/);
    });

    describe('from the GitHub release', () => {
        const source = { kind: 'github', baseUrl: 'https://example.test/download/private-latest' } as const;

        function server(files: Record<string, string>): { fetch: FetchLike; asked: string[] } {
            const asked: string[] = [];
            const fetchImpl: FetchLike = async (url) => {
                asked.push(url);
                const name = decodeURIComponent(url.slice(source.baseUrl.length + 1));
                return name in files ? new Response(files[name]) : new Response('Not Found', { status: 404 });
            };
            return { fetch: fetchImpl, asked };
        }

        it('reads latest.json, and no release yet is no update', async () => {
            const contents = 'installer bytes';
            const manifest = { version: '2026.1221.1', installer: 'GameSentenceMiner-Setup-2026.1221.1.exe', sha512: sha512(contents), size: contents.length };
            const github = server({ 'latest.json': JSON.stringify(manifest) });
            expect((await fetchPrivateRelease(source, github.fetch))?.version).toBe('2026.1221.1');
            expect(github.asked).toEqual([`${source.baseUrl}/latest.json`]);
            expect(await fetchPrivateRelease(source, server({}).fetch)).toBeNull();
        });

        it('refuses an unreadable release instead of reporting no update', async () => {
            const down: FetchLike = async () => new Response('busy', { status: 503 });
            await expect(fetchPrivateRelease(source, down)).rejects.toThrow(/HTTP 503/);
        });

        it('downloads the installer and keeps it only when it matches latest.json', async () => {
            const contents = 'installer bytes';
            const release = parsePrivateRelease({ version: '2026.1221.1', installer: 'GameSentenceMiner-Setup-2026.1221.1.exe', sha512: sha512(contents), size: contents.length });
            const target = path.join(folder, 'staged');
            const staged = await stageInstaller(source, release, target, server({ [release.installer]: contents }).fetch);
            expect(fs.readFileSync(staged, 'utf8')).toBe(contents);

            await expect(stageInstaller(source, release, target, server({ [release.installer]: 'installer by' }).fetch)).rejects.toThrow(/does not match/);
            expect(fs.existsSync(path.join(target, release.installer))).toBe(false);
            await expect(stageInstaller(source, release, target, server({}).fetch)).rejects.toThrow(/HTTP 404/);
        });
    });

    it('numbers private builds by date, counting up within a day', () => {
        const oct8 = new Date(2026, 9, 8, 12);
        expect(nextPrivateVersion(oct8, null)).toBe('2026.1008.1');
        expect(nextPrivateVersion(oct8, '2026.1008.1')).toBe('2026.1008.2');
        expect(nextPrivateVersion(oct8, '2026.1007.4')).toBe('2026.1008.1');
        // Across a year end the major part carries the order.
        expect(nextPrivateVersion(new Date(2027, 0, 2), '2026.1231.3')).toBe('2027.102.1');
        expect(isNewerVersion('2027.102.1', '2026.1231.3')).toBe(true);
        // Private builds sort above the upstream release they started from.
        expect(isNewerVersion('2026.1008.1', '2026.9.5')).toBe(true);
    });
});
