/** Shared toast helpers — old-app parity: one message, 3.5s auto-hide, error variant for failures. */
import { toast } from 'vue-sonner'

export const TOAST_DURATION = 3500

export function toastError(message: string) {
  toast.error(message, { duration: TOAST_DURATION })
}

export function toastSuccess(message: string) {
  toast.success(message, { duration: TOAST_DURATION })
}

export function errMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}
