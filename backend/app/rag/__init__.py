"""Phase 6: Retrieval-Augmented Generation over a medical knowledge base (educational prototype).

    python -m backend.app.rag.build_knowledge_base            # documents -> chunks -> embeddings -> ChromaDB (data/knowledge_base/)
    from backend.app.rag.rag_pipeline import ask
    ask("What are the common symptoms of dengue?")             # answer + the sources actually retrieved, or an honest "could not answer"

Nothing is imported here on purpose: importing the package loads no model and no database. It is independent of the Phase 3 emergency engine, which the API route runs FIRST and which a retrieved
document can never override.
"""
