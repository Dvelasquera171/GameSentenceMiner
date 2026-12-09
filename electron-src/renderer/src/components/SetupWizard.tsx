import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "../i18n";

// "Set up this PC": one screen per tool GSM cannot bundle. Each screen offers the install/open
// action, the click-by-click steps, and the live rows from /api/setup-check for that tool.

interface SetupWizardProps {
  onComplete: () => void;
}

type CheckStatus = "ok" | "warn" | "fail" | "skip";

interface SetupCheck {
  id: string;
  title: string;
  status: CheckStatus;
  detail: string;
  fix: string;
}

interface ActionResult {
  success: boolean;
  error?: string;
  backup?: string;
  path?: string;
}

type ActionId =
  | "wingetAnki"
  | "ankiDownload"
  | "openAnki"
  | "copyAddonCode"
  | "openAnkiSettings"
  | "wingetFirefox"
  | "firefoxDownload"
  | "installGsmConnect"
  | "installYomitan"
  | "openYomitanFolder"
  | "installLuna"
  | "chooseLuna"
  | "applyLunaConfig"
  | "copyRelayUrl"
  | "openSyncSettings"
  | "openAiSettings"
  | "openSetupCheck";

interface WizardStep {
  id: string;
  checks: string[];
  actions: ActionId[];
  steps: number;
}

export const ANKICONNECT_CODE = "2055492159";
export const RELAY_URL = "https://gsm-sync-relay.drossel-timer.workers.dev";

// `steps` = how many numbered instructions pcSetup.<id>.step1..N the screen shows.
export const WIZARD_STEPS: WizardStep[] = [
  { id: "welcome", checks: [], actions: [], steps: 0 },
  { id: "anki", checks: ["anki_installed"], actions: ["wingetAnki", "ankiDownload", "openAnki"], steps: 3 },
  {
    id: "ankiconnect",
    checks: ["ankiconnect_addon", "ankiconnect"],
    actions: ["copyAddonCode", "openAnki"],
    steps: 5
  },
  {
    id: "lapis",
    checks: ["lapis_note_type", "mining_deck", "anki_note_type"],
    actions: ["openAnki", "openAnkiSettings"],
    steps: 4
  },
  {
    id: "firefox",
    checks: ["firefox_installed", "firefox_gsm_connect", "firefox_yomitan"],
    actions: ["wingetFirefox", "firefoxDownload", "installGsmConnect", "installYomitan"],
    steps: 4
  },
  {
    id: "yomitan",
    checks: ["yomitan_settings", "yomitan_dictionaries"],
    actions: ["openYomitanFolder"],
    steps: 6
  },
  {
    id: "luna",
    checks: ["luna_installed", "luna_config"],
    actions: ["installLuna", "chooseLuna", "applyLunaConfig"],
    steps: 4
  },
  { id: "sync", checks: ["device_sync"], actions: ["copyRelayUrl", "openSyncSettings"], steps: 5 },
  { id: "ai", checks: ["ai_configured"], actions: ["openAiSettings"], steps: 3 },
  { id: "finish", checks: [], actions: ["openSetupCheck"], steps: 0 }
];

const RECHECK_INTERVAL_MS = 8000;

const ICONS: Record<CheckStatus | "pending", string> = {
  ok: "✅",
  warn: "⚠️",
  fail: "❌",
  skip: "⏭️",
  pending: "⏳"
};

export function stepDone(step: WizardStep, checks: Map<string, SetupCheck>): boolean {
  return step.checks.length > 0 && step.checks.every((id) => checks.get(id)?.status === "ok");
}

