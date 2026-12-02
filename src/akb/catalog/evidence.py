import re
from typing import List
from .models import MetadataCandidate, Evidence
from .identifiers import extract_isbn

def extract_evidence_from_markdown(markdown: str, max_pages: int = 12) -> MetadataCandidate:
    candidate = MetadataCandidate()
    
    # Split by page markers
    pages = re.split(r'<!-- PAGE \d+ -->', markdown)
    
    # Analyze only the first max_pages
    text_to_analyze = "".join(pages[:max_pages+1])
    
    # 1. Extract ISBNs
    isbns = extract_isbn(text_to_analyze)
    for isbn in isbns:
        candidate.isbn_candidates.append(isbn)
        candidate.evidence.append(Evidence(
            field_name="isbn",
            value=isbn,
            source_type="pdf_text",
            source_ref=f"first {max_pages} pages"
        ))
        
    # 2. Simple heuristic for title (first non-empty line that looks like a title)
    lines = [line.strip() for line in text_to_analyze.split('\n') if line.strip() and len(line.strip()) > 10 and len(line.strip()) < 100]
    if lines and not candidate.title:
        # Filter out common garbage like "Contents", "Chapter 1", etc.
        skip_words = ["contents", "оглавление", "chapter", "глава", "introduction", "введение"]
        first_good_line = next((line for line in lines if not any(skip in line.lower() for skip in skip_words)), None)
        if first_good_line:
            candidate.title = first_good_line
            candidate.evidence.append(Evidence(
                field_name="title",
                value=candidate.title,
                source_type="pdf_text",
                source_ref="page 1 heuristic",
                pdf_page=1
            ))
            
    return candidate