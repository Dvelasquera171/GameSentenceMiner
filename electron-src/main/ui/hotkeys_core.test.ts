import { describe, expect, it } from 'vitest';
import { collectHotkeys, formatHotkey } from './hotkeys_core.js';

describe('collectHotkeys', () => {
    it('lists hotkeys from GSM, OCR and the overlay, numpad keys first in key order', () => {
        const rows = collectHotkeys(
            { play_latest_audio: 'num3', pause_text_intake: 'num9', copy_game_screenshot: 'F12', open_utility: '' },
            { manualOcrHotkey: 'num1', areaSelectOcrHotkey: 'num2', menuOcrHotkey: 'Ctrl+Shift+G', twoPassOCR: true },
            { aiHelpHotkey: 'num0', overlaySettingsHotkey: 'numdiv', sessionToggleHotkey: 'num8', fontSize: 42 }
        );
        expect(rows.map((row) => [row.keys, row.source, row.setting])).toEqual([
            ['Num 0', 'overlay', 'aiHelpHotkey'],
            ['Num 1', 'ocr', 'manualOcrHotkey'],
            ['Num 2', 'ocr', 'areaSelectOcrHotkey'],
            ['Num 3', 'gsm', 'play_latest_audio'],
            ['Num 8', 'overlay', 'sessionToggleHotkey'],
            ['Num 9', 'gsm', 'pause_text_intake'],
            ['Num /', 'overlay', 'overlaySettingsHotkey'],
            ['F12', 'gsm', 'copy_game_screenshot'],
            ['Ctrl+Shift+G', 'ocr', 'menuOcrHotkey'],
        ]);
    });

    it('skips missing settings files and unset hotkeys', () => {
        expect(collectHotkeys(null, undefined, { aiHelpHotkey: '  ' })).toEqual([]);
    });
});

describe('formatHotkey', () => {
    it('names numpad keys the way they are printed on the keyboard', () => {
        expect(formatHotkey('num7')).toBe('Num 7');
        expect(formatHotkey('nummult')).toBe('Num *');
        expect(formatHotkey('numsub')).toBe('Num -');
        expect(formatHotkey('Alt+Shift+J')).toBe('Alt+Shift+J');
    });
});
