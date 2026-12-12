"""Manually force a rebuild of Chroma; normal indexing runs at backend startup."""

from .rag import index_documents

if __name__ == "__main__":
    print(index_documents())
