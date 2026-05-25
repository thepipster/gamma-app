import { readonly, ref } from "vue";
import type { PiConfig } from "../types/protocol";

const LS_KEY = "gamma-app-pi-configs";
const CHANGE_EVENT = "gamma-app-pi-configs-changed";

const configs = ref<PiConfig[]>(readConfigs());
let listenersInstalled = false;

function readConfigs(): PiConfig[] {
  if (typeof window === "undefined") return [];
  try {
    return JSON.parse(localStorage.getItem(LS_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function refreshConfigs(): void {
  configs.value = readConfigs();
}

function normalizeHost(host: string): string {
  return host.trim().replace(/\.local$/i, "").toLowerCase();
}

function ensureListeners(): void {
  if (listenersInstalled || typeof window === "undefined") return;
  listenersInstalled = true;
  window.addEventListener("storage", refreshConfigs);
  window.addEventListener(CHANGE_EVENT, refreshConfigs);
}

export function notifyPiConfigsChanged(): void {
  refreshConfigs();
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(CHANGE_EVENT));
  }
}

export function usePiNames() {
  ensureListeners();

  function nameForPi(sensor: { hostname: string }): string {
    const sensorHost = normalizeHost(sensor.hostname);
    const match = configs.value.find((cfg) => {
      const cfgHost = normalizeHost(cfg.host);
      return cfgHost === sensorHost || cfg.host.trim().toLowerCase() === sensor.hostname.trim().toLowerCase();
    });
    return match?.name?.trim() || sensor.hostname;
  }

  return {
    piConfigs: readonly(configs),
    nameForPi,
  };
}
