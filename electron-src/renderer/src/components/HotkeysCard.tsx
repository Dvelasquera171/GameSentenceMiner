import { useCallback, useEffect, useState } from "react";
import { invokeIpc } from "../lib/ipc";
import { useTranslation } from "../i18n";

// Every hotkey in one list; each is still changed in the screen that owns it.
type HotkeySource = "gsm" | "ocr" | "overlay";

interface HotkeyRow {
  source: HotkeySource;
  setting: string;
  labelKey: string;
  keys: string;
}

interface HotkeysCardProps {
  active: boolean;
  onOpenOcrTab?: () => void;
}

const SOURCE_LABEL_KEYS: Record<HotkeySource, string> = {
  gsm: "home.hotkeys.source.gsm",
  ocr: "home.hotkeys.source.ocr",
  overlay: "home.hotkeys.source.overlay",
};

export function HotkeysCard({ active, onOpenOcrTab }: HotkeysCardProps) {
  const t = useTranslation();
  const [rows, setRows] = useState<HotkeyRow[] | null>(null);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const result = await invokeIpc<HotkeyRow[]>("settings.listHotkeys");
      setRows(Array.isArray(result) ? result : []);
    } catch {
      setRows([]);
    }
  }, []);

  // Re-read when the Home tab is shown again, after a hotkey may have changed elsewhere.
  useEffect(() => {
    if (active) void load();
  }, [active, load]);

  const openGsmHotkeys = useCallback(() => {
    void invokeIpc("settings.openGSMSettings", { rootTabKey: "hotkeys" });
  }, []);

  const openOverlaySettings = useCallback(async () => {
    const result = await invokeIpc<{ success?: boolean }>("settings.openOverlaySettings").catch(() => null);
    setNotice(result?.success ? "" : t("home.hotkeys.overlayNotRunning"));
  }, [t]);

  return (
    <section className="card home-hotkeys-card">
      <div className="card-header">{t("home.hotkeys.title")}</div>
      <div className="card-body">
        <p className="home-guide__note">{t("home.hotkeys.intro")}</p>
        {rows === null ? (
          <p>{t("home.hotkeys.loading")}</p>
        ) : rows.length === 0 ? (
          <p>{t("home.hotkeys.none")}</p>
        ) : (
          <table className="home-hotkeys-table">
            <thead>
              <tr>
                <th>{t("home.hotkeys.columnKey")}</th>
                <th>{t("home.hotkeys.columnAction")}</th>
                <th>{t("home.hotkeys.columnWhere")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={`${row.source}:${row.setting}`}>
                  <td>
                    <kbd>{row.keys}</kbd>
                  </td>
                  <td>{t(row.labelKey)}</td>
                  <td>{t(SOURCE_LABEL_KEYS[row.source])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="home-hotkeys-actions">
          <button type="button" className="home-quick-btn" onClick={openGsmHotkeys}>
            {t("home.hotkeys.changeGsm")}
          </button>
          <button type="button" className="home-quick-btn" onClick={() => onOpenOcrTab?.()}>
            {t("home.hotkeys.changeOcr")}
          </button>
          <button type="button" className="home-quick-btn" onClick={() => void openOverlaySettings()}>
            {t("home.hotkeys.changeOverlay")}
          </button>
        </div>
        {notice && <p className="home-guide__note">{notice}</p>}
        <p className="home-guide__note">{t("home.hotkeys.numlockNote")}</p>
      </div>
    </section>
  );
}

export default HotkeysCard;
