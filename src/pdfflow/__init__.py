"""pdfflow: конвейер обработки PDF (анализ качества, дедупликация, метаданные, разметка).

Пакет самостоятелен: он не импортирует ничего из проекта AKB и пригоден для других
проектов. Всё, что связано с конкретной базой (каталог книг, загрузка), подключается
отдельным адаптером.
"""

from .config import Config
from .jobs import Job, JobStore
from .pipeline import RunOutcome, run_job
from .stage import Stage, StageContext, StageResult
from .stages.quality import analyze_pdf

__version__ = "0.1.0"

__all__ = [
    "Config",
    "Job",
    "JobStore",
    "RunOutcome",
    "Stage",
    "StageContext",
    "StageResult",
    "analyze_pdf",
    "run_job",
    "__version__",
]
