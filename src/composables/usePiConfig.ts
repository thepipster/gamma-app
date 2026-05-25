import { ref, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type {
  PiConfig,
  PiConfigsMessage,
  DeployLogMessage,
  DeployLogLevel,
} from "../types/protocol";
import { notifyPiConfigsChanged } from "./usePiNames";

const WS_URL = "ws://localhost:8765";
const LS_KEY = "gamma-app-pi-configs";

export interface DeployLogEntry {
  line: string;
  level: DeployLogLevel;
}

export type DeployStatus = "idle" | "deploying" | "done" | "failed";

export interface PiDeployState {
  status: DeployStatus;
  logs: DeployLogEntry[];
}

// ── localStorage helpers ───────────────────────────────────────────────────

function loadLocal(): PiConfig[] {
  try {
    return JSON.parse(localStorage.getItem(LS_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function persistLocal(cfgs: PiConfig[]): void {
  localStorage.setItem(LS_KEY, JSON.stringify(cfgs));
  notifyPiConfigsChanged();
}

// ── composable ─────────────────────────────────────────────────────────────

export function usePiConfig() {
  // Seed from localStorage so configs are available immediately, offline or not.
  const configs = ref<PiConfig[]>(loadLocal());
  const deployStates = ref<Map<string, PiDeployState>>(new Map());

  const { send, onMessage, onOpen, status } = useWebSocket(WS_URL);

  // On every connect: push local configs so backend is up to date, then
  // request any configs it has from other sessions.
  onOpen(() => {
    for (const cfg of configs.value) {
      send({ type: "save_pi_config", config: cfg });
    }
    send({ type: "get_pi_configs" });
  });

  onMessage((raw) => {
    const msg = raw as { type: string };

    if (msg.type === "pi_configs") {
      // Merge: adopt any configs the backend knows about that we don't have locally.
      const remote = (msg as unknown as PiConfigsMessage).configs;
      const local = new Map(configs.value.map((c) => [c.id!, c]));
      for (const rc of remote) {
        if (rc.id && !local.has(rc.id)) local.set(rc.id, rc);
      }
      configs.value = Array.from(local.values());
      persistLocal(configs.value);
    }

    if (msg.type === "deploy_log") {
      const m = msg as unknown as DeployLogMessage;
      const existing = deployStates.value.get(m.pi_id) ?? {
        status: "deploying" as DeployStatus,
        logs: [],
      };
      const deployStatus: DeployStatus =
        m.level === "done" ? "done" : m.level === "failed" ? "failed" : "deploying";
      deployStates.value = new Map(deployStates.value).set(m.pi_id, {
        status: deployStatus,
        logs: [...existing.logs, { line: m.line, level: m.level }],
      });
    }
  });

  // ── config mutations (always local-first) ────────────────────────────────

  function saveConfig(config: PiConfig): void {
    // Assign a UUID client-side so we never need the backend for identity.
    const saved: PiConfig = config.id
      ? { ...config }
      : { ...config, id: crypto.randomUUID() };

    const idx = configs.value.findIndex((c) => c.id === saved.id);
    configs.value =
      idx >= 0
        ? configs.value.map((c) => (c.id === saved.id ? saved : c))
        : [...configs.value, saved];

    persistLocal(configs.value);

    // Best-effort sync to backend if connected.
    if (status.value === "connected") send({ type: "save_pi_config", config: saved });
  }

  function deleteConfig(id: string): void {
    configs.value = configs.value.filter((c) => c.id !== id);
    persistLocal(configs.value);
    if (status.value === "connected") send({ type: "delete_pi_config", id });
  }

  // ── deploy (requires backend) ─────────────────────────────────────────────

  function deployPi(id: string): void {
    const config = configs.value.find((c) => c.id === id);
    if (!config) return;
    deployStates.value = new Map(deployStates.value).set(id, {
      status: "deploying",
      logs: [],
    });
    send({ type: "deploy_pi", id, config });
  }

  function testConnection(id: string): void {
    const config = configs.value.find((c) => c.id === id);
    if (!config) return;
    deployStates.value = new Map(deployStates.value).set(id, {
      status: "deploying",
      logs: [],
    });
    send({ type: "test_pi_connection", id, config });
  }

  function clearLogs(id: string): void {
    const existing = deployStates.value.get(id);
    if (existing) {
      deployStates.value = new Map(deployStates.value).set(id, {
        ...existing,
        logs: [],
        status: "idle",
      });
    }
  }

  return {
    configs: readonly(configs),
    deployStates: readonly(deployStates),
    wsStatus: status,
    saveConfig,
    deleteConfig,
    deployPi,
    testConnection,
    clearLogs,
  };
}
