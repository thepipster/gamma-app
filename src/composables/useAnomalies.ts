import { ref, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type {
  AnomalyEventSummary,
  AnomalyEventMessage,
  AnomalyListMessage,
  AnomalyDetailMessage,
} from "../types/protocol";

const WS_URL = "ws://localhost:8765";

export function useAnomalies() {
  const ws = useWebSocket(WS_URL);
  const events = ref<AnomalyEventSummary[]>([]);
  const detail = ref<AnomalyDetailMessage | null>(null);

  ws.onOpen(() => {
    ws.send({ type: "list_anomaly_events" });
  });

  ws.onMessage((raw) => {
    const msg = raw as { type: string };

    if (msg.type === "anomaly_list") {
      events.value = (msg as AnomalyListMessage).events;
    } else if (msg.type === "anomaly_event") {
      const { type: _t, ...summary } = msg as AnomalyEventMessage;
      events.value = [summary as AnomalyEventSummary, ...events.value];
    } else if (msg.type === "anomaly_detail") {
      detail.value = msg as AnomalyDetailMessage;
    }
  });

  function deleteEvent(id: string) {
    ws.send({ type: "delete_anomaly_event", id });
  }

  function requestDetail(id: string) {
    detail.value = null;
    ws.send({ type: "get_anomaly_detail", id });
  }

  function clearDetail() {
    detail.value = null;
  }

  return {
    events: readonly(events),
    detail: readonly(detail),
    deleteEvent,
    requestDetail,
    clearDetail,
  };
}
