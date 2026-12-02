"""Read-only Streamlit interface for the AKB library.

This application only reads from the SQLite database. It never writes to the
database, Chroma, book markdown files, or source PDF files.
"""

from __future__ import annotations

import sqlite3

import pandas as pd
import streamlit as st

from akb.config import resolve_path


DB_PATH = resolve_path("data/knowledge_base.sqlite3")


@st.cache_data(ttl=30)
def load_books() -> pd.DataFrame:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT
                b.book_id,
                b.title,
                b.authors,
                b.year,
                b.language,
                b.topics,
                b.level,
                b.book_type,
                b.confidence,
                b.needs_review,
                b.metadata_status,
                b.status,
                b.pdf_type,
                b.ocr_status,
                b.quality_status,
                b.toc_status,
                b.license_status,
                b.isbn,
                b.edition,
                b.doi,
                b.source,
                b.file_size,
                b.sha256,
                b.pdf_path,
                b.markdown_path,
                b.json_path,
                COUNT(c.chunk_id) AS chunk_count,
                MIN(c.page_start) AS first_chunk_page,
                MAX(c.page_end) AS last_chunk_page
            FROM books AS b
            LEFT JOIN chunks AS c
                ON c.book_id = b.book_id
            GROUP BY b.book_id
            ORDER BY
                CASE WHEN b.title IS NULL OR b.title = '' THEN 1 ELSE 0 END,
                LOWER(COALESCE(b.title, '')),
                b.book_id
            """
        ).fetchall()
    finally:
        connection.close()

    return pd.DataFrame([dict(row) for row in rows])


def format_nullable(value: object) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def format_file_size(value: object) -> str:
    if value is None:
        return "—"

    size = int(value)
    units = ["B", "KiB", "MiB", "GiB"]
    result = float(size)

    for unit in units:
        if result < 1024 or unit == units[-1]:
            return f"{result:.1f} {unit}"
        result /= 1024

    return f"{size} B"


def main() -> None:
    st.set_page_config(
        page_title="AKB — Библиотека",
        page_icon="📚",
        layout="wide",
    )

    st.title("📚 AKB — Библиотека")
    st.caption(
        "Read-only просмотр локальной базы знаний. "
        "Интерфейс не изменяет базу данных, PDF, book.md, чанки или Chroma."
    )

    try:
        books = load_books()
    except FileNotFoundError as error:
        st.error(str(error))
        st.stop()

    if books.empty:
        st.warning("В базе данных нет книг.")
        st.stop()

    total_chunks = int(books["chunk_count"].fillna(0).sum())
    indexed_count = int((books["status"] == "indexed").sum())
    review_count = int((books["needs_review"] == 1).sum())
    scanned_count = int((books["pdf_type"] == "scanned").sum())

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Книг", len(books))
    col2.metric("Индексировано", indexed_count)
    col3.metric("Требуют проверки", review_count)
    col4.metric("Сканы", scanned_count)
    col5.metric("Чанков", total_chunks)

    st.divider()

    search = st.text_input(
        "Поиск по названию, автору, book_id или ISBN",
        value="",
        placeholder="Например: Python, Лутц, 978-",
    )

    left, middle, right = st.columns(3)

    language_options = sorted(
        value for value in books["language"].dropna().unique() if value
    )
    metadata_options = sorted(
        value for value in books["metadata_status"].dropna().unique() if value
    )
    pdf_type_options = sorted(
        value for value in books["pdf_type"].dropna().unique() if value
    )

    language_filter = left.multiselect(
        "Язык",
        options=language_options,
        default=[],
    )
    metadata_filter = middle.multiselect(
        "Статус метаданных",
        options=metadata_options,
        default=[],
    )
    pdf_type_filter = right.multiselect(
        "Тип PDF",
        options=pdf_type_options,
        default=[],
    )

    needs_review_filter = st.selectbox(
        "Требует проверки",
        options=["Все", "Только needs_review=1", "Только needs_review=0"],
        index=0,
    )

    filtered = books.copy()

    if search.strip():
        query = search.strip().lower()
        mask = (
            filtered["title"].fillna("").str.lower().str.contains(query, regex=False)
            | filtered["authors"].fillna("").str.lower().str.contains(query, regex=False)
            | filtered["book_id"].fillna("").str.lower().str.contains(query, regex=False)
            | filtered["isbn"].fillna("").str.lower().str.contains(query, regex=False)
        )
        filtered = filtered[mask]

    if language_filter:
        filtered = filtered[filtered["language"].isin(language_filter)]

    if metadata_filter:
        filtered = filtered[filtered["metadata_status"].isin(metadata_filter)]

    if pdf_type_filter:
        filtered = filtered[filtered["pdf_type"].isin(pdf_type_filter)]

    if needs_review_filter == "Только needs_review=1":
        filtered = filtered[filtered["needs_review"] == 1]
    elif needs_review_filter == "Только needs_review=0":
        filtered = filtered[filtered["needs_review"] == 0]

    st.subheader(f"Найдено книг: {len(filtered)}")

    table_columns = [
        "title",
        "authors",
        "year",
        "language",
        "metadata_status",
        "needs_review",
        "pdf_type",
        "ocr_status",
        "chunk_count",
        "book_id",
    ]

    table = filtered[table_columns].copy()
    table.columns = [
        "Название",
        "Авторы",
        "Год",
        "Язык",
        "Метаданные",
        "needs_review",
        "Тип PDF",
        "OCR",
        "Чанков",
        "book_id",
    ]

    st.dataframe(
        table,
        width="stretch",
        hide_index=True,
        height=520,
    )

    st.divider()
    st.subheader("Карточка книги")

    if filtered.empty:
        st.info("Выберите хотя бы одну книгу, изменив фильтры.")
        st.stop()

    selected_book_id = st.selectbox(
        "Книга",
        options=filtered["book_id"].tolist(),
        format_func=lambda book_id: filtered.loc[
            filtered["book_id"] == book_id, "title"
        ].iloc[0],
    )

    book = filtered[filtered["book_id"] == selected_book_id].iloc[0]

    st.markdown(f"### {format_nullable(book['title'])}")

    if book["authors"]:
        st.markdown(f"**Авторы:** {book['authors']}")

    info_columns = st.columns(3)
    info_columns[0].metric("Год", format_nullable(book["year"]))
    info_columns[1].metric("Язык", format_nullable(book["language"]))
    info_columns[2].metric("Чанков", int(book["chunk_count"]))

    details = {
        "book_id": book["book_id"],
        "Статус": book["status"],
        "Метаданные": book["metadata_status"],
        "needs_review": book["needs_review"],
        "Уверенность": book["confidence"],
        "Уровень": book["level"],
        "Тип книги": book["book_type"],
        "Тип PDF": book["pdf_type"],
        "OCR": book["ocr_status"],
        "Качество": book["quality_status"],
        "Оглавление": book["toc_status"],
        "Лицензия": book["license_status"],
        "ISBN": book["isbn"],
        "Издание": book["edition"],
        "DOI": book["doi"],
        "Источник": book["source"],
        "Размер файла": format_file_size(book["file_size"]),
        "SHA-256": book["sha256"],
        "Первая страница чанков": book["first_chunk_page"],
        "Последняя страница чанков": book["last_chunk_page"],
        "PDF": book["pdf_path"],
        "Markdown": book["markdown_path"],
        "JSON": book["json_path"],
        "Темы": book["topics"],
    }

    details_frame = pd.DataFrame(
        [
            {"Поле": key, "Значение": format_nullable(value)}
            for key, value in details.items()
        ]
    )

    st.dataframe(
        details_frame,
        width="stretch",
        hide_index=True,
        height=520,
    )

    st.info(
        "Это read-only интерфейс. Для изменений используйте CLI-команды AKB "
        "и соблюдайте правило: сначала dry-run и резервная копия, затем --apply."
    )


if __name__ == "__main__":
    main()