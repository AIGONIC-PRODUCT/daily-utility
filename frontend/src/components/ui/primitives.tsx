import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from 'react';
import { forwardRef, useId } from 'react';
import { clsx } from 'clsx';
import { tx } from '../../i18n';

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { kind?: 'primary' | 'secondary' | 'quiet'; children: ReactNode };
/** Shared action button with consistent target sizing and focus treatment. */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button({ kind = 'primary', className, children, ...props }, ref) {
  return <button ref={ref} className={clsx('button', `button-${kind}`, className)} {...props}>{children}</button>;
});
export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> { label: string; children: ReactNode }
/** Icon-only action with a required accessible name. */
export function IconButton({ label, className, children, ...props }: IconButtonProps) {
  return <button type="button" aria-label={tx(label)} className={clsx('icon-button', className)} {...props}>{children}</button>;
}
export type InputProps = InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string };
/** Labeled input; validation messages are announced to assistive technology. */
export const Input = forwardRef<HTMLInputElement, InputProps>(function Input({ label, error, className, id, placeholder, ...props }, ref) {
  const autoId = useId();
  const translatedLabel = tx(label);
  const translatedError = error ? tx(error) : undefined;
  const inputId = id || `field-${autoId}`;
  return (
    <label className={`field ${error ? 'field-error' : ''}`} htmlFor={inputId}>
      <span>{translatedLabel}</span>
      <input id={inputId} ref={ref} className={className} placeholder={placeholder ? tx(placeholder) : undefined} aria-invalid={Boolean(error)} aria-describedby={error ? `${inputId}-error` : undefined} {...props} />
      {translatedError && <small id={`${inputId}-error`} role="alert">{translatedError}</small>}
    </label>
  );
});
export function Surface({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`surface ${className}`}>{children}</section>;
}
export function Status({ value }: { value: string }) {
  const safe = value.toLowerCase().replaceAll('_', '-');
  return <span className={`status status-${safe}`}>{tx(value.replaceAll('_', ' '))}</span>;
}
