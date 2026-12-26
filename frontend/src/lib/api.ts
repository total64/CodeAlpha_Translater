import axios from "axios";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export const api = axios.create({
  baseURL: API_BASE,
  headers: {
    "Content-Type": "application/json",
  },
  timeout: 25000,
});

export function extractApiError(err: unknown): { code: string; message: string; requestId?: string } {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as any;
    if (data?.error?.message) {
      return {
        code: data.error.code || "API_ERROR",
        message: data.error.message,
        requestId: data.error.request_id,
      };
    }
    if (err.code === "ERR_NETWORK") {
      return {
        code: "NETWORK_ERROR",
        message: "Unable to reach the backend API server. Verify the server is running on port 8000.",
      };
    }
  }
  return {
    code: "UNKNOWN_ERROR",
    message: err instanceof Error ? err.message : "An unexpected error occurred.",
  };
}
