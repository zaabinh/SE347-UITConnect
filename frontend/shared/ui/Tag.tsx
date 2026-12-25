'use client';

import Link from 'next/link';
import { memo } from 'react';

type TagProps = {
  label: string;
  active?: boolean;
  href?: string;
  onClick?: () => void;
};

function Tag({ label, active = false, onClick, href }: Readonly<TagProps>) {
  const className = `inline-block max-w-full break-words rounded-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-uit-700 px-3 py-1 text-xs font-medium transition-all duration-200 ${
    active
      ? 'bg-gradient-to-r from-uit-600 to-uit-500 text-white'
      : 'bg-uit-100/70 hover:bg-uit-200 text-ink-600 hover:text-uit-700'
  }`;

  if (href) return <Link href={href} className={className}>#{label}</Link>;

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
