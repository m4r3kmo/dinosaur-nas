export function detectQuality(file: {
  resolution?: string | null;
  filename: string;
}): string | null {
  const sources = [
    file.resolution || "",
    file.filename,
  ];

  for (const source of sources) {
    const value = source.toLowerCase();

    const has = (pattern: string) =>
      new RegExp(
        `(?:^|[^a-z0-9])(?:${pattern})(?:$|[^a-z0-9])`,
        "i"
      ).test(value);

    if (has("4320p|8k|7680\\s*[x×]\\s*4320")) {
      return "4320p";
    }

    if (has("2160p|4k|uhd|3840\\s*[x×]\\s*2160")) {
      return "2160p";
    }

    if (has("1080[pi]|full[ ._-]?hd|fhd|1920\\s*[x×]\\s*1080")) {
      return "1080p";
    }

    if (has("720p|1280\\s*[x×]\\s*720")) {
      return "720p";
    }

    if (has("576p")) return "576p";
    if (has("480p")) return "480p";
    if (has("360p")) return "360p";
  }

  return null;
}
