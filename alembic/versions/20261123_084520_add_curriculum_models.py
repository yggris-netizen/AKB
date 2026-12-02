"""add curriculum models

Revision ID: 001
Revises: 
Create Date: 2026-11-23 08:45:21

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '001'
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    # Добавляем недостающие колонки в таблицу books
    op.add_column('books', sa.Column('edition', sa.Integer(), nullable=True))
    op.add_column('books', sa.Column('doi', sa.String(), nullable=True))
    op.add_column('books', sa.Column('source', sa.String(), nullable=True))
    op.add_column('books', sa.Column('file_size', sa.Integer(), nullable=True))
    op.add_column('books', sa.Column('pdf_type', sa.String(), nullable=True))
    op.add_column('books', sa.Column('ocr_status', sa.String(), nullable=True))
    op.add_column('books', sa.Column('toc_status', sa.String(), nullable=True))
    op.add_column('books', sa.Column('quality_status', sa.String(), nullable=True))
    op.add_column('books', sa.Column('license_status', sa.String(), nullable=True))
    op.add_column('books', sa.Column('role_in_curriculum', sa.String(), nullable=True))
    
    # Создаём таблицу specializations
    op.create_table(
        'specializations',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='draft')
    )
    
    # Создаём таблицу subjects
    op.create_table(
        'subjects',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('specialization_id', sa.String(), sa.ForeignKey('specializations.id'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('order_index', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='draft')
    )
    
    # Создаём таблицу topics
    op.create_table(
        'topics',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('subject_id', sa.String(), sa.ForeignKey('subjects.id'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('order_index', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='draft'),
        sa.Column('completion_rule', sa.Text(), nullable=True)
    )
    
    # Создаём таблицу learning_units
    op.create_table(
        'learning_units',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('topic_id', sa.String(), sa.ForeignKey('topics.id'), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('type', sa.String(), nullable=False),
        sa.Column('order_index', sa.Integer(), nullable=False),
        sa.Column('is_required', sa.Boolean(), nullable=False, server_default='1'),
        sa.Column('status', sa.String(), nullable=False, server_default='draft')
    )
    
    # Создаём таблицу book_chapters
    op.create_table(
        'book_chapters',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('book_id', sa.String(), sa.ForeignKey('books.book_id'), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('number', sa.Integer(), nullable=True),
        sa.Column('start_page', sa.Integer(), nullable=True),
        sa.Column('end_page', sa.Integer(), nullable=True),
        sa.Column('source_toc_entry', sa.Text(), nullable=True),
        sa.Column('verification_status', sa.String(), nullable=False, server_default='not_verified')
    )
    
    # Создаём таблицу book_sections
    op.create_table(
        'book_sections',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('chapter_id', sa.String(), sa.ForeignKey('book_chapters.id'), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('number', sa.Integer(), nullable=True),
        sa.Column('start_page', sa.Integer(), nullable=True),
        sa.Column('end_page', sa.Integer(), nullable=True),
        sa.Column('source_toc_entry', sa.Text(), nullable=True),
        sa.Column('verification_status', sa.String(), nullable=False, server_default='not_verified')
    )
    
    # Создаём таблицу pages
    op.create_table(
        'pages',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('book_id', sa.String(), sa.ForeignKey('books.book_id'), nullable=False),
        sa.Column('page_number', sa.Integer(), nullable=False),
        sa.Column('text_extraction_status', sa.String(), nullable=False, server_default='not_extracted'),
        sa.Column('ocr_confidence', sa.Float(), nullable=True),
        sa.Column('has_text_layer', sa.Boolean(), nullable=True)
    )
    
    # Создаём таблицу graphic_assets
    op.create_table(
        'graphic_assets',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('book_id', sa.String(), sa.ForeignKey('books.book_id'), nullable=False),
        sa.Column('page_id', sa.String(), sa.ForeignKey('pages.id'), nullable=True),
        sa.Column('section_id', sa.String(), sa.ForeignKey('book_sections.id'), nullable=True),
        sa.Column('asset_type', sa.String(), nullable=False),
        sa.Column('file_path', sa.String(), nullable=True),
        sa.Column('caption', sa.Text(), nullable=True),
        sa.Column('extraction_status', sa.String(), nullable=False, server_default='not_extracted'),
        sa.Column('verification_status', sa.String(), nullable=False, server_default='not_verified')
    )
    
    # Создаём таблицу learning_unit_links
    op.create_table(
        'learning_unit_links',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('learning_unit_id', sa.String(), sa.ForeignKey('learning_units.id'), nullable=False),
        sa.Column('book_id', sa.String(), sa.ForeignKey('books.book_id'), nullable=False),
        sa.Column('chapter_id', sa.String(), sa.ForeignKey('book_chapters.id'), nullable=True),
        sa.Column('section_id', sa.String(), sa.ForeignKey('book_sections.id'), nullable=True),
        sa.Column('page_start', sa.Integer(), nullable=True),
        sa.Column('page_end', sa.Integer(), nullable=True),
        sa.Column('link_type', sa.String(), nullable=False),
        sa.Column('is_required', sa.Boolean(), nullable=False, server_default='1')
    )

def downgrade() -> None:
    op.drop_table('learning_unit_links')
    op.drop_table('graphic_assets')
    op.drop_table('pages')
    op.drop_table('book_sections')
    op.drop_table('book_chapters')
    op.drop_table('learning_units')
    op.drop_table('topics')
    op.drop_table('subjects')
    op.drop_table('specializations')
    
    op.drop_column('books', 'role_in_curriculum')
    op.drop_column('books', 'license_status')
    op.drop_column('books', 'quality_status')
    op.drop_column('books', 'toc_status')
    op.drop_column('books', 'ocr_status')
    op.drop_column('books', 'pdf_type')
    op.drop_column('books', 'file_size')
    op.drop_column('books', 'source')
    op.drop_column('books', 'doi')
    op.drop_column('books', 'edition')
