import re
from typing import List, Optional

def validate_isbn10(isbn: str) -> bool:
    if len(isbn) != 10: return False
    if not re.match(r'^\d{9}[\dX]$', isbn): return False
    total = sum((10 - i) * (10 if char == 'X' else int(char)) for i, char in enumerate(isbn))
    return total % 11 == 0

def validate_isbn13(isbn: str) -> bool:
    if len(isbn) != 13: return False
    if not isbn.isdigit(): return False
    total = sum(int(char) * (1 if i % 2 == 0 else 3) for i, char in enumerate(isbn))
    return total % 10 == 0

def normalize_isbn(raw_isbn: str) -> Optional[str]:
    cleaned = re.sub(r'[\s\-]', '', raw_isbn).upper()
    if len(cleaned) == 10 and validate_isbn10(cleaned):
        return cleaned
    if len(cleaned) == 13 and validate_isbn13(cleaned):
        return cleaned
    return None

def extract_isbn(text: str) -> List[str]:
    # Matches ISBN-10 or ISBN-13 with optional hyphens/spaces
    pattern = r'(?i)\b(?:ISBN(?:-13?)?\s*[:\-]?\s*)?(\d[\d\s\-]{9,16}[\dX])\b'
    candidates = re.findall(pattern, text)
    valid_isbns = []
    for cand in candidates:
        norm = normalize_isbn(cand)
        if norm and norm not in valid_isbns:
            valid_isbns.append(norm)
    return valid_isbns