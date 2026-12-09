/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Optional API origin when the frontend is served separately from the backend. */
  readonly VITE_API_URL?: string
}
