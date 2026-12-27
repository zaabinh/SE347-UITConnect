'use client';

import Image from 'next/image';
import { useEffect, useState } from 'react';
import { getCoverUrl } from '@/features/media/api';
import { useI18n } from '@/shared/i18n';

type CoverProps = {
  mediaId?: string | null;
  postId?: number;
  legacy: string;
  alt: string;
  sizes?: string;
  preview?: File | null;
};

function PrivateCover({ mediaId, postId, preview, alt }: CoverProps & { mediaId: string }) {
  const { t } = useI18n();
  const [src, setSrc] = useState('');
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (preview) {
      const local = URL.createObjectURL(preview);
      setSrc(local);
      return () => URL.revokeObjectURL(local);
    }
    let current = true;
    getCoverUrl(mediaId, postId).then(
      (url) => { if (current) setSrc(url); },
      () => { if (current) setFailed(true); },
    );
    return () => { current = false; };
  }, [mediaId, postId, preview, attempt]);

  if (failed) return <span role="status" className="p-3 text-sm text-slate-500">{t('coverUnavailable')}</span>;
  if (!src) return <span aria-busy="true" className="absolute inset-0 animate-pulse bg-slate-100" />;
  // Keep short-lived capabilities out of the Next.js shared image cache.
  return <Image src={src} alt={alt} fill unoptimized referrerPolicy="no-referrer" className="object-cover"
    onError={() => {
      if (attempt || preview) setFailed(true);
      else { setSrc(''); setAttempt(1); }
    }} />;
}

export default function CoverImage(props: Readonly<CoverProps>) {
  if (!props.mediaId) {
    return <Image src={props.legacy} alt={props.alt} fill sizes={props.sizes} className="object-cover" />;
  }
  return <PrivateCover key={`${props.mediaId}:${props.postId ?? ''}`} {...props} mediaId={props.mediaId} />;
}
