import { ref, onUnmounted, readonly } from "vue";

export type WsStatus = "connecting" | "connected" | "disconnected" | "error";

export function useWebSocket(url: string, reconnectDelayMs = 2000) {
  const status = ref<WsStatus>("disconnected");
  const lastError = ref<string | null>(null);
  let ws: WebSocket | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  const messageHandlers = new Set<(data: unknown) => void>();
  const openHandlers = new Set<() => void>();

  function connect() {
    status.value = "connecting";
    ws = new WebSocket(url);

    ws.onopen = () => {
      status.value = "connected";
      lastError.value = null;
      openHandlers.forEach((h) => h());
    };

    ws.onmessage = (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data as string);
        messageHandlers.forEach((h) => h(data));
      } catch {
        // Binary or malformed JSON — ignore
      }
    };

    ws.onclose = () => {
      status.value = "disconnected";
      scheduleReconnect();
    };

    ws.onerror = () => {
      status.value = "error";
      lastError.value = "WebSocket error";
    };
  }

  function scheduleReconnect() {
    if (reconnectTimer) clearTimeout(reconnectTimer);
    reconnectTimer = setTimeout(connect, reconnectDelayMs);
  }

  function send(payload: unknown) {
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  }

  function onMessage(handler: (data: unknown) => void): () => void {
    messageHandlers.add(handler);
    return () => messageHandlers.delete(handler);
  }

  function onOpen(handler: () => void): () => void {
    openHandlers.add(handler);
    return () => openHandlers.delete(handler);
  }

  function disconnect() {
    if (reconnectTimer) clearTimeout(reconnectTimer);
    reconnectTimer = null;
    ws?.close();
    ws = null;
    status.value = "disconnected";
  }

  onUnmounted(disconnect);
  connect();

  return {
    status: readonly(status),
    lastError: readonly(lastError),
    send,
    onMessage,
    onOpen,
    disconnect,
  };
}
