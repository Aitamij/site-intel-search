"""Детерминированная локальная векторизация для автономного и демонстрационного режимов."""

from __future__ import annotations

import hashlib
import math
import re


# Семантические группы синонимов для локального детерминированного бэкенда тестирования (БТ-01)
_SEMANTIC_CONCEPT_MAP: dict[str, str] = {
    "малыш": "concept_childbirth_support",
    "рождени": "concept_childbirth_support",
    "ребен": "concept_childbirth_support",
    "дет": "concept_childbirth_support",
    "семь": "concept_childbirth_support",
    "пособи": "concept_childbirth_support",
    "выплат": "concept_childbirth_support",
    "материнск": "concept_childbirth_support",
    "поддержк": "concept_childbirth_support",
    "льгот": "concept_social_benefits",
    "пенсионер": "concept_social_benefits",
    "коррупц": "concept_anticorruption",
    "корупц": "concept_anticorruption",
    "взятк": "concept_anticorruption",
    "конфликт": "concept_anticorruption",
    "декларац": "concept_anticorruption",
    "госуслуг": "concept_digital_services",
    "мфц": "concept_digital_services",
    "электрон": "concept_digital_services",
    "заявлен": "concept_digital_services",
    "справк": "concept_digital_services",
    "цифров": "concept_digital_services",
    "портал": "concept_digital_services",
    "контакт": "concept_contacts",
    "телефон": "concept_contacts",
    "адрес": "concept_contacts",
    "приемн": "concept_contacts",
}


def compute_deterministic_embedding(text: str, dim: int = 256) -> list[float]:
    """Вычисляет детерминированный L2-нормированный вектор (word + char-3gram + concept hashing)."""
    vec = [0.0] * dim
    cleaned = text.lower().replace("ё", "е")
    words = re.findall(r"[а-яa-z0-9]+", cleaned)
    if not words:
        return vec

    features: list[tuple[str, float]] = []
    for word in words:
        if len(word) < 2:
            continue
        features.append((f"w:{word}", 1.5))
        padded = f"<{word}>"
        for i in range(max(0, len(padded) - 2)):
            features.append((f"g:{padded[i : i + 3]}", 0.5))
        for stem, concept in _SEMANTIC_CONCEPT_MAP.items():
            if word.startswith(stem):
                features.append((f"c:{concept}", 3.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest[:4], "little")
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[val % dim] += sign * weight

    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0.0:
        vec = [round(x / norm, 6) for x in vec]
    return vec
