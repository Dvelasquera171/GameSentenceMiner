// Private distribution: builds of this fork made with `npm run release:private`. They must never
// take upstream's installers (GitHub) or backends (PyPI), which would replace this fork's code.
// New versions arrive as an installer plus latest.json on this fork's `private-latest` GitHub
// release, or in a folder when one is set in the store (privateUpdatesFolder).
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import semver from 'semver';

export const RELEASES_MANIFEST = 'latest.json';
export const PRIVATE_RELEASE_REPO = 'Dvelasquera171/GameSentenceMiner';
export const PRIVATE_RELEASE_TAG = 'private-latest';

export interface PrivateRelease {
    version: string;
    installer: string;
    sha512: string;
    size: number;
    releasedAt?: string;
    commit?: string;
}

/** Where private releases come from: a folder (when configured) or the fork's GitHub release. */
export type ReleaseSource = { kind: 'folder'; folder: string } | { kind: 'github'; baseUrl: string };

export type FetchLike = (url: string, init?: { signal?: AbortSignal }) => Promise<Response>;

export function privateReleaseBaseUrl(repo: string = PRIVATE_RELEASE_REPO, tag: string = PRIVATE_RELEASE_TAG): string {
    return `https://github.com/${repo}/releases/download/${tag}`;
}

export function resolveReleaseSource(configuredFolder: string | null | undefined): ReleaseSource {
    const folder = String(configuredFolder ?? '').trim();
    return folder ? { kind: 'folder', folder } : { kind: 'github', baseUrl: privateReleaseBaseUrl() };
}

export function describeReleaseSource(source: ReleaseSource): string {
    return source.kind === 'folder' ? source.folder : source.baseUrl;
}

export function parsePrivateRelease(raw: unknown): PrivateRelease {
    const data = raw as Partial<PrivateRelease> | null;
    if (
        !data ||
        typeof data.version !== 'string' ||
        !semver.valid(data.version) ||
        typeof data.installer !== 'string' ||
        // a bare file name on every OS: it is joined to a folder or a release URL
        /[\\/]/.test(data.installer) ||
        path.basename(data.installer) !== data.installer ||
        !data.installer.toLowerCase().endsWith('.exe') ||
        typeof data.sha512 !== 'string' ||
        !/^[a-f0-9]{128}$/i.test(data.sha512) ||
        !Number.isInteger(data.size) ||
        (data.size as number) <= 0
    ) {
        throw new Error('The releases folder has an invalid latest.json.');
    }
    return {
        version: data.version,
        installer: data.installer,
        sha512: data.sha512.toLowerCase(),
        size: data.size as number,
        releasedAt: typeof data.releasedAt === 'string' ? data.releasedAt : undefined,
        commit: typeof data.commit === 'string' ? data.commit : undefined,
    };
}

export function readPrivateRelease(folder: string): PrivateRelease | null {
    const manifest = path.join(folder, RELEASES_MANIFEST);
    if (!fs.existsSync(manifest)) {
        return null;
    }
    return parsePrivateRelease(JSON.parse(fs.readFileSync(manifest, 'utf8')));
}

/** latest.json from the source; null when it has none yet (an empty folder, or no release). */
export async function fetchPrivateRelease(source: ReleaseSource, fetchImpl: FetchLike = fetch): Promise<PrivateRelease | null> {
    if (source.kind === 'folder') {
        return readPrivateRelease(source.folder);
    }
    const response = await fetchImpl(`${source.baseUrl}/${RELEASES_MANIFEST}`, { signal: AbortSignal.timeout(30_000) });
    if (response.status === 404) {
        return null;
    }
    if (!response.ok) {
        throw new Error(`Could not read the private release (HTTP ${response.status}).`);
    }
    return parsePrivateRelease(await response.json());
}

export function isNewerVersion(candidate: string, current: string): boolean {
    return Boolean(semver.valid(candidate) && semver.valid(current) && semver.gt(candidate, current));
}

export async function sha512File(filePath: string): Promise<string> {
    const hash = crypto.createHash('sha512');
    await pipeline(fs.createReadStream(filePath), hash);
    return hash.digest('hex');
}

async function verifyInstaller(target: string, release: PrivateRelease, problem: string): Promise<void> {
    if (fs.statSync(target).size !== release.size || (await sha512File(target)) !== release.sha512) {
        fs.rmSync(target, { force: true });
        throw new Error(`The installer ${release.installer} does not match latest.json (${problem}).`);
    }
}

/**
 * Copy or download the installer into targetDir and check it against latest.json before anything
 * runs it. A synced folder may only hold a placeholder until the file is read.
 */
export async function stageInstaller(
    source: ReleaseSource,
    release: PrivateRelease,
    targetDir: string,
    fetchImpl: FetchLike = fetch
): Promise<string> {
    fs.mkdirSync(targetDir, { recursive: true });
    const target = path.join(targetDir, release.installer);
    if (source.kind === 'folder') {
        const from = path.join(source.folder, release.installer);
        if (!fs.existsSync(from)) {
            throw new Error(`The installer ${release.installer} is not in the releases folder yet. Wait for it to finish syncing.`);
        }
        fs.copyFileSync(from, target);
        await verifyInstaller(target, release, 'still syncing, or damaged');
        return target;
    }
    const response = await fetchImpl(`${source.baseUrl}/${encodeURIComponent(release.installer)}`);
    if (!response.ok || !response.body) {
        throw new Error(`Could not download ${release.installer} (HTTP ${response.status}).`);
    }
    try {
        await pipeline(Readable.fromWeb(response.body as import('node:stream/web').ReadableStream), fs.createWriteStream(target));
    } catch (error) {
        fs.rmSync(target, { force: true });
        throw error;
    }
    await verifyInstaller(target, release, 'the download was cut short or damaged');
    return target;
}

/** Version for a private build: YEAR.MMDD.N, valid for both semver (app) and PEP 440 (backend). */
export function nextPrivateVersion(now: Date, previous: string | null): string {
    const base = `${now.getFullYear()}.${(now.getMonth() + 1) * 100 + now.getDate()}`;
    const match = previous ? /^(\d+\.\d+)\.(\d+)$/.exec(previous) : null;
    const build = match && match[1] === base ? Number(match[2]) + 1 : 1;
    return `${base}.${build}`;
}
