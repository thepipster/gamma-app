<template>
  <div class="app-layout">
    <header class="app-header">
      <div class="brand-block">
        <span class="brand-kicker">Sensor Console</span>
        <h1>UAP Gamma Detector</h1>
      </div>

      <nav class="page-nav">
        <button
          v-for="p in PAGES"
          :key="p.id"
          class="nav-btn"
          :class="{ active: page === p.id }"
          @click="page = p.id"
        >{{ p.label }}</button>
      </nav>

      <div class="command-strip">
        <ControlPanel />
      </div>
    </header>

    <main class="app-main">
      <HomePage       v-show="page === 'home'"        />
      <RFPage         v-show="page === 'rf'"          />
      <GammaPage      v-show="page === 'gamma'"       />
      <PressurePage   v-show="page === 'pressure'"    />
      <MagneticPage   v-show="page === 'magnetic'"    />
      <EnvironmentPage v-show="page === 'environment'" />
    </main>

    <footer>
      <StatusBar />
    </footer>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from "vue";
import { invoke } from "@tauri-apps/api/core";
import HomePage  from "./pages/HomePage.vue";
import RFPage    from "./pages/RFPage.vue";
import GammaPage from "./pages/GammaPage.vue";
import PressurePage    from "./pages/PressurePage.vue";
import MagneticPage    from "./pages/MagneticPage.vue";
import EnvironmentPage from "./pages/EnvironmentPage.vue";
import StatusBar       from "./components/StatusBar.vue";
import ControlPanel    from "./components/ControlPanel.vue";

const PAGES = [
  { id: "home",        label: "Home"        },
  { id: "rf",          label: "RF"          },
  { id: "gamma",       label: "Gamma"       },
  { id: "pressure",    label: "Pressure"    },
  { id: "magnetic",    label: "Magnetic"    },
  { id: "environment", label: "Environment" },
] as const;

type PageId = typeof PAGES[number]["id"];
const page = ref<PageId>("home");

onMounted(async () => {
  const alreadyUp = await new Promise<boolean>((resolve) => {
    const ws = new WebSocket("ws://localhost:8765");
    const t = setTimeout(() => { ws.close(); resolve(false); }, 500);
    ws.onopen  = () => { clearTimeout(t); ws.close(); resolve(true);  };
    ws.onerror = () => { clearTimeout(t); ws.close(); resolve(false); };
  });

  if (!alreadyUp) {
    try {
      await invoke("start_backend");
    } catch (e) {
      console.error("Failed to start backend:", e);
    }
  }
});
</script>

<style>
.app-layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  background:
    linear-gradient(180deg, rgba(0,255,136,0.035), transparent 26%),
    var(--bg-app);
}

/* ── Header ──────────────────────────────────────────────────────────────── */

.app-header {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 14px;
  background: color-mix(in srgb, var(--bg-shell), #000 18%);
  border-bottom: 1px solid var(--border-default);
  flex-shrink: 0;
}

.brand-block {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 176px;
}

.brand-kicker {
  color: var(--text-faint);
  font-family: var(--font-mono);
  font-size: var(--font-size-xxs);
  letter-spacing: var(--letter-spaced-lg);
  text-transform: uppercase;
}

h1 {
  font-size: var(--font-size-title);
  font-weight: 600;
  color: var(--accent-green);
  letter-spacing: var(--letter-spaced-title);
  text-transform: uppercase;
  white-space: nowrap;
}

/* ── Page navigation ─────────────────────────────────────────────────────── */

.page-nav {
  display: flex;
  gap: 2px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  padding: 2px;
  background: var(--surface-0);
  flex-shrink: 0;
}

.nav-btn {
  padding: 5px 16px;
  background: transparent;
  border: none;
  border-radius: var(--radius-sm);
  color: var(--text-dim);
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  cursor: pointer;
  letter-spacing: var(--letter-spaced-md);
  text-transform: uppercase;
  transition: color 0.1s, background 0.1s;
}
.nav-btn:hover:not(.active) { color: var(--text-default); background: var(--surface-2); }
.nav-btn.active { color: #00150c; background: var(--accent-green); font-weight: 700; }

.command-strip {
  display: flex;
  align-items: center;
  min-width: 0;
  margin-left: auto;
  padding: 5px;
  background: var(--surface-0);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
}

/* ── Main content ────────────────────────────────────────────────────────── */

.app-main {
  flex: 1;
  display: flex;
  padding: 12px;
  overflow: hidden;
  min-height: 0;
}

/* Each page component fills the main area */
.app-main > * {
  flex: 1;
  min-height: 0;
  min-width: 0;
}

footer { flex-shrink: 0; }
</style>
