type AvatarProps = {
  src?: string | null;
  alt: string;
  size?: number;
};

export default function Avatar({ src, alt, size = 40 }: AvatarProps) {
  return (
    <img
      src={src || `https://ui-avatars.com/api/?background=e2e8f0&color=0f172a&name=${encodeURIComponent(alt || 'User')}`}
      alt={alt}
      width={size}
      height={size}
      loading="lazy"
      decoding="async"
      className="rounded-full border border-forum-border object-cover"
      style={{ width: size, height: size }}
    />
  );
}
