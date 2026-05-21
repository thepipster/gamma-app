/// <reference types="vite/client" />

declare module "*.vue" {
  import type { DefineComponent } from "vue";
  const component: DefineComponent<{}, {}, any>;
  export default component;
}

// Injected by vite.config.ts define
declare const __APP_VERSION__: string;

interface ImportMetaEnv {
  readonly VITE_MOCK_BACKEND?: string;
}

