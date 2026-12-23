"""Disposable, versioned search index owned by CoreAPI."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.mssql import VARBINARY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PostEmbedding(Base):
    __tablename__ = "post_embeddings"

    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"),
                                         primary_key=True, autoincrement=False)
    model_revision: Mapped[str] = mapped_column(String(40), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    vectors: Mapped[bytes] = mapped_column(VARBINARY(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
