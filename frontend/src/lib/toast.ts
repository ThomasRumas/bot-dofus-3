/** Shared toast helpers — old-app parity: one message, 3.5s auto-hide, error variant for failures. */
import { toast } from 'vue-sonner'
import { ApiError } from '@/services/api/api'

export const TOAST_DURATION = 3500

export function toastError(message: string) {
  toast.error(message, { duration: TOAST_DURATION })
}

export function toastSuccess(message: string) {
  toast.success(message, { duration: TOAST_DURATION })
}

/** User-facing error text: the FastAPI detail when the API provided one, else the raw message. */
export function errMessage(error: unknown): string {
  if (error instanceof ApiError && error.detail != null) return error.detail
  return error instanceof Error ? error.message : String(error)
}
