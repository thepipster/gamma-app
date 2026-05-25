<template>
  <div class="modal-backdrop" @click.self="$emit('close')">
    <div class="modal">
      <div class="modal-header">
        <span class="modal-title">Pi Sensor Nodes</span>
        <span class="backend-status" :class="wsStatus">{{ backendStatusLabel }}</span>
        <button class="close-btn" @click="$emit('close')">✕</button>
      </div>

      <div class="modal-body">

        <!-- Saved Pi list -->
        <div v-if="configs.length" class="pi-list">
          <div
            v-for="cfg in configs"
            :key="cfg.id"
            class="pi-row"
            :class="{ expanded: expandedId === cfg.id }"
          >
            <div class="pi-row-header">
              <span class="pi-name">{{ cfg.name }}</span>
              <span class="pi-host">{{ cfg.user }}@{{ cfg.host }}</span>

              <div class="pi-actions">
                <button
                  class="action-btn test"
                  :disabled="wsStatus !== 'connected' || isDeploying(cfg.id!)"
                  :title="wsStatus !== 'connected' ? 'Backend offline' : 'Test SSH connection'"
                  @click="runTest(cfg.id!)"
                >Test</button>
                <button
                  class="action-btn deploy"
                  :disabled="wsStatus !== 'connected' || isDeploying(cfg.id!)"
                  :title="wsStatus !== 'connected' ? 'Backend offline' : 'Deploy sensor code and restart service'"
                  @click="runDeploy(cfg.id!)"
                >{{ isDeploying(cfg.id!) ? "Deploying…" : "Deploy" }}</button>
                <button
                  class="action-btn edit"
                  @click="startEdit(cfg)"
                  title="Edit configuration"
                >Edit</button>
                <button
                  class="action-btn delete"
                  @click="confirmDelete(cfg.id!)"
                  title="Delete"
                >✕</button>
              </div>

            </div>

            <!-- Progress: shown whenever there's deployment activity -->
            <template v-if="getState(cfg.id!)">
              <!-- Status bar: current step + collapse toggle when done -->
              <div class="progress-bar" :class="getState(cfg.id!)!.status">
                <span class="progress-dot" :class="getState(cfg.id!)!.status" />
                <span class="progress-step">{{ currentStep(cfg.id!) }}</span>
                <button
                  v-if="!isDeploying(cfg.id!)"
                  class="log-toggle"
                  @click="toggleExpand(cfg.id!)"
                >{{ expandedId === cfg.id ? '▲ hide' : '▼ log' }}</button>
              </div>

              <!-- Log: always open while deploying, collapsible when done/failed -->
              <div
                v-if="isDeploying(cfg.id!) || expandedId === cfg.id"
                class="log-panel"
                :ref="(el) => setLogRef(cfg.id!, el)"
              >
                <div
                  v-for="(entry, i) in getState(cfg.id!)!.logs"
                  :key="i"
                  class="log-line"
                  :class="entry.level"
                >{{ entry.line }}</div>
                <span v-if="isDeploying(cfg.id!)" class="log-cursor">▊</span>
              </div>
            </template>
          </div>
        </div>

        <div v-else class="no-pis">
          No Pi nodes configured yet.
        </div>

        <!-- Add / Edit form -->
        <div class="form-section">
          <div class="form-title">{{ editingId ? "Edit Pi Node" : "Add Pi Node" }}</div>

          <div class="form-grid">
            <label>Name</label>
            <input v-model="form.name" placeholder="gamma-pi-1" />

            <label>Host</label>
            <input v-model="form.host" placeholder="raspberrypi.local or 192.168.1.x" />

            <label>SSH User</label>
            <input v-model="form.user" placeholder="mike" />

            <label>Auth</label>
            <select v-model="form.auth">
              <option value="key">SSH Key</option>
              <option value="password">Password</option>
            </select>

            <template v-if="form.auth === 'key'">
              <label>Key Path</label>
              <input v-model="form.key_path" placeholder="~/.ssh/id_rsa" />
            </template>

            <template v-else>
              <label>Password</label>
              <input v-model="form.password" type="password" placeholder="SSH password" />
              <div class="form-note" style="grid-column: 1/-1">
                ⚠ Stored as plain text in ~/.gamma-app/pi-config.json
              </div>
            </template>

            <label>App Host</label>
            <input
              v-model="form.app_host"
              placeholder="IP of this Mac visible to Pi (e.g. thor.local)"
            />

            <label>App Port</label>
            <input v-model.number="form.app_port" type="number" placeholder="8766" />
          </div>

          <div class="form-actions">
            <button class="action-btn" @click="cancelEdit" v-if="editingId">Cancel</button>
            <button class="action-btn save" @click="submitForm">
              {{ editingId ? "Update" : "Add Pi" }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, nextTick, watch } from "vue";
