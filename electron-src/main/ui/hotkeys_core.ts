// Every hotkey GSM, its OCR and the overlay use, read from the three places they are stored.

export type HotkeySource = 'gsm' | 'ocr' | 'overlay';

export interface HotkeyRow {
    source: HotkeySource;
    setting: string;
    labelKey: string;
    keys: string;
}

type Settings = Record<string, unknown> | null | undefined;

const GSM_HOTKEYS: Array<[string, string]> = [
    ['play_latest_audio', 'home.hotkeys.action.replayAudio'],
    ['pause_text_intake', 'home.hotkeys.action.pauseText'],
    ['copy_game_screenshot', 'home.hotkeys.action.copyScreenshot'],
    ['open_utility', 'home.hotkeys.action.openUtility'],
    ['manual_overlay_scan', 'home.hotkeys.action.overlayScan'],
    ['mute_target_window', 'home.hotkeys.action.muteGame'],
    ['process_pause', 'home.hotkeys.action.pauseGame'],
];

const OCR_HOTKEYS: Array<[string, string]> = [
    ['manualOcrHotkey', 'home.hotkeys.action.ocrArea'],
    ['areaSelectOcrHotkey', 'home.hotkeys.action.ocrBox'],
    ['wholeWindowOcrHotkey', 'home.hotkeys.action.ocrWindow'],
    ['menuOcrHotkey', 'home.hotkeys.action.ocrMenu'],
    ['addAreaOcrHotkey', 'home.hotkeys.action.ocrAddArea'],
    ['globalPauseHotkey', 'home.hotkeys.action.ocrPause'],
];

const OVERLAY_HOTKEYS: Array<[string, string]> = [
    ['aiHelpHotkey', 'home.hotkeys.action.askAi'],
    ['texthookerHotkey', 'home.hotkeys.action.textFeed'],
    ['toggleWindowHotkey', 'home.hotkeys.action.overlayBox'],
    ['translateHotkey', 'home.hotkeys.action.translate'],
    ['toggleFuriganaHotkey', 'home.hotkeys.action.furigana'],
    ['sessionToggleHotkey', 'home.hotkeys.action.session'],
    ['overlaySettingsHotkey', 'home.hotkeys.action.overlaySettings'],
    ['yomitanSettingsHotkey', 'home.hotkeys.action.yomitanSettings'],
    ['liveStatsToggleHotkey', 'home.hotkeys.action.liveStats'],
    ['showHotkey', 'home.hotkeys.action.overlayShow'],
    ['minimizeHotkey', 'home.hotkeys.action.overlayMinimize'],
    ['gamepadKeyboardHotkey', 'home.hotkeys.action.gamepadKeyboard'],
];

const NUMPAD_NAMES: Record<string, string> = {
    numdiv: 'Num /',
    nummult: 'Num *',
    numsub: 'Num -',
    numadd: 'Num +',
    numdec: 'Num .',
};

/** "num3" → "Num 3", "numdiv" → "Num /"; other keys are shown as stored. */
export function formatHotkey(value: string): string {
    const trimmed = value.trim();
    const lower = trimmed.toLowerCase();
    if (NUMPAD_NAMES[lower]) return NUMPAD_NAMES[lower];
    const digit = /^num(\d)$/.exec(lower);
    return digit ? `Num ${digit[1]}` : trimmed;
}

function rowsFor(source: HotkeySource, table: Array<[string, string]>, settings: Settings): HotkeyRow[] {
    if (!settings) return [];
    return table.flatMap(([setting, labelKey]) => {
        const value = settings[setting];
        return typeof value === 'string' && value.trim() ? [{ source, setting, labelKey, keys: formatHotkey(value) }] : [];
    });
}

// Numpad keys first in key order (the in-game layout), then the rest as they are listed.
function sortKey(row: HotkeyRow): string {
    const numpad = /^Num (.)$/.exec(row.keys);
    return numpad ? `0${'0123456789/*-+.'.indexOf(numpad[1]).toString().padStart(2, '0')}` : '1';
}

export function collectHotkeys(gsmHotkeys: Settings, ocrConfig: Settings, overlaySettings: Settings): HotkeyRow[] {
    const rows = [
        ...rowsFor('gsm', GSM_HOTKEYS, gsmHotkeys),
        ...rowsFor('ocr', OCR_HOTKEYS, ocrConfig),
        ...rowsFor('overlay', OVERLAY_HOTKEYS, overlaySettings),
    ];
    return rows
        .map((row, index) => ({ row, index }))
        .sort((a, b) => sortKey(a.row).localeCompare(sortKey(b.row)) || a.index - b.index)
        .map(({ row }) => row);
}
