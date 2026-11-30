import re
from html.parser import HTMLParser


class MetadataParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.active = None
        self.blocks = []
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            self.depth += 1
            classes = set(
                (dict(attrs).get("class") or "").split()
            )

            if self.active is None and classes.intersection(
                {"vf-resdur", "vf-tech-col"}
            ):
                self.active = self.depth
                self.buffer = []

        elif tag == "br" and self.active is not None:
            self.buffer.append("\n")

    def handle_data(self, data):
        if self.active is not None:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag != "div":
            return

        if self.active == self.depth:
            self.blocks.append("".join(self.buffer))
            self.active = None
            self.buffer = []

        self.depth = max(0, self.depth - 1)


def positive_int(value):
    value = str(value or "").strip()

    if re.fullmatch(r"[0-9]+", value):
        return int(value) or None

    return None


def bitrate(value):
    match = re.fullmatch(
        r"([0-9]+)\s*kbps",
        value or "",
        re.I,
    )

    return int(match[1]) * 1000 if match else None


def languages(value):
    return list(dict.fromkeys(
        part.strip()
        for part in (value or "").split(",")
        if part.strip()
    ))


def parse_fastshare_metadata(html):
    parser = MetadataParser()
    parser.feed(html)
    parser.close()

    general = {}
    video = {}
    audio = {}

    for block in parser.blocks:
        target = general

        for line in block.splitlines():
            key, separator, value = line.partition(":")

            if not separator:
                continue

            key = key.strip().lower()
            value = value.strip()

            if key == "video":
                target = video
            elif key == "audio":
                target = audio
            else:
                target[key] = value

    if not any((general, video, audio)):
        return {}

    width = None
    height = None

    resolution = re.fullmatch(
        r"([0-9]+)\s*[x×]\s*([0-9]+)",
        general.get("rozlišení", ""),
        re.I,
    )

    if resolution:
        width = positive_int(resolution[1])
        height = positive_int(resolution[2])

    duration = general.get("délka")
    duration_seconds = None

    if duration and re.fullmatch(
        r"(?:[0-9]+:)?[0-5]?[0-9]:[0-5][0-9]",
        duration,
    ):
        duration_seconds = 0

        for part in duration.split(":"):
            duration_seconds = (
                duration_seconds * 60 + int(part)
            )
    else:
        duration = None

    fps = None

    try:
        value = float(
            video.get(
                "počet snímků za vteřinu", ""
            ).replace(",", ".")
        )

        if 0 < value <= 1000:
            fps = value

    except ValueError:
        pass

    codec = video.get("kodek")

    if codec and (
        "HEVC" in codec.upper() or "H.265" in codec
    ):
        codec = "HEVC"

    audio_codec = audio.get("kodek")

    if audio_codec and "AC-3" in audio_codec.upper():
        audio_codec = "AC3"

    return {
        "width": width,
        "height": height,
        "resolution": (
            f"{width}x{height}"
            if width and height else None
        ),
        "duration": duration,
        "duration_seconds": duration_seconds,
        "codec": codec,
        "fps": fps,
        "video": [{
            "codec": codec,
            "width": width,
            "height": height,
            "bitrate": bitrate(video.get("bitrate")),
            "fps": fps,
        }] if video else [],
        "audio": [{
            "codec": audio_codec,
            "channels": positive_int(
                audio.get("počet kanálů")
            ),
            "layout": audio.get("layout"),
            "bitrate": bitrate(audio.get("bitrate")),
        }] if audio else [],
        "audio_languages": languages(
            general.get("audio stopy")
        ),
        "subtitles": languages(
            general.get("titulky")
        ),
    }
