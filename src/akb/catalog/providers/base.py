from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional

class CatalogProvider(ABC):
    @abstractmethod
    def lookup_isbn(self, isbn: str) -> Optional[Dict[str, Any]]:
        pass