import { usePiConfig } from "../composables/usePiConfig";
import type { PiConfig } from "../types/protocol";

defineEmits<{ close: [] }>();

const { configs, deployStates, wsStatus, saveConfig, deleteConfig, deployPi, testConnection } = usePiConfig();

const backendStatusLabel = computed(() =>
  wsStatus.value === "connected" ? "backend online"
  : wsStatus.value === "connecting" ? "connecting…"
  : "backend offline"
);

// ── log panel refs (Map so v-for doesn't clobber a single ref) ────────────
const expandedId = ref<string | null>(null);
const logPanelRefs = new Map<string, HTMLElement>();

function setLogRef(id: string, el: unknown) {
  if (el instanceof HTMLElement) logPanelRefs.set(id, el);
  else logPanelRefs.delete(id);
}

function toggleExpand(id: string) {
  expandedId.value = expandedId.value === id ? null : id;
}

function scrollLog(id: string) {
  nextTick(() => {
    const el = logPanelRefs.get(id);
    if (el) el.scrollTop = el.scrollHeight;
  });
}

function currentStep(id: string): string {
  const logs = getState(id)?.logs ?? [];
  const status = getState(id)?.status;
  if (!logs.length) return "starting…";
  if (status === "done") return "complete";
  if (status === "failed") return "failed";
  return logs[logs.length - 1].line.trim() || "…";
}

// Scroll on every new log line; auto-collapse expandedId when done
watch(deployStates, (states) => {
  for (const [id] of states) scrollLog(id);
}, { deep: true });

// ── deploy / test ──────────────────────────────────────────────────────────
function getState(id: string) {
  return deployStates.value.get(id) ?? null;
}

function isDeploying(id: string): boolean {
  return getState(id)?.status === "deploying";
}

function runDeploy(id: string) {
  deployPi(id);
}

function runTest(id: string) {
  testConnection(id);
}

function confirmDelete(id: string) {
  const cfg = configs.value.find((c) => c.id === id);
  if (cfg && window.confirm(`Remove "${cfg.name}"?`)) {
    deleteConfig(id);
    if (editingId.value === id) cancelEdit();
  }
}

// ── form ───────────────────────────────────────────────────────────────────
const editingId = ref<string | null>(null);

const defaultForm = (): PiConfig => ({
  name: "",
  host: "",
  user: "mike",
  auth: "key",
  key_path: "~/.ssh/id_rsa",
  password: "",
  app_host: "",
  app_port: 8766,
});

const form = reactive<PiConfig>(defaultForm());

function startEdit(cfg: PiConfig) {
  editingId.value = cfg.id ?? null;
  Object.assign(form, { ...cfg });
}

function cancelEdit() {
  editingId.value = null;
  Object.assign(form, defaultForm());
}

function submitForm() {
  if (!form.name.trim() || !form.host.trim()) return;
  saveConfig({
    ...form,
    id: editingId.value ?? undefined,
  });
  cancelEdit();
}
</script>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.7);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}

.modal {
  background: #0e0e0e;
  border: 1px solid #2a2a2a;
  border-radius: 6px;
  width: 680px;
  max-width: 95vw;
  max-height: 85vh;
  display: flex;
  flex-direction: column;
  font-family: var(--font-mono);
  font-size: var(--font-size-md);
}

