import urllib.request
import urllib.error
import json
import time
from typing import Optional, Dict, Any
from .base import CatalogProvider

class OpenLibraryProvider(CatalogProvider):
    def __init__(self, cache_file: str = "data/ol_cache.json", timeout: int = 10):
        self.cache_file = cache_file
        self.timeout = timeout
        self._cache = self._load_cache()

    def _load_cache(self) -> Dict[str, Any]:
        import os
        os.makedirs(os.path.dirname(self.cache_file) or ".", exist_ok=True)
        try:
            with open(self.cache_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _save_cache(self):
        with open(self.cache_file, "w", encoding="utf-8") as f:
            json.dump(self._cache, f, ensure_ascii=False, indent=2)

    def lookup_isbn(self, isbn: str) -> Optional[Dict[str, Any]]:
        if isbn in self._cache:
            return self._cache[isbn]

        url = f"https://openlibrary.org/api/books?bibkeys=ISBN:{isbn}&format=json&jscmd=data"
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'AI-Knowledge-Base/1.0'})
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                data = json.loads(response.read().decode('utf-8'))
                
                key = f"ISBN:{isbn}"
                if key in data:
                    book_data = data[key]
                    result = {
                        "title": book_data.get("title", ""),
                        "authors": [a.get("name", "") for a in book_data.get("authors", [])],
                        "publishers": [p.get("name", "") for p in book_data.get("publishers", [])],
                        "publish_date": book_data.get("publish_date", ""),
                        "source": "openlibrary",
                        "fetched_at": time.time()
                    }
                    self._cache[isbn] = result
                    self._save_cache()
                    return result
                else:
                    self._cache[isbn] = None # Cache negative result
                    self._save_cache()
                    return None
        except Exception as e:
            print(f"⚠️ Ошибка запроса к Open Library для ISBN {isbn}: {e}")
            return None