"""Describe selected manual samples without copying free-form messages into a persona."""

from collections import Counter
import re
from statistics import median

# Only these common style markers can become examples in another chat.
_CUES = {
    "Address": "mas mbak mba mbah bu pak om kak gan lur bro bos sis bang dek dulur cak kang mbakyu sam",
    "Indonesian": "aku saya kamu anda terima kasih makasih iya tidak gak nggak dong deh ya",
    "Javanese": "nggih geh matur nuwun niki njenengan panjenengan mboten kulo kula monggo aku kowe ora wis wes durung opo sampun",
    "Abbreviations": "yg dgn krn gpp blm udh sdh tdk gk bgt dr lg jg sy",
    "Laughter": "wkwk wkwkwk haha hahaha hehe hehehe hihi",
}
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def describe_style(rows, start, end):
    samples = {}
    for row in rows:
        stamp = row.get("timestamp") or 0
        if row.get("text") and row["text"].strip() and stamp > 0 and start <= stamp <= end:
            samples.setdefault(row["id"], row)
    if not samples:
        return {"sample_count": 0, "instructions": None}
    ordered = sorted(samples.values(), key=lambda row: row["timestamp"])
    texts = [row["text"].strip() for row in ordered]
    words = Counter(word for text in texts for word in re.findall(r"\w+", text.lower()))
    times = [row["timestamp"] for row in ordered]
    n = len(times)
    typical = median(len(text.split()) for text in texts)
    emoji = sum(bool(_EMOJI.search(text)) for text in texts)
    questions = sum(text.endswith("?") for text in texts)
    stops = sum(text.endswith(".") for text in texts)
    short = sum(b - a <= 15 for a, b in zip(times, times[1:]))
    cues = []
    for label, vocabulary in _CUES.items():
        seen = [word for word in vocabulary.split() if words[word]]
        if seen:
            cues.append(label + " examples include " + ", ".join(sorted(seen, key=words.get, reverse=True)[:4]) + ".")
    hints = (f"Use the owner's observed writing style when appropriate. Median length {typical:g} words. "
             f"Out of {n} messages, {emoji} had emoji, {stops} ended with a period, {questions} with a question "
             f"mark and {short} closely followed another message.")
    return {"sample_count": n, "first_at": times[0], "last_at": times[-1], "median_words": typical,
            "with_emoji": emoji, "short_gaps": short, "question_endings": questions,
            "instructions": " ".join([hints, *cues])}