.modal-header {
  display: flex;
  align-items: center;
  padding: 12px 16px;
  border-bottom: 1px solid #1e1e1e;
  flex-shrink: 0;
}
.modal-title { color: #00ff88; font-size: var(--font-size-lg); font-weight: 600; letter-spacing: var(--letter-spaced-xl); text-transform: uppercase; flex: 1; }
.backend-status { font-size: var(--font-size-xs); font-family: var(--font-mono); margin-right: 12px; }
.backend-status.connected    { color: #00ff88; }
.backend-status.connecting   { color: #ffa000; }
.backend-status.disconnected,
.backend-status.error        { color: var(--text-muted); }
.close-btn { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: var(--font-size-title); padding: 0 4px; }
.close-btn:hover { color: var(--text-default); }

.modal-body { padding: 14px 16px; overflow-y: auto; display: flex; flex-direction: column; gap: 16px; }


/* Pi list */
.pi-list { display: flex; flex-direction: column; gap: 6px; }

.pi-row {
  border: 1px solid #1e1e1e;
  border-radius: 4px;
  overflow: hidden;
}

.pi-row-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 10px;
  background: #080808;
}

.pi-name { color: var(--text-strong); font-weight: 600; min-width: 110px; }
.pi-host { color: var(--text-dim); flex: 1; font-size: var(--font-size-sm); }

.pi-actions { display: flex; gap: 5px; }

.action-btn {
  padding: 2px 10px;
  border-radius: 3px;
  border: 1px solid #2a2a2a;
  background: #111;
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}
.action-btn:disabled { opacity: 0.4; cursor: not-allowed; }
.action-btn.test:hover:not(:disabled)   { border-color: #ffa000; color: #ffa000; }
.action-btn.deploy:hover:not(:disabled) { border-color: #00ff88; color: #00ff88; }
.action-btn.edit:hover:not(:disabled)   { border-color: #4488ff; color: #4488ff; }
.action-btn.delete:hover:not(:disabled) { border-color: #ff4444; color: #ff4444; }
.action-btn.save                        { border-color: rgba(0,255,136,0.4); color: #00ff88; }
.action-btn.save:hover                  { background: rgba(0,255,136,0.07); }

/* Progress area */
.progress-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 10px;
  background: #060606;
  border-top: 1px solid #111;
  font-size: var(--font-size-sm);
}
.progress-dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.progress-dot.deploying { background: #ffa000; box-shadow: 0 0 4px #ffa000; animation: pulse 1s ease-in-out infinite; }
.progress-dot.done      { background: #00ff88; box-shadow: 0 0 4px #00ff88; }
.progress-dot.failed    { background: #ff4444; }

.progress-step { flex: 1; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.progress-bar.deploying .progress-step { color: var(--text-default); }
.progress-bar.done .progress-step      { color: #00ff88; }
.progress-bar.failed .progress-step    { color: #ff4444; }

.log-toggle { background: none; border: none; color: var(--text-dim); cursor: pointer; font-size: var(--font-size-xs); font-family: var(--font-mono); flex-shrink: 0; }
.log-toggle:hover { color: var(--text-secondary); }

/* Log panel */
.log-panel {
  padding: 8px 10px;
  background: #030303;
  border-top: 1px solid #0d0d0d;
  max-height: 220px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.log-line { font-size: var(--font-size-sm); color: var(--text-log); white-space: pre-wrap; line-height: 1.6; }
.log-line.done   { color: #00ff88; }
.log-line.failed { color: #ff4444; }
.log-line.warn   { color: #886600; }
.log-line.error  { color: #ff6666; }

.log-cursor {
  color: #ffa000;
  animation: blink 0.8s step-end infinite;
  font-size: var(--font-size-sm);
  line-height: 1.6;
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50%       { opacity: 0.3; }
}
@keyframes blink {
  0%, 100% { opacity: 1; }
  50%       { opacity: 0; }
}

.no-pis { color: var(--text-dim); text-align: center; padding: 12px; }

/* Form */
.form-section {
  border-top: 1px solid #1a1a1a;
  padding-top: 14px;
}
.form-title { color: var(--text-muted); font-size: var(--font-size-sm); text-transform: uppercase; letter-spacing: var(--letter-spaced-lg); margin-bottom: 10px; }

.form-grid {
  display: grid;
  grid-template-columns: 90px 1fr;
  gap: 6px 10px;
  align-items: center;
}
.form-grid label { color: var(--text-dim); font-size: var(--font-size-sm); text-align: right; }
.form-grid input,
.form-grid select {
  background: #111;
  border: 1px solid #2a2a2a;
  border-radius: 3px;
  color: var(--text-strong);
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  padding: 4px 8px;
  outline: none;
}
.form-grid input:focus,
.form-grid select:focus { border-color: #444; }
.form-note { color: #553300; font-size: var(--font-size-xs); padding: 2px 0; }

.form-actions { display: flex; justify-content: flex-end; gap: 6px; margin-top: 10px; }
</style>
