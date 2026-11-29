const THUMBNAIL_HOSTS = {
  fastshare: "img.fastshare.cloud",
  webshare: "img.webshare.cz",
} as const;

type Provider = keyof typeof THUMBNAIL_HOSTS;

export function safeThumbnail(
  url: string | null | undefined,
  provider: Provider = "fastshare",
): string | undefined {
  if (!url) return undefined;

  try {
    const parsed = new URL(url);

    if (
      parsed.protocol === "https:" &&
      parsed.hostname === THUMBNAIL_HOSTS[provider] &&
      !parsed.username &&
      !parsed.password &&
      !parsed.port
    ) {
      return parsed.href;
    }
  } catch {
    return undefined;
  }

  return undefined;
}
