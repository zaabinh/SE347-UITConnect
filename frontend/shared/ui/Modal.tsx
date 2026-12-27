import type { ReactNode } from 'react';
import { useI18n } from '@/shared/i18n';

type ModalProps = {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  confirmDisabled?: boolean;
  children?: ReactNode;
  onConfirm: () => void;
  onCancel: () => void;
};

export default function Modal({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel,
  confirmDisabled,
  children,
  onConfirm,
  onCancel,
}: ModalProps) {
  const { t } = useI18n();
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 !mt-0 flex items-center justify-center bg-slate-950/30 px-4">
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-md rounded-3xl shadow-float bg-forum-surface p-6">
        <h3 className="text-xl font-semibold text-slate-900">{title}</h3>
        <p className="mt-2 text-sm leading-6 text-slate-600">{description}</p>
        {children}
        <div className="mt-6 flex justify-end gap-3">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-2xl bg-uit-100/70 hover:bg-uit-200 px-4 py-2 text-sm font-semibold text-slate-600 transition-all duration-200 hover:text-slate-900"
          >
            {cancelLabel ?? t('cancel')}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={confirmDisabled}
            className="disabled:opacity-50 rounded-2xl bg-rose-500 px-4 py-2 text-sm font-semibold text-white transition-all duration-200 hover:bg-rose-600"
          >
            {confirmLabel ?? t('confirm')}
          </button>
        </div>
      </div>
    </div>
  );
}
