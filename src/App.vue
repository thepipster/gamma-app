<template>
  <div class="app-layout">
    <header class="app-header">
      <h1>UAP Gamma Detector</h1>
      <ControlPanel />
    </header>

    <main class="app-main">
      <section class="rf-section">
        <h2>RF Spectrum — HackRF One</h2>
        <RFWaterfall />
      </section>
      <section class="gamma-section">
        <h2>Gamma — Radiacode 110</h2>
        <GammaPanel />
      </section>
    </main>

    <footer>
      <StatusBar />
    </footer>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from "vue";
import { invoke } from "@tauri-apps/api/core";
import RFWaterfall from "./components/RFWaterfall.vue";
import GammaPanel from "./components/GammaPanel.vue";
import StatusBar from "./components/StatusBar.vue";
import ControlPanel from "./components/ControlPanel.vue";

onMounted(async () => {
  // If a backend is already running (dev mode), skip spawning the sidecar.
  const alreadyUp = await new Promise<boolean>((resolve) => {
    const ws = new WebSocket("ws://localhost:8765");
    const t = setTimeout(() => { ws.close(); resolve(false); }, 500);
    ws.onopen = () => { clearTimeout(t); ws.close(); resolve(true); };
    ws.onerror = () => { clearTimeout(t); ws.close(); resolve(false); };
  });

  if (!alreadyUp) {
    const mock = import.meta.env.VITE_MOCK_BACKEND === "true";
    try {
      await invoke("start_backend", { mock });
    } catch (e) {
      console.error("Failed to start backend:", e);
    }
  }
});
</script>

<style>
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html, body, #app { height: 100%; background: #000; color: #ccc; font-family: sans-serif; }

.app-layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
}
.app-header {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 8px 16px;
  background: #0a0a0a;
  border-bottom: 1px solid #1e1e1e;
  flex-shrink: 0;
}
h1 {
  font-size: 15px;
  font-weight: 600;
  color: #00ff88;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  white-space: nowrap;
}
h2 {
  font-size: 11px;
  color: #555;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  margin-bottom: 6px;
  flex-shrink: 0;
}
.app-main {
  flex: 1;
  display: flex;
  gap: 10px;
  padding: 10px;
  overflow: hidden;
  min-height: 0;
}
.rf-section {
  flex: 2;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}
.gamma-section {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 280px;
  max-width: 420px;
  min-height: 0;
}
footer { flex-shrink: 0; }
</style>
