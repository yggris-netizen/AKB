from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context

# Это объект конфигурации Alembic, который предоставляет доступ
# к значениям в пределах файла .ini, используемым в этом скрипте.
config = context.config

# Интерпретируем файл конфигурации Python для логирования.
# Эта строка нужна только если вы используете логирование в вашем приложении.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Целевая метадата для 'autogenerate' support
# В нашем случае мы не используем SQLAlchemy ORM, поэтому метадата пустая
target_metadata = None

def run_migrations_offline() -> None:
    """Запускаем миграции в 'офлайн' режиме."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online() -> None:
    """Запускаем миграции в 'онлайн' режиме."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection, 
            target_metadata=target_metadata,
            render_as_batch=True  # Важно для SQLite (поддержка ALTER TABLE)
        )

        with context.begin_transaction():
            context.run_migrations()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
