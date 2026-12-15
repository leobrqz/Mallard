export interface ConfirmRequest {
  title: string;
  body: string;
  target?: string;
  detail?: string;
  confirmLabel: string;
  tone?: 'default' | 'danger';
  input?: { label: string; placeholder?: string; required?: boolean; value?: string };
  onConfirm: (inputValue?: string) => Promise<void> | void;
}

export interface ToastItem {
  id: number;
  text: string;
  tone: 'default' | 'success' | 'error';
}

export const ui = $state<{
  paletteOpen: boolean;
  aboutOpen: boolean;
  mobileNavOpen: boolean;
  confirm: ConfirmRequest | null;
  confirmBusy: boolean;
  confirmText: string;
  toasts: ToastItem[];
}>({
  paletteOpen: false,
  aboutOpen: false,
  mobileNavOpen: false,
  confirm: null,
  confirmBusy: false,
  confirmText: '',
  toasts: []
});

let toastId = 0;

export function toast(text: string, tone: ToastItem['tone'] = 'default') {
  const id = ++toastId;
  ui.toasts.push({ id, text, tone });
  window.setTimeout(() => {
    ui.toasts = ui.toasts.filter((t) => t.id !== id);
  }, 2800);
}

export function requestConfirm(req: ConfirmRequest) {
  ui.confirmText = req.input?.value ?? '';
  ui.confirm = req;
}

export async function runConfirm() {
  if (!ui.confirm || ui.confirmBusy) return;
  const req = ui.confirm;
  if (req.input?.required && !ui.confirmText.trim()) {
    toast(`${req.input.label} is required`, 'error');
    return;
  }
  ui.confirmBusy = true;
  try {
    await req.onConfirm(req.input ? ui.confirmText.trim() : undefined);
    ui.confirm = null;
  } catch (err) {
    toast(err instanceof Error ? err.message : 'Action failed', 'error');
  } finally {
    ui.confirmBusy = false;
  }
}
