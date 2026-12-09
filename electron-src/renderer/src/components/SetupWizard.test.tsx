// @vitest-environment jsdom

import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "../i18n/en.json";
import { ANKICONNECT_CODE, RELAY_URL, SetupWizard, WIZARD_STEPS, stepDone } from "./SetupWizard";

function check(id: string, status: "ok" | "warn" | "fail" | "skip", fix = "") {
  return { id, title: `Title ${id}`, status, detail: `Detail ${id}`, fix };
}

describe("SetupWizard (PC setup)", () => {
  let container: HTMLDivElement;
  let root: Root;
  let invoke: ReturnType<typeof vi.fn>;
  let checks: ReturnType<typeof check>[];
  const onComplete = vi.fn();

  function button(label: string): HTMLButtonElement {
    const result = Array.from(document.body.querySelectorAll("button")).find(
      (element) => element.textContent === label || element.getAttribute("aria-label") === label
    );
    expect(result, label).toBeDefined();
    return result!;
  }

  async function click(label: string) {
    await act(async () => button(label).click());
  }

  async function goTo(stepId: string) {
    await click((en.pcSetup as Record<string, { title?: string }>)[stepId].title!);
  }

  beforeEach(async () => {
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
    onComplete.mockReset();
    checks = [check("anki_installed", "ok"), check("ankiconnect_addon", "fail", "Install the add-on.")];
    invoke = vi.fn(async (channel: string) => {
      if (channel === "pcSetup.getChecks") return { success: true, checks };
      if (channel === "settings.selectLunaTranslatorPath") return { status: "canceled" };
      return { success: true };
    });
    Object.defineProperty(window, "ipcRenderer", {
      configurable: true,
      value: { invoke, on: () => () => undefined }
    });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    await act(async () => root.render(<SetupWizard onComplete={onComplete} />));
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    (globalThis as any).IS_REACT_ACT_ENVIRONMENT = false;
  });

  it("has an English title, description and every numbered step for each screen", () => {
    const strings = en.pcSetup as unknown as Record<string, Record<string, string>>;
    for (const step of WIZARD_STEPS) {
      expect(strings[step.id]?.title, step.id).toBeTruthy();
      expect(strings[step.id]?.description, step.id).toBeTruthy();
      for (let i = 1; i <= step.steps; i++) expect(strings[step.id][`step${i}`], `${step.id}.step${i}`).toBeTruthy();
      for (const action of step.actions) expect(strings.actions[action], action).toBeTruthy();
      for (const id of step.checks) expect(strings.checkNames[id], id).toBeTruthy();
    }
  });

  it("shows the live check rows and their fix text on a screen", async () => {
    await goTo("ankiconnect");
    expect(document.body.textContent).toContain("Title ankiconnect_addon");
    expect(document.body.textContent).toContain("Install the add-on.");
    // Not returned by the backend yet: falls back to the local name and "Checking…".
    expect(document.body.textContent).toContain(en.pcSetup.checkNames.ankiconnect);
    expect(button(en.pcSetup.skipStep)).toBeDefined();
  });

  it("copies only the fixed add-on code and relay URL", async () => {
    await goTo("ankiconnect");
    await click(en.pcSetup.actions.copyAddonCode);
    expect(invoke).toHaveBeenCalledWith("pcSetup.copyText", ANKICONNECT_CODE);
    await goTo("sync");
    await click(en.pcSetup.actions.copyRelayUrl);
    expect(invoke).toHaveBeenCalledWith("pcSetup.copyText", RELAY_URL);
    await click(en.pcSetup.actions.openSyncSettings);
    expect(invoke).toHaveBeenCalledWith("pcSetup.openSettings", "advanced");
  });

  it("installs Luna and then applies the standard config", async () => {
    await goTo("luna");
    await click(en.pcSetup.actions.installLuna);
    const channels = invoke.mock.calls.map((call) => call[0]);
    expect(channels.indexOf("pcSetup.applyLunaConfig")).toBeGreaterThan(channels.indexOf("pcSetup.installLuna"));
  });

  it("explains a known error in plain words", async () => {
    invoke.mockImplementation(async (channel: string) => {
      if (channel === "pcSetup.getChecks") return { success: true, checks };
      if (channel === "pcSetup.applyLunaConfig") return { success: false, error: "luna-running" };
      return { success: true };
    });
    await goTo("luna");
    await click(en.pcSetup.actions.applyLunaConfig);
    expect(document.body.textContent).toContain(en.pcSetup.errors["luna-running"]);
  });

  it("says when the backend is not answering", async () => {
    invoke.mockImplementation(async (channel: string) =>
      channel === "pcSetup.getChecks" ? { success: false, error: "ECONNREFUSED" } : { success: true }
    );
    await goTo("anki");
    expect(document.body.textContent).toContain(en.pcSetup.backendDown);
  });

  it("marks the wizard complete when closed", async () => {
    await click(en.pcSetup.close);
    expect(invoke).toHaveBeenCalledWith("pcSetup.markComplete");
    expect(onComplete).toHaveBeenCalled();
  });

  it("counts a screen as done only when all of its checks are ok", () => {
    const anki = WIZARD_STEPS.find((s) => s.id === "anki")!;
    const ankiconnect = WIZARD_STEPS.find((s) => s.id === "ankiconnect")!;
    const map = new Map(checks.map((c) => [c.id, c]));
    expect(stepDone(anki, map)).toBe(true);
    expect(stepDone(ankiconnect, map)).toBe(false);
    expect(stepDone(WIZARD_STEPS[0], map)).toBe(false);
  });
});
