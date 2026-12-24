'use client';

import { memo } from 'react';

type TagProps = {
  label: string;
  active?: boolean;
  onClick?: () => void;
};

function Tag({ label, active, onClick }: TagProps) {
  const className = `rounded-full px-3 py-1 text-xs font-medium transition-all duration-200 ${
    active
      ? 'bg-gradient-to-r from-uit-600 to-uit-500 text-white'
      : 'bg-uit-100/70 hover:bg-uit-200 text-ink-600 hover:text-uit-700'
  }`;

  if (onClick) {
    return (
      <button type="button" aria-pressed={active} onClick={onClick} className={className}>
        #{label}
      </button>
    );
  }

  return <span className={className}>#{label}</span>;
}

export default memo(Tag);