export function SetupWizard({ onComplete }: SetupWizardProps) {
  const t = useTranslation();
  const [index, setIndex] = useState(0);
  const [checks, setChecks] = useState<Map<string, SetupCheck>>(new Map());
  const [loading, setLoading] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [busy, setBusy] = useState<ActionId | null>(null);
  const [notice, setNotice] = useState<string>("");
  const [progress, setProgress] = useState<string>("");

  const step = WIZARD_STEPS[index];
  const isFirst = index === 0;
  const isLast = index === WIZARD_STEPS.length - 1;

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const result = await window.ipcRenderer.invoke<{
        success: boolean;
        checks?: SetupCheck[];
        error?: string;
      }>("pcSetup.getChecks");
      if (result?.success && result.checks) {
        setChecks(new Map(result.checks.map((c) => [c.id, c])));
        setBackendError(null);
      } else {
        setBackendError(result?.error || "unknown");
      }
    } catch (error) {
      setBackendError(String(error));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [index, refresh]);

  useEffect(() => {
    if (step.checks.length === 0) return;
    const timer = window.setInterval(() => {
      if (!busy) void refresh();
    }, RECHECK_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [step, busy, refresh]);

  useEffect(() => {
    return window.ipcRenderer.on("pcSetup.progress", (_event, payload) => {
      const data = payload as { message?: string; progress?: number | null };
      const percent = typeof data.progress === "number" ? ` ${Math.round(data.progress * 100)}%` : "";
      setProgress(`${data.message ?? ""}${percent}`);
    });
  }, []);

  useEffect(() => {
    setNotice("");
    setProgress("");
  }, [index]);

  const finish = useCallback(() => {
    void window.ipcRenderer.invoke("pcSetup.markComplete");
    onComplete();
  }, [onComplete]);

  const errorText = useCallback(
    (error?: string) => {
      const known = ["winget-missing", "firefox-missing", "anki-missing", "luna-missing", "luna-running", "luna-asset-missing"];
      return error && known.includes(error) ? t(`pcSetup.errors.${error}`) : t("pcSetup.errors.generic", { error: error ?? "?" });
    },
    [t]
  );

  const run = useCallback(
    async (action: ActionId) => {
      setBusy(action);
      setNotice("");
      setProgress("");
      const invoke = (channel: string, ...args: unknown[]) =>
        window.ipcRenderer.invoke<ActionResult>(channel, ...args);
      try {
        let result: ActionResult = { success: true };
        let done = "";
        switch (action) {
          case "wingetAnki":
            setNotice(t("pcSetup.notice.wingetRunning"));
            result = await invoke("pcSetup.wingetInstall", "anki");
            done = t("pcSetup.notice.wingetDone");
            break;
          case "wingetFirefox":
            setNotice(t("pcSetup.notice.wingetRunning"));
            result = await invoke("pcSetup.wingetInstall", "firefox");
            done = t("pcSetup.notice.wingetDone");
            break;
          case "ankiDownload":
            result = await invoke("open-external", "https://apps.ankiweb.net/");
            break;
          case "firefoxDownload":
            result = await invoke("open-external", "https://www.mozilla.org/firefox/new/");
            break;
          case "openAnki":
            result = await invoke("pcSetup.openAnki");
            break;
          case "copyAddonCode":
            result = await invoke("pcSetup.copyText", ANKICONNECT_CODE);
            done = t("pcSetup.notice.copied", { value: ANKICONNECT_CODE });
            break;
          case "copyRelayUrl":
            result = await invoke("pcSetup.copyText", RELAY_URL);
            done = t("pcSetup.notice.copied", { value: RELAY_URL });
            break;
          case "openAnkiSettings":
            result = await invoke("pcSetup.openSettings", "anki");
            break;
          case "openSyncSettings":
            result = await invoke("pcSetup.openSettings", "advanced");
            done = t("pcSetup.notice.settingsOpened");
            break;
          case "openAiSettings":
            result = await invoke("pcSetup.openSettings", "ai");
            done = t("pcSetup.notice.settingsOpened");
            break;
          case "installGsmConnect":
            result = await invoke("pcSetup.installGsmConnect");
            done = t("pcSetup.notice.firefoxPrompt");
            break;
          case "installYomitan":
            result = await invoke("pcSetup.openYomitanPage");
            done = t("pcSetup.notice.firefoxPrompt");
            break;
          case "openYomitanFolder":
            result = await invoke("pcSetup.openYomitanSyncFolder");
            done = result.path ? t("pcSetup.notice.folderOpened", { path: result.path }) : "";
            break;
          case "installLuna": {
            result = await invoke("pcSetup.installLuna");
            if (result.success) {
              const applied = await invoke("pcSetup.applyLunaConfig");
              result = applied.success ? result : applied;
            }
            done = t("pcSetup.notice.lunaInstalled", { path: result.path ?? "" });
            break;
          }
          case "chooseLuna": {
            const picked = await window.ipcRenderer.invoke<{ status: string; path?: string }>(
              "settings.selectLunaTranslatorPath"
            );
            if (picked?.status === "canceled") {
              return;
            }
            result = { success: picked?.status === "success", error: picked?.status };
            done = t("pcSetup.notice.lunaChosen", { path: picked?.path ?? "" });
            break;
          }
          case "applyLunaConfig":
            result = await invoke("pcSetup.applyLunaConfig");
            done = t("pcSetup.notice.lunaConfigApplied");
            break;
          case "openSetupCheck":
            result = await invoke("pcSetup.openSetupCheckPage");
            break;
        }
        setNotice(result?.success ? done : errorText(result?.error));
      } catch (error) {
        setNotice(errorText(String(error)));
      } finally {
        setBusy(null);
        setProgress("");
        void refresh();
      }
    },
    [errorText, refresh, t]
  );

  const doneCount = useMemo(
    () => WIZARD_STEPS.filter((s) => stepDone(s, checks)).length,
    [checks]
  );
  const totalWithChecks = WIZARD_STEPS.filter((s) => s.checks.length > 0).length;

  return (
    <div className="wizard-overlay">
      <div className="wizard-card pc-setup-card">
        <div className="wizard-progress">
          {WIZARD_STEPS.map((s, i) => (
            <button
              key={s.id}
              type="button"
              title={t(`pcSetup.${s.id}.title`)}
              aria-label={t(`pcSetup.${s.id}.title`)}
              className={`wizard-progress-dot ${i <= index ? "active" : ""} ${i === index ? "current" : ""} ${stepDone(s, checks) ? "done" : ""}`}
              onClick={() => setIndex(i)}
            />
          ))}
        </div>

        <div className="wizard-content">
          <h2 className="wizard-title">{t(`pcSetup.${step.id}.title`)}</h2>
          <p className="wizard-text">{t(`pcSetup.${step.id}.description`)}</p>

          {backendError && (
            <div className="pc-setup-banner">
              {t("pcSetup.backendDown")}
            </div>
          )}

          {step.id === "welcome" && (
            <div className="wizard-connectivity">
              {WIZARD_STEPS.filter((s) => s.checks.length > 0).map((s) => (
                <div key={s.id} className={`wizard-conn-item ${stepDone(s, checks) ? "connected" : ""}`}>
                  <span className="wizard-conn-icon">{stepDone(s, checks) ? ICONS.ok : ICONS.pending}</span>
                  <div>
                    <strong>{t(`pcSetup.${s.id}.title`)}</strong>
                  </div>
                </div>
              ))}
            </div>
          )}

          {step.steps > 0 && (
            <ol className="pc-setup-steps">
              {Array.from({ length: step.steps }, (_, i) => (
                <li key={i}>
                  {t(`pcSetup.${step.id}.step${i + 1}`, { code: ANKICONNECT_CODE, relay: RELAY_URL })}
                </li>
              ))}
            </ol>
          )}

          {step.actions.length > 0 && (
            <div className="pc-setup-actions">
              {step.actions.map((action) => (
                <button
                  key={action}
                  type="button"
                  className="wizard-btn wizard-btn-back"
                  disabled={busy !== null}
                  onClick={() => void run(action)}
                >
                  {busy === action ? t("pcSetup.working") : t(`pcSetup.actions.${action}`)}
                </button>
              ))}
            </div>
          )}

          {(notice || progress) && <p className="pc-setup-notice">{progress || notice}</p>}

          {step.checks.length > 0 && (
            <div className="wizard-connectivity">
              {step.checks.map((id) => {
                const check = checks.get(id);
                const status = check?.status ?? "pending";
                return (
                  <div
                    key={id}
                    className={`wizard-conn-item ${status === "ok" ? "connected" : status === "fail" ? "failed" : ""}`}
                  >
                    <span className="wizard-conn-icon">{ICONS[status]}</span>
                    <div>
                      <strong>{check?.title ?? t(`pcSetup.checkNames.${id}`)}</strong>
                      <p>{check ? check.detail : t("pcSetup.checking")}</p>
                      {check && check.status !== "ok" && check.fix && <p className="pc-setup-fix">{check.fix}</p>}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {step.id === "finish" && (
            <p className="wizard-text">
              {t("pcSetup.finish.summary", { done: doneCount, total: totalWithChecks })}
            </p>
          )}

          {step.checks.length > 0 && (
            <p className="wizard-text-muted">
              <button type="button" className="pc-setup-link" disabled={loading} onClick={() => void refresh()}>
                {loading ? t("pcSetup.checking") : t("pcSetup.recheck")}
              </button>{" "}
              {t("pcSetup.autoRecheck")}
            </p>
          )}
        </div>

        <div className="wizard-footer">
          <button className="wizard-btn wizard-btn-skip" onClick={finish}>
            {t("pcSetup.close")}
          </button>
          <div className="wizard-footer-right">
            {!isFirst && (
              <button className="wizard-btn wizard-btn-back" onClick={() => setIndex(index - 1)}>
                {t("wizard.back")}
              </button>
            )}
            <button
              className="wizard-btn wizard-btn-next"
              onClick={() => (isLast ? finish() : setIndex(index + 1))}
            >
              {isLast ? t("pcSetup.done") : stepDone(step, checks) || step.checks.length === 0 ? t("wizard.next") : t("pcSetup.skipStep")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
