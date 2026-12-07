import type { ReactNode } from 'react';
import type { Tone } from '../lib/status';

export function Pill({
  tone = 'neutral',
  children,
  dot = true,
  className = '',
}: {
  tone?: Tone;
  children: ReactNode;
  dot?: boolean;
  className?: string;
}) {
  return (
    <span className={`pill ${tone} ${className}`}>
      {dot && <i className="dot" />}
      {children}
    </span>
  );
}
