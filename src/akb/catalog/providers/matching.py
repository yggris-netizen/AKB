import re
from typing import Dict, Any, List

def normalize_text(text: str) -> str:
    """Нормализует текст для сравнения: нижний регистр, удаление пунктуации и лишних пробелов."""
    text = text.lower()
    text = re.sub(r'[^\w\s]', '', text)
    return re.sub(r'\s+', ' ', text).strip()

def calculate_title_match(pdf_title: str, ol_title: str) -> float:
    """Вычисляет степень совпадения заголовков (0.0 - 1.0)."""
    if not pdf_title or not ol_title:
        return 0.0
    
    norm_pdf = set(normalize_text(pdf_title).split())
    norm_ol = set(normalize_text(ol_title).split())
    
    if not norm_pdf or not norm_ol:
        return 0.0
        
    intersection = norm_pdf.intersection(norm_ol)
    union = norm_pdf.union(norm_ol)
    
    return len(intersection) / len(union) # Jaccard similarity

def evaluate_match(pdf_candidate: Dict[str, Any], ol_data: Dict[str, Any]) -> Dict[str, Any]:
    """Оценивает совпадение данных из PDF и Open Library."""
    title_match = calculate_title_match(pdf_candidate.get("title", ""), ol_data.get("title", ""))
    
    # Простая проверка автора: есть ли хотя бы одно совпадающее слово в именах авторов
    pdf_authors = " ".join(pdf_candidate.get("authors", [])).lower()
    ol_authors = " ".join(ol_data.get("authors", [])).lower()
    author_match = any(word in ol_authors for word in pdf_authors.split() if len(word) > 3)
    
    is_auto_confirmed = title_match >= 0.6 and author_match
    
    return {
        "title_match_score": round(title_match, 2),
        "author_match": author_match,
        "auto_confirmed": is_auto_confirmed,
        "reason": "match" if is_auto_confirmed else "low_score_or_missing_author"
    }